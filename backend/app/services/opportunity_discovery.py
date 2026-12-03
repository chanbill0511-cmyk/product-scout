"""User-initiated catalog discovery and scoped cover repair."""
import asyncio
from datetime import datetime, timedelta, timezone

from app.integrations.sp_api import SPAPIError
from app.services.amazon_market_research_service import digest
from app.services.amazon_research_jobs import amazon_research_jobs
from app.services.integration_runtime_service import AMAZON_SP, operation_budget_scope
from app.services.market_opportunity_service import (
    CATALOG_DISCOVERIES, OPPORTUNITIES, OpportunityError, _key, market_opportunity_store,
    opportunity_from_document, scoped_catalog,
)
from app.services.opportunity_decision import US_MARKETPLACE_ID, _price_observations
from app.services.product_presentation import image_url


def archive_catalog(store, keyword, asins, result):
    references = list({row["asin"]: row for row in result["references"]
                       if not asins or row["asin"] in asins}.values())
    result = {**result, "references": references}
    now = datetime.now(timezone.utc)
    stamp = now.isoformat()
    result_id = result["snapshot_id"]
    if references:
        with store.db.write() as tx:
            for row in tx.list(CATALOG_DISCOVERIES):
                if row.payload["expires_at"] <= stamp:
                    tx.delete(CATALOG_DISCOVERIES, row.id)
            if not tx.get(CATALOG_DISCOVERIES, result_id):
                tx.insert(CATALOG_DISCOVERIES, result_id, {
                    "keyword": keyword, "allowed_asins": [row["asin"] for row in references], "result": result,
                    "expires_at": (now + timedelta(hours=2)).isoformat(),
                }, created_at=stamp)
    return catalog_response(result)


def catalog_response(result):
    references = result["references"]
    return {"result_id": result["snapshot_id"] if references else None, "products": references,
            "observed_at": result["observed_at"], "cache_hit": result["components"]["catalog_search"]["cache_hit"]}


class OpportunityDiscovery:
    def __init__(self, store=None, research=None):
        self.store = store or market_opportunity_store
        self.research = research

    async def _catalog(self, keyword, asins):
        service = self.research or amazon_research_jobs.service
        if self.research is None and not service.client.is_configured:
            raise OpportunityError("SP_API_UNCONFIGURED", "请先配置 Amazon SP-API", 503)
        parameters = {"asins": asins} if asins else {"keyword": keyword, "page_size": 20}
        scope = {"marketplace": "US", "keyword": keyword}
        try:
            with operation_budget_scope(AMAZON_SP, 4):
                result = await asyncio.wait_for(service.research("catalog_search", parameters, scope), timeout=16)
        except asyncio.TimeoutError as exc:
            raise OpportunityError("CATALOG_TIMEOUT", "Amazon 目录查询超时，请稍后重试", 504) from exc
        except SPAPIError as exc:
            raise OpportunityError("CATALOG_SCOPE_CHANGED", "查询期间 Amazon 配置发生变化，请重试", 409) from exc
        component = result["components"]["catalog_search"]
        if component.get("last_success") is None:
            code = (component.get("last_attempt") or {}).get("error_code")
            status, message = {
                "HTTP_403": (403, "Amazon 拒绝目录查询，请核对 Product Listing 角色"),
                "HTTP_429": (429, "Amazon 目录查询达到限流，请稍后重试"),
            }.get(code, (502, "本次未取得 Amazon 目录结果，可稍后重试"))
            raise OpportunityError(code or "CATALOG_UNAVAILABLE", message, status)
        return result

    async def discover(self, keyword, asins):
        keyword = _key(keyword)
        asins = sorted({asin.upper() for asin in asins})
        if not keyword and asins:
            keyword = asins[0].lower()
        result = await self._catalog(keyword, asins)
        return archive_catalog(self.store, keyword, asins, result)

    async def fill_covers(self, requested):
        targets = {}
        results = {}
        with self.store.db.read() as tx:
            for request in requested:
                identity, revision = request.opportunity_id, request.revision
                row = tx.get(OPPORTUNITIES, identity)
                if row is None or row.revision != revision:
                    results[identity] = {"status": "changed"}
                    continue
                current = opportunity_from_document(row, include_decision=False)
                cover = current["presentation"]
                if cover["image"] or not cover["lookup_asin"]:
                    results[identity] = {"status": "skipped"}
                    continue
                targets[identity] = (revision, cover["lookup_asin"])
        if not targets:
            return results

        catalog = await self._catalog("", sorted({asin for _, asin in targets.values()}))
        images = {row["asin"]: row for row in catalog["references"] if image_url(row.get("main_image_url"), "amazon")}
        stamp = datetime.now(timezone.utc).isoformat()
        with self.store.db.write() as tx:
            for identity, (revision, asin) in targets.items():
                row = tx.get(OPPORTUNITIES, identity)
                if row is None or row.revision != revision:
                    results[identity] = {"status": "changed"}
                elif asin not in images:
                    results[identity] = {"status": "no_image"}
                else:
                    value = dict(row.payload)
                    value["research_results"] = [*value["research_results"], scoped_catalog(
                        catalog, opportunity_from_document(row, include_decision=False)["research_scope"], only_asin=asin,
                    )]
                    updated = tx.replace(OPPORTUNITIES, identity, value, expected_revision=revision, updated_at=stamp)
                    results[identity] = {"status": "filled", "opportunity": opportunity_from_document(updated, include_decision=False)}
        return results


