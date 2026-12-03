"""Owner-scoped Amazon catalog observations and opt-in daily tracking."""

import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.core.selection_db import SelectionDB
from app.integrations.sp_api import SPAPIError
from app.services.amazon_market_research_service import CACHE, US, digest, normalize_references
from app.services.integration_runtime_service import (
    AMAZON_SP, CATALOG_TRACKS, RuntimeDenied, catalog_tracking_runtime_scope,
    integration_runtime, operation_budget_scope,
)
from app.services.opportunity_decision import _number, _price_observations, _timestamp

WINDOW = timedelta(days=89)
COLLECTION_INTERVAL = timedelta(days=1)
RETRY_AFTER = timedelta(minutes=15)


def _utcnow():
    return datetime.now(timezone.utc)


def _track_id(owner, asin):
    return digest([owner, "US", asin])


def authorization(service):
    return digest([service.client.credential_scope, service.account()])


def _ranks(row):
    snapshot = row.get("observed_at")
    evidence = row.get("source_evidence_id")
    observed = _timestamp(snapshot)
    if not observed or not evidence:
        return []
    results = {}
    for group in row.get("sales_ranks") or []:
        if not isinstance(group, dict) or group.get("marketplaceId") != US:
            continue
        for kind, field, identity in (("category", "classificationRanks", "classificationId"),
                                      ("department", "displayGroupRanks", "websiteDisplayGroup")):
            for item in group.get(field) or []:
                if not isinstance(item, dict):
                    continue
                key, title, rank = item.get(identity), item.get("title"), item.get("rank")
                if isinstance(key, str) and key and isinstance(title, str) and title and type(rank) is int and rank > 0:
                    results[f"{kind}:{key}"] = dict(
                        category_id=f"{kind}:{key}", category=title, rank=rank,
                        observed_at=observed.isoformat(), source_evidence_id=evidence,
                    )
    return list(results.values())


def _quote(price):
    if not price or price.get("state") not in {"observed", "historical"} or not price.get("source_evidence_id"):
        return None
    at = _timestamp(price.get("observed_at"))
    low, high = price.get("price_min_usd"), price.get("price_max_usd")
    if not at or not _number(low) or not _number(high) or not 0 < low <= high:
        return None
    return dict(observed_at=at.isoformat(), price_min_usd=low, price_max_usd=high,
                offer_count=price.get("offer_count"), source_evidence_id=price["source_evidence_id"])


def _merge_days(days, *, now, ranks=(), quote=None):
    first_day = (now.date() - WINDOW).isoformat()
    last_day = now.date().isoformat()
    merged = {day: dict(point) for day, point in days.items() if first_day <= day <= last_day}
    for series, observations in (("ranks", ranks), ("quote", (quote,) if quote else ())):
        for observation in observations:
            observed = _timestamp(observation["observed_at"])
            if not observed or observed > now or observed.date().isoformat() < first_day:
                continue
            day = merged.setdefault(observed.date().isoformat(), {})
            if series == "quote":
                if observation["observed_at"] >= (day.get("quote") or {}).get("observed_at", ""):
                    day["quote"] = observation
            else:
                previous = dict(day.get("ranks", {}))
                key = observation["category_id"]
                if observation["observed_at"] >= previous.get(key, {}).get("observed_at", ""):
                    previous[key] = observation
                day["ranks"] = previous
    return merged


def _public(track, now):
    history = _merge_days(track.get("days", {}), now=now)
    return {
        "review": track.get("review"),
        "tracking": {"enabled": bool(track.get("enabled")),
                     **{key: track.get(key) for key in ("last_checked_at", "status", "next_at")}},
        "window_start": (now.date() - WINDOW).isoformat(),
        "window_end": now.date().isoformat(),
        "days": [{"day": day, "quote": value.get("quote"), "ranks": list(value.get("ranks", {}).values())}
                 for day, value in sorted(history.items())],
    }


