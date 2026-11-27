"""Short-lived catalog results on the shared Amazon research dispatcher."""

import uuid
from datetime import datetime, timedelta, timezone

from app.services.amazon_market_research_service import digest, now
from app.services.amazon_research_jobs import AmazonResearchJobs, ResearchJobError, TERMINAL
from app.services.integration_runtime_service import AMAZON_SP, integration_runtime
from app.services.market_opportunity_service import _key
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
        signature = digest([keyword, parameters])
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
        scope = {"marketplace": "US", "keyword": keyword}
        generation, account = self.client.credential_scope, self.service.account()
        fingerprint = digest([owner, scope, generation, account, parameters])
        stamp, job_id = now(), str(uuid.uuid4())
        record = dict(job_id=job_id, owner=owner, operation="catalog_search", parameters=parameters, scope=scope,
                      input_hash=fingerprint, credential_generation=generation, account_scope=account,
                      status="queued", phase="queued", created_at=stamp, updated_at=stamp, finished_at=None,
                      cancel_requested=False, result=None, result_available=False, attempts_used=0, max_attempts=4,
                      deadline_seconds=min(self.deadline_seconds, 90), error_code=None, progress={"completed": 0, "total": 1})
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

    def _owns(self, tx, job, owner):
        return job.get("owner") == owner

    def _guard(self, job):
        if self.client.credential_scope != job["credential_generation"] or self.service.account() != job["account_scope"]:
            raise ResearchJobError("CREDENTIAL_SCOPE_CHANGED")

    def publish(self, job, result):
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
            component = ((row.get("result") or {}).get("components") or {}).get("catalog_search") or {}
            value["error_code"] = (component.get("last_attempt") or {}).get("error_code") or "CATALOG_UNAVAILABLE"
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
