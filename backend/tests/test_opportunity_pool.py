"""Pool checks use the real queue and archive with official-shaped HTTP fixtures."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.services import opportunity_discovery_jobs as discovery
from app.services.amazon_research_jobs import ResearchJobError
from app.services.market_opportunity_service import CATALOG_DISCOVERIES
from app.services.opportunity_pool_service import read_pool
from test_amazon_market_research import FIXTURE, research

KEYWORD = "bathroom counter organizer set"
ASINS = ("B012345678", "B012345679", "B012345670", "B012345671")
MARKET = "ATVPDKIKX0DER"


@pytest.fixture
async def pool(research, monkeypatch):
    client, runtime, calls, store, _, service, _, account = research
    monkeypatch.setattr(discovery, "integration_runtime", runtime)
    queue = discovery.OpportunityDiscoveryJobs(store.db.path, store=store, service=service, client=client)
    await client._client.aclose()
    fixture = deepcopy(FIXTURE["catalog"])
    template = deepcopy(fixture["items"][0])
    fixture["items"] = [{**deepcopy(template), "asin": asin} for asin in ASINS]
    fixture.update(numberOfResults=42, pagination={"nextToken": "synthetic-page-only"})
    for item in fixture["items"][:2]:
        item["relationships"] = [{"marketplaceId": MARKET, "relationships": [{"parentAsins": ["B012345688"], "type": "VARIATION"}]}]
    fixture["items"][2]["relationships"] = [{"marketplaceId": MARKET, "relationships": [
        {"parentAsins": ["B012345688", "B012345689"], "type": "VARIATION"},
    ]}]

    async def respond(request):
        calls.append(request)
        if request.url.path == "/auth/o2/token":
            return httpx.Response(200, json={"access_token": "SYNTHETIC_TOKEN"})
        word = request.url.params.get("keywords")
        if word == "offline":
            return httpx.Response(403, json={"errors": [{"code": "Unauthorized"}]})
        if word == "no catalog matches":
            return httpx.Response(200, json={"items": [], "numberOfResults": 0})
        assert word == KEYWORD or request.url.params.get("identifiers")
        return httpx.Response(200, json=fixture)

    client._client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    return queue, store, calls, account


async def run_lookup(queue, keyword=KEYWORD, request="lookup", asins=None):
    task = queue.submit_discovery("owner", keyword, asins or [], request)
    return await queue.run_one(task["job_id"])


async def test_pool_keyword_only_uses_one_catalog_call_and_archived_evidence(pool):
    queue, store, calls, _ = pool
    count = len(store.list_opportunities())
    task = await run_lookup(queue, "  Bathroom Counter Organizer Set  ")
    assert calls[-1].url.params.get("keywords") == KEYWORD
    assert "identifiers" not in calls[-1].url.params
    result = read_pool("owner", task["job_id"], queue=queue)
    assert result["query"] == {"marketplace": "US", "keyword": KEYWORD}
    assert result["search_state"] == "candidates"
    snapshot = result["catalog_snapshot"]
    assert snapshot["sample_count"] == 4 and snapshot["has_next_page"]
    assert [len(row["references"]) for row in result["groups"]] == [2, 1, 1]
    for group in result["groups"]:
        assert "方向需求" in group["missing"]
        for item in group["references"]:
            assert item["source_evidence_id"] == snapshot["source_evidence_id"]
            assert item["observed_at"] == snapshot["observed_at"]
    assert read_pool("owner", task["job_id"], queue=queue) == result
    assert len(calls) == 2 and len(store.list_opportunities()) == count


async def test_pool_empty_failed_wrong_owner_scope_and_expiry_are_distinct(pool):
    queue, store, _, account = pool
    denied = await run_lookup(queue, "offline", "denied")
    assert denied["status"] == "failed" and denied["error_code"] == "HTTP_403"
    with pytest.raises(ResearchJobError, match="NOT_READY"):
        read_pool("owner", denied["job_id"], queue=queue)
    empty = await run_lookup(queue, "no catalog matches", "empty")
    result = read_pool("owner", empty["job_id"], queue=queue)
    assert result["search_state"] == "catalog_empty" and not result["groups"]
    assert result["catalog_snapshot"]["source_evidence_id"]
    with pytest.raises(ResearchJobError, match="JOB_NOT_FOUND"):
        read_pool("another-owner", empty["job_id"], queue=queue)
    asin_job = await run_lookup(queue, KEYWORD, "by-asin", [ASINS[0]])
    with pytest.raises(ResearchJobError, match="KEYWORD_JOB_REQUIRED"):
        read_pool("owner", asin_job["job_id"], queue=queue)
    task = await run_lookup(queue)
    result_id = task["catalog"]["result_id"]
    account["seller_id"] = "CHANGED"
    with pytest.raises(ResearchJobError, match="CREDENTIAL_SCOPE_CHANGED"):
        read_pool("owner", task["job_id"], queue=queue)
    account["seller_id"] = "SYNTHETICSELLER"
    with store.db.write() as tx:
        row = tx.get(CATALOG_DISCOVERIES, result_id)
        now = datetime.now(timezone.utc)
        tx.replace(CATALOG_DISCOVERIES, result_id,
                   {**row.payload, "expires_at": (now - timedelta(seconds=1)).isoformat()},
                   expected_revision=row.revision, updated_at=now.isoformat())
    with pytest.raises(ResearchJobError, match="DISCOVERY_EXPIRED"):
        read_pool("owner", task["job_id"], queue=queue)
