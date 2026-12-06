"""Short-lived catalog results on the shared Amazon research dispatcher."""

from copy import deepcopy
import json
import uuid
from datetime import datetime, timedelta, timezone

from app.services.amazon_market_research_service import (
    catalog_observations, catalog_quantities, digest, normalize_references, now, pricing_retry_seconds, valid_catalog_items,
)
from app.services.amazon_research_jobs import AmazonResearchJobs, ResearchJobError, TERMINAL
from app.services.integration_runtime_service import AMAZON_SP, integration_runtime
from app.services.market_opportunity_service import CATALOG_DISCOVERIES, _key
from app.services.opportunity_discovery import archive_catalog
from app.services.opportunity_decision import pricing_response_rows, US_MARKETPLACE_ID

DISCOVERY_JOBS = "opportunity_discovery_jobs"
REQUESTS = "opportunity_discovery_requests"
MAX_CATALOG_PAGES = 3
# Amazon getCompetitiveSummary default usage plan: 0.033 requests/sec, burst one.
PRICING_INTERVAL = 31
MAX_PRICING_RETRIES = 3


def pricing_records(job):
    return [record for record in [*job.get("pricing_prior_results", []), job.get("result")] if record]


def pricing_rate_limit(record, asins):
    component = (record.get("components") or {}).get("competitive_summary") or {}
    attempt = component.get("last_attempt") or {}
    if attempt.get("error_code") == "HTTP_429":
        return asins, attempt.get("retry_after_seconds") or 0
    response = component.get("last_response") or {}
    throttled = set()
    delay = 0
    for row in (response.get("payload") or {}).get("responses") or []:
        if not isinstance(row, dict):
            continue
        request, body = row.get("request") or {}, row.get("body") or {}
        asin = request.get("asin") or body.get("asin")
        market = request.get("marketplaceId") or body.get("marketplaceId")
        if (asin in asins and market == US_MARKETPLACE_ID and body.get("asin", asin) == asin
                and body.get("marketplaceId", market) == market and (row.get("status") or {}).get("statusCode") == 429):
            throttled.add(asin)
            headers = row.get("headers")
            if isinstance(headers, dict):
                for key, value in headers.items():
                    if key.lower() == "retry-after":
                        delay = max(delay, pricing_retry_seconds(value) or 0)
    return throttled, delay