opportunity_discovery = OpportunityDiscovery()


async def preview_price(queue, owner, job_id, asin, *, tracker=None):
    return (await preview_prices(queue, owner, job_id, [asin], tracker=tracker))[asin]


async def preview_prices(queue, owner, job_id, asins, *, tracker=None):
    job, rows = queue.catalog_references(owner, job_id, asins)
    requested = sorted(asin for asin, row in rows.items() if row.get("variation_role") != "parent")
    prices = {asin: {"state": "parent"} for asin in rows if asin not in requested}
    if not requested:
        return prices
    try:
        with operation_budget_scope(AMAZON_SP, 4):
            result = await asyncio.wait_for(
                queue.service.research("pricing", {"asins": requested}, job["scope"]), timeout=12,
            )
    except asyncio.TimeoutError:
        return {**prices, **{asin: {"state": "unavailable", "error_code": "PRICING_TIMEOUT"} for asin in requested}}
    except SPAPIError as exc:
        raise OpportunityError("CREDENTIAL_SCOPE_CHANGED", "查询期间 Amazon 配置发生变化，请重试", 409) from exc
    queue.catalog_references(owner, job_id, asins)
    prices.update(_price_observations([result], job["scope"], set(requested), datetime.now(timezone.utc)))
    component = result["components"]["competitive_summary"]
    default_error = (component.get("last_attempt") or {}).get("error_code")
    responses = ((component.get("last_response") or {}).get("payload") or {}).get("responses") or []
    errors = {}
    for response in responses:
        if not isinstance(response, dict):
            continue
        request = response.get("request") or {}
        status = (response.get("status") or {}).get("statusCode")
        if (isinstance(request, dict) and request.get("asin") in requested
                and request.get("marketplaceId") == US_MARKETPLACE_ID and type(status) is int and 400 <= status < 600):
            errors[request["asin"]] = f"HTTP_{status}"
    for asin in requested:
        if prices[asin]["state"] in {"unqueried", "unavailable"}:
            prices[asin] = {"state": "unavailable", "error_code": errors.get(asin, default_error)}
        if tracker is not None and prices[asin].get("source_evidence_id"):
            auth = digest([job["credential_generation"], job["account_scope"]])
            tracker.observe_preview(owner, rows[asin], prices[asin], auth)
    return prices
