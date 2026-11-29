"""Pool checks use the real queue and archive with official-shaped HTTP fixtures."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone

import json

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

    fixture["items"][3]["relationships"] = [{"marketplaceId": MARKET, "relationships": [
        {"parentAsins": ["B012345688"], "type": "PACKAGE_HIERARCHY"},
    ]}]

    async def respond(request):
        calls.append(request)
        if request.url.path == "/auth/o2/token":
            return httpx.Response(200, json={"access_token": "SYNTHETIC_TOKEN"})
        if "/competitiveSummary" in request.url.path:
            responses = []
            for row in json.loads(request.content)["requests"]:
                asin = row["asin"]
                amounts = {ASINS[0]: [25], ASINS[1]: [15, 35], ASINS[2]: []}.get(asin)
                body = {"asin": asin, "marketplaceId": MARKET}
                if amounts is not None:
                    body["lowestPricedOffers"] = [{
                        "lowestPricedOffersInput": {"itemCondition": "New", "offerType": "Consumer"},
                        "offers": [{"listingPrice": {"amount": amount, "currencyCode": "USD"}} for amount in amounts],
                    }]
                responses.append({"status": {"statusCode": 403 if amounts is None else 200}, "request": row, "body": body})
            return httpx.Response(200, json={"responses": responses})
        word = request.url.params.get("keywords")
        if word == "offline":
            return httpx.Response(403, json={"errors": [{"code": "Unauthorized"}]})
        if word == "malformed catalog":
            return httpx.Response(200, json={"numberOfResults": 0})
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
    malformed = await run_lookup(queue, "malformed catalog", "malformed")
    assert malformed["status"] == "failed" and malformed["error_code"] == "CATALOG_RESPONSE_INVALID"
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


async def test_pool_pricing_is_scoped_idempotent_and_keeps_partial_observations(pool):
    queue, store, calls, account = pool
    catalog = await run_lookup(queue)
    with pytest.raises(ResearchJobError, match="ASIN_NOT_IN_RESEARCH"):
        queue.submit_pricing("owner", catalog["job_id"], ["B000000000"], "outside")
    with pytest.raises(ResearchJobError, match="JOB_NOT_FOUND"):
        queue.submit_pricing("other-owner", catalog["job_id"], list(ASINS), "wrong-owner")
    assert len(calls) == 2
    pending = queue.submit_pricing("owner", catalog["job_id"], list(ASINS), "quotes")
    assert queue.submit_pricing("owner", catalog["job_id"], list(reversed(ASINS)), "quotes")["job_id"] == pending["job_id"]
    assert queue.submit_pricing("owner", catalog["job_id"], list(ASINS), "quotes-alias")["job_id"] == pending["job_id"]
    with pytest.raises(ResearchJobError, match="REQUEST_CONFLICT"):
        queue.submit_pricing("owner", catalog["job_id"], [ASINS[0]], "quotes")
    finished = await queue.run_one(pending["job_id"])
    assert finished["status"] == "partial"
    result = read_pool("owner", catalog["job_id"], pricing_job_id=pending["job_id"], queue=queue)
    rows = {item["asin"]: item["price"] for group in result["groups"] for item in group["references"]}
    assert rows[ASINS[0]]["offer_points_usd"] == [25]
    assert rows[ASINS[1]]["offer_points_usd"] == [15, 35]
    assert rows[ASINS[0]]["state"] == rows[ASINS[1]]["state"] == "observed"
    assert rows[ASINS[0]]["source_evidence_id"].startswith("amazon_")
    assert rows[ASINS[2]]["state"] == "no_price"
    assert rows[ASINS[3]]["state"] == "unavailable" and rows[ASINS[3]]["error_code"] == "HTTP_403"
    later = read_pool("owner", catalog["job_id"], pricing_job_id=pending["job_id"], queue=queue,
                      now=datetime.now(timezone.utc) + timedelta(minutes=16))
    assert later["groups"][0]["references"][0]["price"]["state"] == "historical"
    other = await run_lookup(queue, request="another-run")
    assert len(calls) == 3  # LWA, one Catalog call, and one shared pricing call.
    with pytest.raises(ResearchJobError, match="SCOPE_MISMATCH"):
        read_pool("owner", other["job_id"], pricing_job_id=pending["job_id"], queue=queue)
    next_batch = queue.submit_pricing("owner", catalog["job_id"], list(ASINS), "changed")
    account["seller_id"] = "CHANGED"
    stopped = await queue.run_one(next_batch["job_id"])
    assert stopped["status"] == "failed" and stopped["error_code"] == "CREDENTIAL_SCOPE_CHANGED"
    assert len(calls) == 3 and len(store.list_opportunities()) == 1


async def test_pool_uses_reproducible_exact_keyword_demand_and_distinguishes_zero(pool, tmp_path):
    from app.services.market_import_service import MarketImportStore

    queue, store, calls, _ = pool
    current = store.create({"keyword": KEYWORD}, request_id="pool-current")["opportunity"]
    now = datetime.now(timezone.utc)
    recent = now - timedelta(days=1)
    archived = MarketImportStore(store.db.path, tmp_path / "originals")
    report = archived.commit(
        f"keyword,search_volume,period\n{KEYWORD},0,{recent:%Y-%m}\n".encode(),
        filename="observation.csv", import_type="traffic_keywords", keyword=KEYWORD,
        report_date=recent.isoformat(), data_mode="observed", source_reference="Synthetic seller report declaration",
    )["record"]
    archived.commit(b"keyword,search_volume,period\nbathroom,4500,2026-10\n",
                    filename="different.csv", import_type="traffic_keywords", keyword="bathroom",
                    report_date=recent.isoformat(), data_mode="observed", source_reference="Another keyword")
    old = now - timedelta(days=80)
    archived.commit(f"keyword,units_sold,period\n{KEYWORD},16,{old:%Y-%m}\n".encode(),
                    filename="historic.csv", import_type="traffic_keywords", keyword=KEYWORD,
                    report_date=recent.isoformat(), data_mode="observed", source_reference="Historical rows")
    newer = store.add_demand_evidence(current["opportunity_id"], {
        "metric": "CONVERSION_RATE", "value": .12, "period": "最近 7 天", "source_reference": "Manual source",
        "captured_at": recent.isoformat(), "data_mode": "observed", "summary": "Synthetic manual observation",
    }, expected_revision=current["revision"], request_id="manual-demand")["opportunity"]
    task = await run_lookup(queue)
    result = read_pool("owner", task["job_id"], queue=queue, opportunity_id=current["opportunity_id"])
    evidence = {item["metric"]: item for item in result["demand"]}
    assert evidence["SEARCH_VOLUME"]["value"] == 0 and evidence["SEARCH_VOLUME"]["state"] == "zero"
    assert evidence["SEARCH_VOLUME"]["import_id"] == report["import_id"]
    assert evidence["SEARCH_VOLUME"]["source_reference"] == report["source_reference"]
    assert evidence["SEARCH_VOLUME"]["source_declaration"] == report["source_declaration"]
    assert evidence["UNITS_SOLD"]["state"] == "historical"
    assert evidence["CONVERSION_RATE"]["state"] == "positive"
    assert all("方向需求" in group["missing"] and "复购" in group["missing"] for group in result["groups"])
    store.update(current["opportunity_id"], {"category": "bath"}, expected_revision=newer["revision"])
    changed = read_pool("owner", task["job_id"], queue=queue, opportunity_id=current["opportunity_id"])
    assert [row["metric"] for row in changed["demand"]] == ["SEARCH_VOLUME", "UNITS_SOLD"]
    assert len(calls) == 2