class OpportunityDiscoveryJobs(AmazonResearchJobs):
    namespace = DISCOVERY_JOBS
    pricing_interval = PRICING_INTERVAL

    def submit_discovery(self, owner, keyword, asins, request_id, *, expand_from=None):
        keyword = _key(keyword)
        asins = sorted({asin.upper() for asin in asins})
        if not keyword and not asins:
            raise ResearchJobError("INVALID_KEYWORD", 422)
        identifier_only = not keyword and bool(asins)
        keyword = keyword or asins[0].lower()
        parameters = {"asins": asins} if asins else {"keyword": keyword, "page_size": 20}
        scope = {"marketplace": "US", "keyword": keyword}
        if expand_from:
            if asins:
                raise ResearchJobError("POOL_KEYWORD_JOB_REQUIRED", 422)
            signature = digest(["expand", expand_from, keyword])
            previous = self._replay(owner, request_id, signature)
            if previous is not None:
                return previous
            catalog, result = self.keyword_catalog(owner, expand_from)
            if catalog["scope"] != scope:
                raise ResearchJobError("DISCOVERY_SCOPE_MISMATCH")
            token = self.next_page_token(result)
            if not token:
                raise ResearchJobError("POOL_NO_NEXT_PAGE")
            return self._submit(owner, request_id, "catalog_search", {**parameters, "page_token": token, "include_attributes": True},
                                scope, signature, catalog=catalog)
        # Keep the catalog signature used by requests made before pool pricing.
        inputs = {**parameters, "include_attributes": True}
        if identifier_only:
            inputs["identifier_only"] = True
        identity = [keyword, parameters, "identifier_only"] if identifier_only else [keyword, parameters]
        return self._submit(owner, request_id, "catalog_search", inputs, scope, digest(identity))

    @staticmethod
    def next_page_token(result):
        if result.get("catalog_pages", 1) >= MAX_CATALOG_PAGES:
            return None
        token = (result.get("pagination") or {}).get("nextToken")
        used = {(component.get("inputs") or {}).get("page_token") for component in result["components"].values()}
        return token if isinstance(token, str) and 0 < len(token) <= 4000 and token not in used else None

    def _replay(self, owner, request_id, signature):
        with self.db.read() as tx:
            old = tx.get(REQUESTS, digest([owner, request_id]))
            if old:
                if old.payload["signature"] != signature:
                    raise ResearchJobError("RESEARCH_REQUEST_CONFLICT")
                return self.public(tx.get(self.namespace, old.payload["job_id"]).payload)
        return None

    def submit_pricing(self, owner, catalog_job_id, asins, request_id):
        return self.submit_pool_research(owner, catalog_job_id, "pricing", asins, request_id)

    def submit_pool_research(self, owner, catalog_job_id, operation, asins, request_id, *, fee_inputs=None, include_review_impact=False):
        asins = sorted(set(asin.upper() for asin in asins))
        limit = 20 if operation == "pricing" else 3
        if operation not in {"pricing", "reference_enrichment", "fees", "restrictions"} or not 1 <= len(asins) <= limit:
            raise ResearchJobError("POOL_RESEARCH_SAMPLE_LIMIT", 422)
        parameters = {"asins": asins}
        if include_review_impact and operation == "reference_enrichment":
            parameters["include_review_impact"] = True
        if operation == "fees":
            parameters = {"quotes": [
                {"asin": asin, "quote_id": "pool-" + asin, "currency": "USD", **fee_inputs}
                for asin in asins
            ]}
        signature = digest([operation, catalog_job_id, parameters])
        previous = self._replay(owner, request_id, signature)
        if previous is not None:
            return previous
        catalog, result = self.keyword_catalog(owner, catalog_job_id, allow_asins=operation == "reference_enrichment")
        if not set(asins).issubset({row["asin"] for row in result["references"]}):
            raise ResearchJobError("ASIN_NOT_IN_RESEARCH", 422)
        if operation == "restrictions" and not self.service.account().get("seller_id"):
            raise ResearchJobError("SELLER_ID_REQUIRED", 422)
        return self._submit(owner, request_id, operation, parameters, catalog["scope"], signature, catalog=catalog)

    def submit_asin_review(self, owner, asin, request_id):
        asin = asin.upper()
        scope = {"marketplace": "US", "keyword": asin.lower()}
        parameters = {"asins": [asin], "include_review_impact": True}
        signature = digest(["standalone-review", scope, parameters])
        return self._submit(owner, request_id, "reference_enrichment", parameters, scope, signature)

    def asin_review_record(self, owner, asin, job_id=None):
        scope = {"marketplace": "US", "keyword": asin.lower()}
        if job_id:
            job = self._owned_result(owner, job_id)
            self._guard(job)
            if (job["operation"] != "reference_enrichment" or job.get("catalog_job_id") or job["scope"] != scope
                    or job["parameters"].get("asins") != [asin]):
                raise ResearchJobError("DISCOVERY_SCOPE_MISMATCH")
            return job.get("result")
        generation, account = self.client.credential_scope, self.service.account()
        with self.db.read() as tx:
            jobs = [row.payload for row in tx.list(self.namespace) if row.payload.get("owner") == owner
                    and row.payload.get("scope") == scope and row.payload.get("operation") == "reference_enrichment"
                    and not row.payload.get("catalog_job_id") and row.payload.get("parameters", {}).get("asins") == [asin]
                    and row.payload.get("credential_generation") == generation
                    and row.payload.get("account_scope") == account and row.payload.get("phase") == "finished"
                    and (row.payload.get("result") or {}).get("observed_at")]
        return jobs[0]["result"] if jobs else None

    def _submit(self, owner, request_id, operation, parameters, scope, signature, *, catalog=None):
        key = digest([owner, request_id])
        with self.db.read() as tx:
            old = tx.get(REQUESTS, key)
        if old:
            if old.payload["signature"] != signature:
                raise ResearchJobError("RESEARCH_REQUEST_CONFLICT")
            return self.get(owner, old.payload["job_id"])
        integration_runtime.check_enabled(AMAZON_SP)
        if not self.client.is_configured:
            raise ResearchJobError("SP_API_UNCONFIGURED", 503)
        generation, account = self.client.credential_scope, self.service.account()
        if catalog and (catalog["credential_generation"] != generation or catalog["account_scope"] != account):
            raise ResearchJobError("CREDENTIAL_SCOPE_CHANGED")
        catalog_job_id = catalog["job_id"] if catalog else None
        fingerprint = digest([owner, scope, generation, account, operation, parameters, catalog_job_id])
        stamp, job_id = now(), str(uuid.uuid4())
        record = dict(job_id=job_id, owner=owner, operation=operation, parameters=parameters, scope=scope,
                      input_hash=fingerprint, credential_generation=generation, account_scope=account,
                      status="queued", phase="queued", created_at=stamp, updated_at=stamp, finished_at=None,
                      cancel_requested=False, result=None, result_available=False, attempts_used=0, max_attempts=24 if operation == "reference_enrichment" else 6 if operation == "restrictions" else 4,
                      deadline_seconds=min(self.deadline_seconds, 90), error_code=None, progress={"completed": 0, "total": 1})
        if catalog_job_id:
            record["catalog_job_id"] = catalog_job_id
        with self.db.write() as tx:
            previous = tx.get(REQUESTS, key)
            if previous:
                if previous.payload["signature"] != signature:
                    raise ResearchJobError("RESEARCH_REQUEST_CONFLICT")
                return self.public(tx.get(self.namespace, previous.payload["job_id"]).payload)
            active = [row.payload for row in tx.list(self.namespace)
                      if row.payload["status"] not in TERMINAL or (
                          row.payload["phase"] == "collected" and row.payload["status"] in {"succeeded", "partial"}
                          and (row.payload.get("result") or {}).get("observed_at"))]
            same = next((row for row in active if row["input_hash"] == fingerprint), None)
            if same:
                record = same
            elif len(active) >= 8:
                raise ResearchJobError("RESEARCH_QUEUE_FULL", 429)
            else:
                tx.insert(self.namespace, job_id, record, created_at=stamp)
            tx.insert(REQUESTS, key, {"job_id": record["job_id"], "signature": signature, "owner": owner}, created_at=stamp)
        if self._wake:
            self._wake.set()
        return self.public(record)

    def get(self, owner, job_id):
        # A fresh batch may wait on the previous batch's seller cooldown.
        # Expose that wait without incrementing the retry count or mutating storage.
        with self.db.read() as tx:
            job = self._owned_result(owner, job_id, tx=tx)
            public = self.public(job)
            if job["operation"] == "pricing" and job["status"] == "queued":
                waits = [job.get("retry_not_before") or ""]
                waits.extend(until for _, until, account, generation in tx.list_fields(
                    self.namespace, ("$.pricing_next_at", "$.account_scope", "$.credential_generation"),
                    where={"$.operation": "pricing"}, limit=10000)
                    if until and generation == job["credential_generation"]
                    and account and json.loads(account) == job["account_scope"])
                if max(waits) > now():
                    public["retry_not_before"] = max(waits)
            return public

    def queued_jobs(self, tx):
        pending = super().queued_jobs(tx)
        if not any(job["operation"] == "pricing" for job in pending):
            return pending
        # Historical jobs can throttle a newer batch for the very same seller.
        stamp = now()
        records = tx.live_pricing_holds(stamp)
        cooldowns = {}
        for row in records:
            until = row.get("pricing_next_at")
            if until:
                scope = digest([row["credential_generation"], row["account_scope"]])
                cooldowns[scope] = max(until, cooldowns.get(scope, ""))
        return [row for row in pending if (
            row["operation"] != "pricing" or max(row.get("retry_not_before") or "",
                cooldowns.get(digest([row["credential_generation"], row["account_scope"]]), "")) <= stamp
        )]

    async def collect_job(self, job, checkpoint):
        if job["operation"] != "pricing":
            return await super().collect_job(job, checkpoint)
        asins = job.get("pricing_retry_asins") or job["parameters"]["asins"]
        return await self.service.research("pricing", {"asins": asins}, job["scope"], on_component=checkpoint,
                                           managed_pricing=True)

    def has_observations(self, job, checkpoint):
        return super().has_observations(job, checkpoint) or any(
            item.get("observed_at") for item in job.get("pricing_prior_results", []))

    def finish_collection(self, job, result, used):
        if job["operation"] != "pricing":
            return super().finish_collection(job, result, used)
        requested = set(job.get("pricing_retry_asins") or job["parameters"]["asins"])
        retry, delay = pricing_rate_limit(result, requested)
        stamp = datetime.now(timezone.utc)
        wait = max(self.pricing_interval, delay)
        # Enforce the seller's cooldown even when this job has exhausted its retries.
        cooldown = (stamp + timedelta(seconds=min(wait, 86400 * 7))).isoformat()
        prior = job.get("pricing_prior_results", [])
        if (retry and len(prior) < MAX_PRICING_RETRIES and used < job["max_attempts"]
                and (stamp + timedelta(seconds=wait)) < datetime.fromisoformat(job["created_at"]) + timedelta(hours=1)):
            self._patch(job["job_id"], status="queued", phase="retry_wait", attempts_used=used, error_code="HTTP_429",
                        retry_not_before=cooldown, pricing_next_at=cooldown, pricing_retry_asins=sorted(retry),
                        pricing_prior_results=[*prior, result], result=None)
            return
        all_requested = set(job["parameters"]["asins"])
        observed = {asin for item in [*prior, result]
                    for asin, _, _ in pricing_response_rows(item["components"]["competitive_summary"], all_requested)}
        status = "succeeded" if observed == all_requested else "partial" if observed else "failed"
        self._patch(job["job_id"], status=status, phase="finished", finished_at=now(), attempts_used=used,
                    pricing_next_at=cooldown if used > job.get("attempts_used", 0) or retry else None,
                    retry_not_before=None, error_code="HTTP_429" if retry else None)

    def keyword_catalog(self, owner, job_id, *, tx=None, allow_asins=False):
        if tx is None:
            with self.db.read() as read:
                return self.keyword_catalog(owner, job_id, tx=read, allow_asins=allow_asins)
        row = tx.get(self.namespace, job_id)
        if row is None or not self._owns(tx, row.payload, owner):
            raise ResearchJobError("RESEARCH_JOB_NOT_FOUND", 404)
        job = row.payload
        if job["operation"] != "catalog_search" or job["scope"]["marketplace"] != "US" or (not allow_asins and job["parameters"].get("asins")):
            raise ResearchJobError("POOL_KEYWORD_JOB_REQUIRED", 422)
        self._guard(job, tx=tx)
        public = self.public(job)
        if public.get("error_code") == "DISCOVERY_EXPIRED":
            raise ResearchJobError("DISCOVERY_EXPIRED")
        if public["status"] != "succeeded" or not public.get("catalog") or job["phase"] != "finished":
            raise ResearchJobError("RESEARCH_RESULT_NOT_READY")
        result_id = public["catalog"]["result_id"]
        if result_id is None:
            evidence = job["result"]["components"]["catalog_search"]["last_success"]
            if not valid_catalog_items(evidence["payload"]):
                raise ResearchJobError("CATALOG_RESPONSE_INVALID", 502)
            return job, job["result"]
        archive = tx.get(CATALOG_DISCOVERIES, result_id)
        if archive is None or archive.payload["expires_at"] <= datetime.now(timezone.utc).isoformat():
            raise ResearchJobError("DISCOVERY_EXPIRED")
        result = archive.payload["result"]
        if result["scope"] != job["scope"]:
            raise ResearchJobError("DISCOVERY_SCOPE_MISMATCH")
        return job, result

    def pricing_result(self, catalog_job, pricing_job_id, *, tx=None):
        return self.pool_research_result(catalog_job, pricing_job_id, "pricing", tx=tx)

    def catalog_reference(self, owner, job_id, asin):
        job, rows = self.catalog_references(owner, job_id, [asin])
        return job, rows[asin]

    def catalog_references(self, owner, job_id, asins):
        job, result = self.keyword_catalog(owner, job_id, allow_asins=True)
        rows = {row["asin"]: row for row in result["references"]}
        if not set(asins).issubset(rows):
            raise ResearchJobError("ASIN_NOT_IN_RESEARCH", 422)
        return job, {asin: rows[asin] for asin in asins}

    def pool_research_result(self, catalog_job, job_id, operation, *, tx=None):
        if tx is None:
            with self.db.read() as read:
                return self.pool_research_result(catalog_job, job_id, operation, tx=read)
        owner = catalog_job["owner"]
        job = self._owned_result(owner, job_id, tx=tx)
        allowed = {catalog_job["job_id"]}
        page = catalog_job
        while page["operation"] == "catalog_search" and page.get("catalog_job_id"):
            page = self._owned_result(owner, page["catalog_job_id"], tx=tx)
            if page["job_id"] in allowed:
                raise ResearchJobError("DISCOVERY_SCOPE_MISMATCH")
            allowed.add(page["job_id"])
        if job["operation"] != operation or job.get("catalog_job_id") not in allowed or job["scope"] != catalog_job["scope"]:
            raise ResearchJobError("DISCOVERY_SCOPE_MISMATCH")
        self._guard(job, tx=tx)
        if self.public(job)["status"] not in {"succeeded", "partial", "failed"}:
            raise ResearchJobError("RESEARCH_RESULT_NOT_READY")
        return job

    def _owns(self, tx, job, owner):
        return job.get("owner") == owner

    def _guard(self, job, *, tx=None):
        if self.client.credential_scope != job["credential_generation"] or self.service.account() != job["account_scope"]:
            raise ResearchJobError("CREDENTIAL_SCOPE_CHANGED")
        if job.get("catalog_job_id"):
            self.keyword_catalog(job["owner"], job["catalog_job_id"], tx=tx,
                                 allow_asins=job["operation"] == "reference_enrichment")

    def publish(self, job, result):
        if job["operation"] != "catalog_search":
            self._patch(job["job_id"], phase="finished")
            return
        if job.get("catalog_job_id"):
            parent, previous = self.keyword_catalog(job["owner"], job["catalog_job_id"])
            page = previous.get("catalog_pages", 1) + 1
            components = {**deepcopy(previous["components"]),
                          f"catalog_search_page_{page}": result["components"]["catalog_search"]}
            result = {**result, "components": components, "catalog_pages": page,
                      "catalog_root_job_id": previous.get("catalog_root_job_id", parent["job_id"]),
                      "observed_at": min(previous["observed_at"], result["observed_at"])}
            references = []
            for position, (item, evidence) in enumerate(catalog_observations(result), 1):
                reference = normalize_references({"items": [item]}, evidence, job["scope"])[0]
                reference["retrieval_position"] = position
                references.append(reference)
            result.update(references=references, result_count=len(references))
        catalog = archive_catalog(self.store, job["scope"]["keyword"], job["parameters"].get("asins", []), result)
        self._patch(job["job_id"], phase="finished", catalog=catalog, result=result)

    @staticmethod
    def public(row):
        value = AmazonResearchJobs.public(row)
        value.pop("owner", None)
        value.pop("pricing_next_at", None)
        value.pop("pricing_retry_asins", None)
        value.pop("pricing_prior_results", None)
        if row["operation"] == "pricing":
            requested = set(row["parameters"]["asins"])
            observed, priced = set(), set()
            for result in pricing_records(row):
                component = (result.get("components") or {}).get("competitive_summary") or {}
                for asin, _, amounts in pricing_response_rows(component, requested):
                    observed.add(asin)
                    if amounts:
                        priced.add(asin)
            value["pricing_coverage"] = {
                "requested": len(requested), "priced": sorted(priced),
                "no_price": sorted(observed - priced), "missing": sorted(requested - observed),
                "retrying": sorted(set(row.get("pricing_retry_asins") or []) - observed)
                            if row["status"] == "queued" else [],
            }
        if "page_token" in value.get("parameters", {}):
            value["parameters"].pop("page_token")
        if (value["phase"] == "collected" and value["status"] in {"succeeded", "partial"}
                and (row.get("result") or {}).get("observed_at")):
            value["status"] = "running"
        if value.get("catalog") and value.get("finished_at"):
            if datetime.now(timezone.utc) - datetime.fromisoformat(value["finished_at"]) > timedelta(hours=2):
                value.update(catalog=None, status="failed", error_code="DISCOVERY_EXPIRED")
            else:
                products = value["catalog"]["products"]
                if any("item_count" not in product for product in products):
                    quantities = {item["asin"]: catalog_quantities(item)
                                  for item, _ in catalog_observations(row.get("result") or {})}
                    for product in products:
                        if "item_count" not in product:
                            product.update(quantities.get(product["asin"], {}))
        if value["status"] == "failed" and not value.get("error_code"):
            components = ((row.get("result") or {}).get("components") or {}).values()
            codes = [(component.get("last_attempt") or {}).get("error_code") for component in components]
            defaults = {"pricing": "PRICING_UNAVAILABLE", "catalog_search": "CATALOG_UNAVAILABLE"}
            value["error_code"] = next((code for code in codes if code), defaults.get(row["operation"], "POOL_RESEARCH_UNAVAILABLE"))
        return value

    def recover_interrupted(self):
        super().recover_interrupted()
        with self.db.write() as tx:
            for row in tx.list(self.namespace):
                if row.payload["phase"] == "collected" and row.payload["status"] in {"succeeded", "partial"}:
                    tx.replace(self.namespace, row.id, {**row.payload, "phase": "finished",
                        "status": "interrupted", "error_code": "PROCESS_INTERRUPTED"},
                        expected_revision=row.revision, updated_at=now())


opportunity_discovery_jobs = OpportunityDiscoveryJobs()