def _put(tx, key, row, payload, stamp):
    if row is None:
        tx.insert(CATALOG_TRACKS, key, payload, created_at=stamp)
    else:
        tx.replace(CATALOG_TRACKS, key, payload, expected_revision=row.revision, updated_at=stamp)


def _seed(tx, owner, asin, auth, now):
    """Reuse verified observations from the same Amazon authorization."""
    days = {}
    def collect(result):
        nonlocal days
        if (result.get("scope") or {}).get("marketplace") != "US":
            return
        ranks = [rank for item in result.get("references") or [] if item.get("asin") == asin for rank in _ranks(item)]
        price = _price_observations([result], result["scope"], {asin}, now)[asin] if result.get("operation") == "pricing" else None
        days = _merge_days(days, now=now, ranks=ranks, quote=_quote(price))

    cutoff = (now - timedelta(days=91)).isoformat()
    for namespace in ("opportunity_research_jobs", "opportunity_discovery_jobs"):
        for row in tx.list(namespace):
            job = row.payload
            if row.updated_at < cutoff:
                break
            if job.get("owner") != owner:
                continue
            if digest([job.get("credential_generation"), job.get("account_scope")]) == auth:
                collect(job.get("result") or {})
    for row in tx.list(CACHE):
        if row.updated_at < cutoff:
            break
        identity = row.payload.get("cache_identity") or []
        if len(identity) != 4:
            continue
        name, inputs, generation, account = identity
        if name not in {"competitive_summary", "catalog_search"} or digest([generation, account]) != auth:
            continue
        evidence = row.payload.get("evidence") or {}
        if not evidence:
            continue
        scope = {"marketplace": "US"}
        if name == "competitive_summary":
            if asin not in (inputs.get("asins") or []):
                continue
            component = dict(status="available", marketplace="US", inputs=inputs, last_success=evidence)
            collect(dict(operation="pricing", scope=scope, components={name: component}))
        else:
            items = [item for item in (evidence.get("payload") or {}).get("items") or [] if item.get("asin") == asin]
            if items:
                collect(dict(scope=scope, references=normalize_references({"items": items}, evidence, scope)))
    return days


