"""Short-lived catalog results on the shared Amazon research dispatcher."""

import uuid
from datetime import datetime, timedelta, timezone

from app.services.amazon_market_research_service import digest, now, valid_catalog_items
from app.services.amazon_research_jobs import AmazonResearchJobs, ResearchJobError, TERMINAL
from app.services.integration_runtime_service import AMAZON_SP, integration_runtime
from app.services.market_opportunity_service import CATALOG_DISCOVERIES, _key
from app.services.opportunity_discovery import archive_catalog

DISCOVERY_JOBS = "opportunity_discovery_jobs"
REQUESTS = "opportunity_discovery_requests"


class OpportunityDiscoveryJobs(AmazonResearchJobs):
    namespace = DISCOVERY_JOBS

    def submit_discovery(self, owner, keyword, asins, request_id):
        keyword = _key(keyword)
        if not keyword:
            raise ResearchJobError("INVALID_KEYWORD", 422)
        asins = sorted({asin.upper() for asin in asins})
        parameters = {"asins": asins} if asins else {"keyword": keyword, "page_size": 20}
        scope = {"marketplace": "US", "keyword": keyword}
        # Keep the catalog signature used by requests made before pool pricing.
        return self._submit(owner, request_id, "catalog_search", parameters, scope, digest([keyword, parameters]))

    def submit_pricing(self, owner, catalog_job_id, asins, request_id):
        asins = sorted(set(asin.upper() for asin in asins))
        parameters = {"asins": asins}
        signature = digest(["pricing", catalog_job_id, parameters])
        key = digest([owner, request_id])
        with self.db.read() as tx:
            previous = tx.get(REQUESTS, key)
            if previous:
                if previous.payload["signature"] != signature:
                    raise ResearchJobError("RESEARCH_REQUEST_CONFLICT")
                return self.public(tx.get(self.namespace, previous.payload["job_id"]).payload)
            catalog, result = self.keyword_catalog(owner, catalog_job_id, tx=tx)
        if not asins or not set(asins).issubset({row["asin"] for row in result["references"]}):
            raise ResearchJobError("ASIN_NOT_IN_RESEARCH", 422)
        return self._submit(owner, request_id, "pricing", parameters, catalog["scope"], signature, catalog=catalog)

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
        fingerprint = digest([owner, scope, generation, account, parameters, catalog_job_id]) if catalog else digest(
            [owner, scope, generation, account, parameters])
        stamp, job_id = now(), str(uuid.uuid4())
        record = dict(job_id=job_id, owner=owner, operation=operation, parameters=parameters, scope=scope,
                      input_hash=fingerprint, credential_generation=generation, account_scope=account,
                      status="queued", phase="queued", created_at=stamp, updated_at=stamp, finished_at=None,
                      cancel_requested=False, result=None, result_available=False, attempts_used=0, max_attempts=4,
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

    def keyword_catalog(self, owner, job_id, *, tx=None):
        if tx is None:
            with self.db.read() as read:
                return self.keyword_catalog(owner, job_id, tx=read)
        row = tx.get(self.namespace, job_id)
        if row is None or not self._owns(tx, row.payload, owner):
            raise ResearchJobError("RESEARCH_JOB_NOT_FOUND", 404)
        job = row.payload
        if job["operation"] != "catalog_search" or job["scope"]["marketplace"] != "US" or job["parameters"].get("asins"):
            raise ResearchJobError("POOL_KEYWORD_JOB_REQUIRED", 422)
        self._guard(job)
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
        job = self._owned_result(catalog_job["owner"], pricing_job_id, tx=tx)
        if job["operation"] != "pricing" or job.get("catalog_job_id") != catalog_job["job_id"]:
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
            self.keyword_catalog(job["owner"], job["catalog_job_id"], tx=tx)

    def publish(self, job, result):
        if job["operation"] == "pricing":
            self._patch(job["job_id"], phase="finished")
            return
        catalog = archive_catalog(self.store, job["scope"]["keyword"], job["parameters"].get("asins", []), result)
        self._patch(job["job_id"], phase="finished", catalog=catalog)

    @staticmethod
    def public(row):
        value = AmazonResearchJobs.public(row)
        value.pop("owner", None)
        if (value["phase"] == "collected" and value["status"] in {"succeeded", "partial"}
                and (row.get("result") or {}).get("observed_at")):
            value["status"] = "running"
        if value.get("catalog") and value.get("finished_at"):
            if datetime.now(timezone.utc) - datetime.fromisoformat(value["finished_at"]) > timedelta(hours=2):
                value.update(catalog=None, status="failed", error_code="DISCOVERY_EXPIRED")
        if value["status"] == "failed" and not value.get("error_code"):
            component_name = "competitive_summary" if row["operation"] == "pricing" else "catalog_search"
            component = ((row.get("result") or {}).get("components") or {}).get(component_name) or {}
            value["error_code"] = (component.get("last_attempt") or {}).get("error_code") or ("PRICING_UNAVAILABLE" if row["operation"] == "pricing" else "CATALOG_UNAVAILABLE")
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