class AmazonCatalogTracking:
    def __init__(self, path=None, *, runtime=None, clock=_utcnow):
        self.db = SelectionDB(path)
        self.runtime = runtime or integration_runtime
        self.clock = clock

    def get(self, owner, asin):
        with self.db.read() as tx:
            row = tx.get(CATALOG_TRACKS, _track_id(owner, asin))
        return _public(row.payload if row else {}, self.clock())

    def record_review(self, owner, reference, data):
        asin = reference["asin"]
        key, now = _track_id(owner, asin), self.clock()
        stamp = now.isoformat()
        with self.db.write() as tx:
            row = tx.get(CATALOG_TRACKS, key)
            existing = row.payload if row else {"owner": owner, "asin": asin, "enabled": False}
            review = {**data, "observed_at": stamp, "source": "amazon_retail_manual",
                      "source_url": f"https://www.amazon.com/dp/{asin}"}
            value = {**existing, "review": review}
            _put(tx, key, row, value, stamp)
        return _public(value, now)

    def set_tracking(self, owner, reference, enabled, auth):
        asin, now = reference["asin"], self.clock()
        key, stamp = _track_id(owner, asin), now.isoformat()
        with self.db.write() as tx:
            row = tx.get(CATALOG_TRACKS, key)
            value = dict(row.payload) if row else {"owner": owner, "asin": asin, "enabled": False}
            if value["enabled"] == enabled and (not enabled or value.get("authorization") == auth):
                return _public(value, now)
            if enabled:
                days = value.get("days", {}) if value.get("authorization") == auth else _seed(tx, owner, asin, auth, now)
                value.update(authorization=auth, days=_merge_days(days, now=now, ranks=_ranks(reference)),
                             status="pending", next_at=stamp, last_checked_at=None)
            else:
                value.update(status="paused", next_at=None)
            value.update(enabled=enabled, run_id=None)
            _put(tx, key, row, value, stamp)
        return _public(value, now)

    def observe_preview(self, owner, reference, price, auth):
        now = self.clock()
        key = _track_id(owner, reference["asin"])
        with self.db.read() as tx:
            row = tx.get(CATALOG_TRACKS, key)
            if not row or not row.payload.get("enabled") or row.payload.get("authorization") != auth:
                return
        with self.db.write() as tx:
            row = tx.get(CATALOG_TRACKS, key)
            if not row or not row.payload.get("enabled") or row.payload.get("authorization") != auth:
                return
            days = _merge_days(row.payload.get("days", {}), now=now, ranks=_ranks(reference), quote=_quote(price))
            if days != row.payload.get("days"):
                _put(tx, key, row, {**row.payload, "days": days}, now.isoformat())

    def _claim(self, auth):
        now = self.clock()
        stamp = now.isoformat()
        with self.db.write() as tx:
            due = sorted((row for row in tx.list(CATALOG_TRACKS)
                          if row.payload.get("enabled") and (row.payload.get("next_at") or "") <= stamp),
                         key=lambda row: row.payload.get("next_at") or "")
            for row in due:
                value = dict(row.payload)
                if value.get("authorization") != auth:
                    value.update(enabled=False, status="account_changed", next_at=None, run_id=None)
                    _put(tx, row.id, row, value, stamp)
                    continue
                value.update(run_id=str(uuid4()), next_at=(now + RETRY_AFTER).isoformat())
                _put(tx, row.id, row, value, stamp)
                return row.id, value
        return None

    async def refresh_due(self, service):
        if not service.client.is_configured:
            return False
        self.runtime.check_enabled(AMAZON_SP)
        auth = authorization(service)
        claim = self._claim(auth)
        if not claim:
            return False
        key, track = claim
        asin = track["asin"]
        scopes = {"marketplace": "US", "keyword": asin.lower()}
        ranks, quote, delayed = [], None, False
        try:
            with catalog_tracking_runtime_scope(key, track["run_id"]), operation_budget_scope(AMAZON_SP, 6):
                for operation in ("catalog_search", "pricing"):
                    try:
                        if authorization(service) != auth:
                            raise SPAPIError("CREDENTIAL_SCOPE_CHANGED")
                        self.runtime.check_enabled(AMAZON_SP)
                        result = await asyncio.wait_for(service.research(operation, {"asins": [asin]}, scopes), timeout=18)
                        if operation == "catalog_search":
                            ranks = [rank for item in result["references"] if item["asin"] == asin for rank in _ranks(item)
                                     if _timestamp(rank["observed_at"]).date() == self.clock().date()]
                        else:
                            quote = _quote(_price_observations([result], scopes, {asin}, self.clock())[asin])
                            if quote and _timestamp(quote["observed_at"]).date() != self.clock().date():
                                quote = None
                    except asyncio.TimeoutError:
                        continue
        except RuntimeDenied as error:
            delayed = error.code in {"INTEGRATION_BUSY", "INTEGRATION_BUDGET_EXHAUSTED", "INTEGRATION_DISABLED"}
        except SPAPIError:
            pass
        now = self.clock()
        with self.db.write() as tx:
            row = tx.get(CATALOG_TRACKS, key)
            if not row or not row.payload.get("enabled") or row.payload.get("run_id") != track["run_id"]:
                return True
            if authorization(service) != auth:
                value = {**row.payload, "enabled": False, "status": "account_changed", "next_at": None, "run_id": None}
            else:
                status = "deferred" if delayed else "observed" if ranks and quote else "partial" if ranks or quote else "unavailable"
                value = {**row.payload, "days": _merge_days(row.payload.get("days", {}), now=now, ranks=ranks, quote=quote),
                         "last_checked_at": now.isoformat(), "status": status, "run_id": None,
                         "next_at": (now + (RETRY_AFTER if delayed else COLLECTION_INTERVAL)).isoformat()}
            _put(tx, key, row, value, now.isoformat())
        return True


amazon_catalog_tracking = AmazonCatalogTracking()
