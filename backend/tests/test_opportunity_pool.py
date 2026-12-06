"""Pool checks use the real queue and archive with official-shaped HTTP fixtures."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone

import json

import httpx
import pytest

from app.services import opportunity_discovery_jobs as discovery
from app.services.amazon_research_jobs import ResearchJobError
from app.services.market_opportunity_service import CATALOG_DISCOVERIES, OPPORTUNITIES, OPPORTUNITY_REQUESTS
from app.services.opportunity_pool_service import read_pool
from test_amazon_market_research import FIXTURE, research

KEYWORD = "bathroom counter organizer set"
ASINS = ("B012345678", "B012345679", "B012345670", "B012345671")
MARKET = "ATVPDKIKX0DER"
MORE_ASINS = ("B012345672", "B012345673")


@pytest.fixture
async def pool(research, monkeypatch):
    client, runtime, calls, store, _, service, _, account = research
    monkeypatch.setattr(discovery, "integration_runtime", runtime)
    queue = discovery.OpportunityDiscoveryJobs(store.db.path, store=store, service=service, client=client)
    queue.pricing_interval = 0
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
                amounts = {ASINS[0]: [25], ASINS[1]: [15, 35], ASINS[2]: [], MORE_ASINS[0]: [27]}.get(asin)
                body = {"asin": asin, "marketplaceId": MARKET}
                if amounts is not None:
                    body["lowestPricedOffers"] = [{
                        "lowestPricedOffersInput": {"itemCondition": "New", "offerType": "Consumer"},
                        "offers": [{"listingPrice": {"amount": amount, "currencyCode": "USD"}} for amount in amounts],
                    }]
                responses.append({"status": {"statusCode": 403 if amounts is None else 200}, "request": row, "body": body})
            return httpx.Response(200, json={"responses": responses})
        if "/feesEstimate" in request.url.path:
            rows = []
            for entry in json.loads(request.content):
                estimate = entry["FeesEstimateRequest"]
                rows.append({"FeesEstimateResult": {"Status": "Success", "FeesEstimateIdentifier": {
                    "IdType": entry["IdType"], "IdValue": entry["IdValue"], "MarketplaceId": MARKET,
                    "SellerInputIdentifier": estimate["Identifier"], "IsAmazonFulfilled": estimate["IsAmazonFulfilled"],
                    "PriceToEstimateFees": estimate["PriceToEstimateFees"],
                }, "FeesEstimate": {"TotalFeesEstimate": {"CurrencyCode": "USD", "Amount": 6.5}}}})
            return httpx.Response(200, json=rows)
        if "/listings/" in request.url.path:
            asin = request.url.params["asin"]
            if asin == ASINS[2]:
                return httpx.Response(403, json={"errors": [{"code": "Unauthorized"}]})
            return httpx.Response(200, json={"restrictions": [] if asin == ASINS[0] else [
                {"marketplaceId": MARKET, "conditionType": "new_new", "reasons": [{"reasonCode": "APPROVAL_REQUIRED"}]},
            ]})
        word = request.url.params.get("keywords")
        if word == "offline":
            return httpx.Response(403, json={"errors": [{"code": "Unauthorized"}]})
        if word == "malformed catalog":
            return httpx.Response(200, json={"numberOfResults": 0})
        if word == "no catalog matches":
            return httpx.Response(200, json={"items": [], "numberOfResults": 0})
        cursor = request.url.params.get("pageToken")
        if word == "expand denied" and cursor:
            return httpx.Response(403, json={"errors": [{"code": "Unauthorized"}]})
        if cursor:
            assert cursor in {"synthetic-page-only", "synthetic-third-page"}
            page = 0 if cursor == "synthetic-page-only" else 1
            item = {**deepcopy(template), "asin": MORE_ASINS[page]}
            item["summaries"][0]["itemName"] = f"Later page {page + 2}"
            duplicate = deepcopy(fixture["items"][0])
            duplicate["summaries"][0]["itemName"] = "Later duplicate must not replace earlier observation"
            next_token = "synthetic-third-page" if page == 0 else "synthetic-fourth-page"
            return httpx.Response(200, json={"items": [duplicate, item], "numberOfResults": 42, "pagination": {"nextToken": next_token}})
        assert word in {KEYWORD, "expand denied"} or request.url.params.get("identifiers")
        return httpx.Response(200, json=fixture)

    client._client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    return queue, store, calls, account


async def run_lookup(queue, keyword=KEYWORD, request="lookup", asins=None):
    task = queue.submit_discovery("owner", keyword, asins or [], request)
    return await queue.run_one(task["job_id"])


async def test_review_reuses_asin_catalog_without_broadening_keyword_pool_access(pool):
    queue, _, _, _ = pool
    lookup = await run_lookup(queue, asins=[ASINS[0]])
    assert lookup["status"] == "succeeded"
    catalog_id = lookup["job_id"]
    with pytest.raises(ResearchJobError, match="POOL_KEYWORD_JOB_REQUIRED"):
        queue.keyword_catalog("owner", catalog_id)
    with pytest.raises(ResearchJobError, match="ASIN_NOT_IN_RESEARCH"):
        queue.submit_pool_research("owner", catalog_id, "reference_enrichment", [ASINS[1]], "not-listed")
    with pytest.raises(ResearchJobError, match="RESEARCH_JOB_NOT_FOUND"):
        queue.submit_pool_research("other", catalog_id, "reference_enrichment", [ASINS[0]], "not-owner")
    task = queue.submit_pool_research("owner", catalog_id, "reference_enrichment", [ASINS[0]], "review")
    assert task["operation"] == "reference_enrichment" and task["parameters"]["asins"] == [ASINS[0]]
    assert queue.submit_pool_research("owner", catalog_id, "reference_enrichment", [ASINS[0]], "review")["job_id"] == task["job_id"]

    keyword = await run_lookup(queue, request="keyword")
    price = queue.submit_pricing("owner", keyword["job_id"], [ASINS[0]], "price")
    review = queue.submit_pool_research("owner", keyword["job_id"], "reference_enrichment", [ASINS[0]], "review-keyword")
    assert price["job_id"] != review["job_id"]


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


async def test_pricing_jobs_wait_for_retry_after_and_only_requery_throttled_asins(pool, monkeypatch):
    from test_opportunity_backup_integration import backup_module

    queue, store, _, _ = pool
    queue.pricing_interval = 31
    catalog = await run_lookup(queue)
    original = queue.client.get_competitive_summary_official
    requests = []

    async def throttle_once(asins, *args, **kwargs):
        requests.append(asins)
        response = await original(asins, *args, **kwargs)
        if len(requests) == 1:
            row = next(row for row in response["responses"] if row["request"]["asin"] == ASINS[1])
            row.update(status={"statusCode": 429}, headers={"Retry-After": "45"})
            response.response_metadata["valid_result_indices"] = queue.client._valid_pricing_indices(response, asins)
        return response

    monkeypatch.setattr(queue.client, "get_competitive_summary_official", throttle_once)
    first = queue.submit_pricing("owner", catalog["job_id"], list(ASINS[:2]), "rate-limit")
    queued = await queue.run_one(first["job_id"])
    assert queued["status"] == "queued"
    retry = datetime.fromisoformat(queued["retry_not_before"])
    started = datetime.fromisoformat(queued["updated_at"])
    assert timedelta(seconds=44) <= retry - started <= timedelta(seconds=45)
    previous = discovery.pricing_records(queue._get(first["job_id"]))[0]
    second = queue.submit_pricing("owner", catalog["job_id"], [ASINS[2]], "next-pricing")
    assert queue.get("owner", second["job_id"])["retry_not_before"] == queued["retry_not_before"]
    assert queue.get("owner", first["job_id"])["pricing_coverage"] == {
        "requested": 2, "priced": [ASINS[0]], "no_price": [], "missing": [ASINS[1]], "retrying": [ASINS[1]]}
    assert await queue.run_one(second["job_id"]) is None
    assert queue.peek_queued() is None
    other = await run_lookup(queue, request="catalog-during-cooldown")
    assert other["status"] == "succeeded"

    monkeypatch.setattr(discovery, "now", lambda: retry.isoformat())
    assert queue.peek_queued()["job_id"] == first["job_id"]
    done = await queue.run_one(first["job_id"])
    assert done["status"] == "succeeded" and done["attempts_used"] == 2
    assert requests == [list(ASINS[:2]), [ASINS[1]]]
    result = read_pool("owner", catalog["job_id"], pricing_job_id=first["job_id"], queue=queue)
    prices = {item["asin"]: item["price"] for group in result["groups"] for item in group["references"]}
    assert prices[ASINS[0]]["offer_points_usd"] == [25]
    assert prices[ASINS[0]]["observed_at"] == previous["observed_at"]
    assert prices[ASINS[1]]["offer_points_usd"] == [15, 35]
    selection = {"kind": "catalog", "result_id": catalog["catalog"]["result_id"], "asins": list(ASINS[:2]),
                 "discovery_job_id": catalog["job_id"], "pricing_job_id": first["job_id"]}
    opportunity = store.create({"keyword": KEYWORD, "selection": selection}, request_id="save-prices",
                               catalog_owner="owner", queue=queue)["opportunity"]
    snapshots = [row for row in opportunity["research_results"] if row.get("pool_pricing_origin")]
    assert {tuple(row["reference_asins"]) for row in snapshots} == {(ASINS[0],), (ASINS[1],)}
    backup_module().inspect_database(store.db.path)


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
    earlier = recent - timedelta(hours=1)
    archive_duplicate_metric_id = archived.commit(
        f"keyword,search_volume,period\n{KEYWORD},400,{earlier:%Y-%m}\n".encode(),
        filename="earlier.csv", import_type="traffic_keywords", keyword=KEYWORD,
        report_date=earlier.isoformat(), data_mode="observed", source_reference="Earlier same-keyword declaration",
    )["record"]
    assert archive_duplicate_metric_id["available_metrics"][0]["metric_id"] == report["available_metrics"][0]["metric_id"]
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
    assert evidence["SEARCH_VOLUME"]["evidence_id"] == f'{report["import_id"]}:{report["available_metrics"][0]["metric_id"]}'
    assert evidence["SEARCH_VOLUME"]["source_reference"] == report["source_reference"]
    assert evidence["SEARCH_VOLUME"]["source_declaration"] == report["source_declaration"]
    assert evidence["UNITS_SOLD"]["state"] == "historical"
    assert evidence["CONVERSION_RATE"]["state"] == "positive"
    assert all("方向需求" in group["missing"] and "复购" in group["missing"] for group in result["groups"])
    store.update(current["opportunity_id"], {"category": "bath"}, expected_revision=newer["revision"])
    changed = read_pool("owner", task["job_id"], queue=queue, opportunity_id=current["opportunity_id"])
    assert [row["metric"] for row in changed["demand"]] == ["SEARCH_VOLUME", "UNITS_SOLD"]
    assert len(calls) == 2


async def test_pool_selection_updates_current_opportunity_once_and_preserves_reference_history(pool):
    from app.core.selection_db import RevisionConflict
    from app.services.market_opportunity_service import OpportunityError
    from test_opportunity_backup_integration import backup_module

    queue, store, calls, _ = pool
    catalog = await run_lookup(queue)
    opportunity = store.create({"keyword": KEYWORD}, request_id="pool-target")["opportunity"]
    identity = opportunity["opportunity_id"]
    for note in ("Original user note", "Keep this note"):
        opportunity = store.add_reference(identity, {"asin": ASINS[0], "role": "benchmark", "note": note},
            expected_revision=opportunity["revision"], request_id="manual-" + note.replace(" ", "_"))["opportunity"]
    original = opportunity["references"][0]
    version = opportunity["revision"]
    body = {"discovery_job_id": catalog["job_id"], "asins": [ASINS[0], ASINS[2]]}

    def save(payload=body, *, revision=version, token="catalog-binding", owner="owner"):
        return store.bind_catalog_selection(identity, payload, owner=owner, expected_revision=revision,
                                            request_id=token, queue=queue)

    result = save()
    saved = result["opportunity"]
    assert saved["revision"] == version + 1 and not result["reused"]
    assert len(saved["research_results"]) == 1 and saved["demand_evidence"] == []
    assert not saved["readiness"]["is_sampling_approved"]
    one, two = saved["references"]
    assert one["reference_id"] == original["reference_id"]
    assert one["role"] == "benchmark" and one["note"] == original["note"]
    assert len(one["evidence_history"]) == 2
    assert one["evidence_history"][0] == original["evidence_history"][0]
    assert one["evidence_history"][1]["note"] == original["note"]
    assert two["role"] == "direct" and two["asin"] == ASINS[2]
    assert one["research_result_id"] == two["research_result_id"] == result["entity_id"]
    assert saved["research_results"][0]["discovery_result_id"] == catalog["catalog"]["result_id"]

    assert save({"discovery_job_id": catalog["job_id"], "asins": [ASINS[2], ASINS[0], ASINS[0]]})["reused"]
    with pytest.raises(OpportunityError, match="同一请求"):
        save({**body, "asins": [ASINS[1]]})
    with pytest.raises(OpportunityError, match="同一请求"):
        save(owner="another-owner")
    with pytest.raises(RevisionConflict):
        save(token="stale-tab")
    assert save(token="repeat", revision=saved["revision"])["opportunity"] == saved
    expanded = save({**body, "asins": [ASINS[1]]}, token="another-asin", revision=saved["revision"])["opportunity"]
    assert len(expanded["references"]) == 3 and len(expanded["research_results"]) == 1
    assert len(calls) == 2

    # The archived source remains resolvable after the short-lived lookup has
    # expired and after a later user action moves this reference to history.
    store.add_reference(identity, {"asin": ASINS[0], "note": "Different research action"},
                        expected_revision=expanded["revision"], request_id="manual-after-bind")
    backup_module().inspect_database(store.db.path)


async def test_pool_selection_rejects_expired_wrong_scope_wrong_owner_and_concurrent_updates(pool):
    import asyncio
    from app.core.selection_db import RevisionConflict
    from app.services.market_opportunity_service import OpportunityError

    queue, store, calls, account = pool
    catalog = await run_lookup(queue)
    current = store.create({"keyword": KEYWORD}, request_id="current-target")["opportunity"]
    archived = store.create({"keyword": KEYWORD}, request_id="archive-target")["opportunity"]
    archived = store.update(archived["opportunity_id"], {"status": "archived"}, expected_revision=archived["revision"])["opportunity"]
    mismatched = store.create({"keyword": "bathroom"}, request_id="scope-target")["opportunity"]
    body = {"discovery_job_id": catalog["job_id"], "asins": [ASINS[0]]}

    def save(target=current, payload=body, owner="owner", request_id="should-not-write"):
        return store.bind_catalog_selection(target["opportunity_id"], payload, owner=owner,
            expected_revision=target["revision"], request_id=request_id, queue=queue)

    def ledger():
        with store.db.read() as tx:
            return tx.list(OPPORTUNITIES), tx.list(OPPORTUNITY_REQUESTS)

    before = ledger()
    with pytest.raises(OpportunityError) as error:
        save(archived)
    assert error.value.code == "OPPORTUNITY_ARCHIVED"
    with pytest.raises(OpportunityError) as error:
        save(mismatched)
    assert error.value.code == "DISCOVERY_SCOPE_MISMATCH"
    with pytest.raises(OpportunityError) as error:
        save(payload={**body, "asins": ["B000000000"]})
    assert error.value.code == "ASIN_NOT_IN_RESEARCH"
    with pytest.raises(ResearchJobError, match="JOB_NOT_FOUND"):
        save(owner="other-owner")
    account["seller_id"] = "DIFFERENT"
    with pytest.raises(ResearchJobError, match="CREDENTIAL_SCOPE_CHANGED"):
        save()
    account["seller_id"] = "SYNTHETICSELLER"
    assert ledger() == before

    identity = current["opportunity_id"]
    def change_opportunity():
        return store.update(identity, {"category": "bathroom"}, expected_revision=current["revision"])
    concurrent = await asyncio.gather(
        asyncio.to_thread(change_opportunity), asyncio.to_thread(save, request_id="concurrent"), return_exceptions=True,
    )
    assert sum(isinstance(item, RevisionConflict) for item in concurrent) == 1
    after = store.get(identity)
    assert after["revision"] == current["revision"] + 1
    if isinstance(concurrent[0], RevisionConflict):
        assert after["category"] == current["category"] and len(after["references"]) == 1
    else:
        assert after["category"] == "bathroom" and not after["references"]

    now = datetime.now(timezone.utc)
    with store.db.write() as tx:
        row = tx.get(CATALOG_DISCOVERIES, catalog["catalog"]["result_id"])
        tx.replace(CATALOG_DISCOVERIES, row.id, {**row.payload, "expires_at": (now - timedelta(seconds=1)).isoformat()},
                   expected_revision=row.revision, updated_at=now.isoformat())
    with pytest.raises(ResearchJobError, match="DISCOVERY_EXPIRED"):
        save(after, request_id="expired")
    assert store.get(identity) == after and len(calls) == 2


async def test_pool_creates_from_matching_job_and_handles_http_revision_contract(pool, monkeypatch):
    from types import SimpleNamespace
    from fastapi import FastAPI
    from app.api.v1 import opportunities
    from app.services.market_opportunity_service import OpportunityError

    queue, store, calls, _ = pool
    catalog = await run_lookup(queue)
    other_catalog = await run_lookup(queue, request="other-lookup")
    selection = {"kind": "catalog", "result_id": catalog["catalog"]["result_id"], "asins": [ASINS[1]],
                 "discovery_job_id": catalog["job_id"]}
    with pytest.raises(OpportunityError, match="目录与任务"):
        store.create({"keyword": KEYWORD, "selection": {**selection, "result_id": other_catalog["catalog"]["result_id"]}},
                     request_id="bad-catalog", catalog_owner="owner", queue=queue)

    app = FastAPI()
    app.include_router(opportunities.router, prefix="/api/v1/opportunities")
    app.dependency_overrides[opportunities.require_owner] = lambda: SimpleNamespace(id="owner")
    monkeypatch.setattr(opportunities, "market_opportunity_store", store)
    monkeypatch.setattr(discovery, "opportunity_discovery_jobs", queue)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        base = "/api/v1/opportunities"
        payload = {"keyword": KEYWORD, "user_scenario": "home storage", "selection": selection, "request_id": "new-from-pool",
                   "page_observation": {"captured_at": datetime.now(timezone.utc).isoformat(),
                   "amazon_badge": {"asin": ASINS[1], "label": "1k+", "regular_price_usd": 24.99,
                                    "member_price_usd": 22.99, "promo_price_usd": 20.99}}}
        invalid = await client.post(base, json={**payload, "selection": {**selection, "asins": [ASINS[0]]}})
        assert invalid.status_code == 422
        created = await client.post(base, json=payload)
        assert created.status_code == 200, created.text
        value = created.json()["data"]["opportunity"]
        assert len(value["references"]) == 1
        assert value["research_results"][0]["discovery_job_id"] == catalog["job_id"]
        assert len(value["demand_evidence"]) == 1
        assert value["demand_evidence"][0]["amazon_badge"]["promo_price_usd"] == 20.99
        assert not value["demand_evidence"][0]["is_demand_evidence"]
        assert value["decision_analysis"]["demand"] == {"state": "unknown", "page_badge": "1K+"}
        assert value["decision_analysis"]["next_step"] == "DEMAND_TREND_MISSING"
        replay = await client.post(base, json=payload)
        assert replay.status_code == 200 and replay.json()["data"]["reused"]
        path = f"{base}/{value['opportunity_id']}/catalog-selection"
        payload = {"discovery_job_id": catalog["job_id"], "asins": [ASINS[2]], "request_id": "add-more"}
        absent = await client.post(path, json=payload)
        assert absent.status_code == 428
        update = await client.post(path, headers={"If-Match": '"1"'}, json=payload)
        assert update.status_code == 200, update.text
        assert len(update.json()["data"]["opportunity"]["research_results"]) == 1
        retry = await client.post(path, headers={"If-Match": '"1"'}, json=payload)
        assert retry.status_code == 200 and retry.json()["data"]["reused"]
        conflict = await client.post(path, headers={"If-Match": '"1"'}, json={**payload, "request_id": "new-tab"})
        assert conflict.status_code == 409 and conflict.json()["detail"]["code"] == "REVISION_CONFLICT"
    assert len(calls) == 2


def test_groups_merge_only_catalog_shape_agreement_after_confirmed_variation_deduplication():
    from app.services.amazon_market_research_service import normalize_references
    from app.services.opportunity_pool_service import group_references

    parent = "B012345688"
    template = deepcopy(FIXTURE["catalog"]["items"][0])
    items = [{"asin": asin, "productTypes": [{"marketplaceId": MARKET, "productType": "STORAGE_RACK"}],
              "summaries": [{"marketplaceId": MARKET, "browseClassification": {
                  "classificationId": "111", "displayName": "Bathroom Organizers",
              }, "style": "Stackable", "itemName": asin, "packageQuantity": 2}],
              "dimensions": [{"marketplaceId": MARKET, "item": {
                  "length": {"unit": "inches", "value": 10}, "width": {"unit": "centimeters", "value": 12},
                  "height": {"unit": "mm", "value": 110},
              }}]} for asin in ASINS]
    for item in items[:2]:
        item["relationships"] = [{"marketplaceId": MARKET, "relationships": [{"parentAsins": [parent], "type": "VARIATION"}]}]
    items[2]["summaries"][0]["style"] = " stackable "
    items[3]["summaries"][0].pop("style")
    items[3]["dimensions"] = template.get("dimensions") or []
    payload = {"items": items}
    evidence = {"source_evidence_id": "catalog_fixture", "evidence_version": "snapshot", "observed_at": "2026-11-29T09:00:00+00:00"}
    references = normalize_references(payload, evidence, {"marketplace": "US", "keyword": KEYWORD})
    form, separate = group_references(references, items)
    assert form["kind"] == "form" and form["title"] == "Bathroom Organizers · Stackable"
    assert form["independent_samples"] == 2
    assert [item["family_key"] for item in form["references"]] == [f"family:{parent}", f"family:{parent}", f"asin:{ASINS[2]}"]
    assert form["references"][0]["spec"]["item_dimensions_cm"] == {"length": 25.4, "width": 12, "height": 11}
    assert form["references"][0]["spec"]["package_quantity"] == 2
    assert separate["references"][0]["asin"] == ASINS[3] and separate["kind"] == "asin"
    # One inconsistent child does not pull the entire family into a form.
    items[1]["summaries"][0]["style"] = "Tray"
    assert [group["kind"] for group in group_references(references, items)] == ["family", "form", "asin"]


async def test_selected_prices_archive_only_verified_rows_and_deduplicate_with_reference_replay(pool):
    from app.services.market_opportunity_service import OpportunityError
    from test_opportunity_backup_integration import backup_module

    queue, store, calls, _ = pool
    catalog = await run_lookup(queue)
    pricing = queue.submit_pricing("owner", catalog["job_id"], list(ASINS), "price-batch")
    pricing = await queue.run_one(pricing["job_id"])
    assert pricing["status"] == "partial"
    current = store.create({"keyword": KEYWORD}, request_id="prices-target")["opportunity"]
    current = store.add_reference(current["opportunity_id"], {"asin": ASINS[0], "role": "benchmark", "note": "keep"},
                                  expected_revision=current["revision"], request_id="benchmark")["opportunity"]
    identity = current["opportunity_id"]
    selection = {"discovery_job_id": catalog["job_id"], "pricing_job_id": pricing["job_id"],
                 "asins": [ASINS[0], ASINS[2], ASINS[3]]}
    saved = store.bind_catalog_selection(identity, selection, owner="owner", expected_revision=current["revision"],
                                         request_id="with-prices", queue=queue)["opportunity"]
    price_record = saved["research_results"][1]
    origin = price_record["pool_pricing_origin"]
    success = price_record["components"]["competitive_summary"]["last_success"]
    assert origin["job_id"] == pricing["job_id"] and origin["status"] == "partial"
    assert price_record["reference_asins"] == [ASINS[0]]
    assert [row["body"]["asin"] for row in success["payload"]["responses"]] == [ASINS[0]]
    assert saved["decision_analysis"]["reference_prices"][0]["price"]["price_min_usd"] == 25
    assert saved["decision_analysis"]["fresh_price_count"] == 0  # The selected priced sample remains a benchmark.
    assert saved["references"][0]["role"] == "benchmark" and saved["references"][0]["note"] == "keep"
    replay = store.bind_catalog_selection(identity, selection, owner="owner", expected_revision=current["revision"],
                                          request_id="with-prices", queue=queue)
    assert replay["reused"] and replay["opportunity"] == saved
    for request in ("independent-repeat", "another-repeat"):
        assert store.bind_catalog_selection(identity, selection, owner="owner", expected_revision=saved["revision"],
                                            request_id=request, queue=queue)["opportunity"] == saved
    with pytest.raises(OpportunityError, match="同一请求"):
        store.bind_catalog_selection(identity, {**selection, "pricing_job_id": None}, owner="owner",
                                    expected_revision=current["revision"], request_id="with-prices", queue=queue)
    backup_module().inspect_database(store.db.path)
    assert len(calls) == 3


async def test_new_opportunity_quote_binding_checks_catalog_lineage_and_preserves_aged_quotes(pool):
    queue, store, calls, _ = pool
    catalog = await run_lookup(queue)
    pricing = await queue.run_one(queue.submit_pricing("owner", catalog["job_id"], [ASINS[0]], "price-old")["job_id"])
    other = await run_lookup(queue, request="other-catalog")
    args = {"catalog_owner": "owner", "queue": queue}
    selection = {"kind": "catalog", "result_id": catalog["catalog"]["result_id"],
                 "discovery_job_id": catalog["job_id"], "pricing_job_id": pricing["job_id"], "asins": [ASINS[0]]}
    size = len(store.list_opportunities())
    with pytest.raises(ResearchJobError, match="SCOPE_MISMATCH"):
        store.create({"keyword": KEYWORD, "selection": {**selection, "discovery_job_id": other["job_id"],
                      "result_id": other["catalog"]["result_id"]}}, request_id="cross-job", **args)
    assert len(store.list_opportunities()) == size
    saved = store.create({"keyword": KEYWORD, "selection": selection}, request_id="new-prices", **args)["opportunity"]
    assert saved["decision_analysis"]["competitors"][0]["price"]["price_min_usd"] == 25
    from app.services.opportunity_decision import build_opportunity_decision
    later = datetime.now(timezone.utc) + timedelta(minutes=16)
    assert build_opportunity_decision(saved, now=later)["competitors"][0]["price"]["state"] == "historical"
    assert store.create({"keyword": KEYWORD, "selection": selection}, request_id="new-prices", **args)["reused"]
    assert len(calls) == 3


async def test_expansion_uses_only_server_cursor_and_keeps_cross_page_provenance(pool):
    from test_opportunity_backup_integration import backup_module

    queue, store, calls, _ = pool
    first = await run_lookup(queue)
    root = first["job_id"]
    earlier = read_pool("owner", root, queue=queue)
    old_quote = queue.submit_pricing("owner", root, [ASINS[0]], "old-quote")
    await queue.run_one(old_quote["job_id"])
    with pytest.raises(ResearchJobError, match="SCOPE_MISMATCH"):
        queue.submit_discovery("owner", "different keyword", [], "cross-scope", expand_from=root)
    with pytest.raises(ResearchJobError, match="JOB_NOT_FOUND"):
        queue.submit_discovery("other", KEYWORD, [], "cross-owner", expand_from=root)
    next_job = queue.submit_discovery("owner", KEYWORD, [], "append", expand_from=root)
    assert "page_token" not in next_job["parameters"]
    assert queue.submit_discovery("owner", KEYWORD, [], "append-again", expand_from=root)["job_id"] == next_job["job_id"]
    next_job = await queue.run_one(next_job["job_id"])
    assert calls[-1].url.params["pageToken"] == "synthetic-page-only"
    next_id = next_job["job_id"]
    next_quote = await queue.run_one(queue.submit_pricing("owner", next_id, [MORE_ASINS[0]], "next-quote")["job_id"])
    view = read_pool("owner", next_id, pricing_job_ids=[old_quote["job_id"], next_quote["job_id"]], queue=queue)
    assert view["catalog_snapshot"]["pages"] == 2 and view["catalog_snapshot"]["root_job_id"] == root
    assert view["catalog_snapshot"]["sample_count"] == 5
    by_asin = {item["asin"]: item for group in view["groups"] for item in group["references"]}
    assert by_asin[ASINS[0]]["source_evidence_id"] == earlier["catalog_snapshot"]["source_evidence_id"]
    assert by_asin[MORE_ASINS[0]]["source_evidence_id"] != earlier["catalog_snapshot"]["source_evidence_id"]
    assert by_asin[ASINS[0]]["price"]["pricing_job_id"] == old_quote["job_id"]
    assert by_asin[MORE_ASINS[0]]["price"]["offer_points_usd"] == [27]
    result = store.create({"keyword": KEYWORD, "selection": {
        "kind": "catalog", "result_id": next_job["catalog"]["result_id"], "discovery_job_id": next_id,
        "asins": [ASINS[0], MORE_ASINS[0]], "pricing_jobs": [old_quote["job_id"], next_quote["job_id"]],
    }}, catalog_owner="owner", request_id="save-pages", queue=queue)["opportunity"]
    assert {row["asin"]: row["source_evidence_id"] for row in result["references"]} == {
        asin: by_asin[asin]["source_evidence_id"] for asin in (ASINS[0], MORE_ASINS[0])
    }
    assert [row["reference_asins"] for row in result["research_results"] if row["operation"] == "pricing"] == [[ASINS[0]], [MORE_ASINS[0]]]
    assert read_pool("owner", root, queue=queue) == earlier
    third = await queue.run_one(queue.submit_discovery("owner", KEYWORD, [], "third", expand_from=next_id)["job_id"])
    third_view = read_pool("owner", third["job_id"], queue=queue)
    assert third_view["catalog_snapshot"]["pages"] == 3 and not third_view["catalog_snapshot"]["has_next_page"]
    with pytest.raises(ResearchJobError, match="POOL_NO_NEXT_PAGE"):
        queue.submit_discovery("owner", KEYWORD, [], "fourth", expand_from=third["job_id"])
    backup_module().inspect_database(store.db.path)


async def test_expansion_failure_leaves_first_page_available(pool):
    queue, _, _, _ = pool
    first = await run_lookup(queue, "expand denied")
    attempt = queue.submit_discovery("owner", "expand denied", [], "failed-page", expand_from=first["job_id"])
    stopped = await queue.run_one(attempt["job_id"])
    assert stopped["status"] == "failed" and stopped["error_code"] == "HTTP_403"
    assert read_pool("owner", first["job_id"], queue=queue)["catalog_snapshot"]["sample_count"] == 4


async def test_report_rows_require_explicit_asin_metric_and_keep_matching_series_local(pool, tmp_path):
    from app.services.market_import_service import MarketImportStore

    queue, store, _, _ = pool
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=1)
    period = cutoff.strftime("%Y-%m")
    prior_end = cutoff.replace(day=1) - timedelta(days=1)
    prior = prior_end.strftime("%Y-%m")
    earlier = prior_end.replace(day=1) - timedelta(days=1)
    data = (f"keyword,asin,search_volume,asin_units_sold,asin_conversion_rate,period,marketplace\n"
            f"{KEYWORD},{ASINS[0]},500,4,10%,{period},US\n"
            f"{KEYWORD},{ASINS[0]},420,5,15%,{prior},US\n"
            f"{KEYWORD},{ASINS[0]},310,3,12%,{earlier:%Y-%m},US\n"
            f"{KEYWORD},{ASINS[2]},500,8,20%,{period},US\n"
            f"{KEYWORD},B000000000,500,99999,98%,{period},US\n"
            f"{KEYWORD},{ASINS[3]},500,88888,90%,{period},CA\n")
    report = MarketImportStore(store.db.path, tmp_path / "pool-reports").commit(
        data.encode(), filename="scope.csv", import_type="traffic_keywords", keyword=KEYWORD,
        report_date=cutoff.isoformat(), data_mode="observed", source_reference="Fixture POE scope declaration",
    )["record"]
    assert all("asin" not in metric for metric in report["available_metrics"])
    assert all(not metric["is_scoring_eligible"] for metric in report["asin_metrics"])
    catalog = await run_lookup(queue)
    pool_result = read_pool("owner", catalog["job_id"], queue=queue, now=now)
    assert pool_result["demand"][0]["value"] == 500
    first = next(group for group in pool_result["groups"] if group["references"][0]["asin"] == ASINS[0])
    actual = {item["metric"]: item for item in first["demand"]}
    assert actual["UNITS_SOLD"]["value"] == 4 and actual["UNITS_SOLD"]["asin"] == ASINS[0]
    assert actual["UNITS_SOLD"]["consecutive_periods"] >= 2
    assert actual["CONVERSION_RATE"]["value"] == .1
    assert all(item["asin"] not in {"B000000000", ASINS[3]} for group in pool_result["groups"] for item in group["demand"])


async def test_shortlist_fees_and_restrictions_are_bounded_and_scoped(pool):
    queue, store, calls, _ = pool
    catalog = await run_lookup(queue)
    catalog_id = catalog["job_id"]
    with pytest.raises(ResearchJobError, match="SAMPLE_LIMIT"):
        queue.submit_pool_research("owner", catalog_id, "restrictions", list(ASINS), "too-many")
    with pytest.raises(ResearchJobError, match="ASIN_NOT_IN_RESEARCH"):
        queue.submit_pool_research("owner", catalog_id, "restrictions", ["B000000000"], "outside")
    case = {"selling_price": 25, "shipping_price": 2.5, "fulfillment": "FBM"}
    fees = await queue.run_one(queue.submit_pool_research(
        "owner", catalog_id, "fees", [ASINS[0]], "fees", fee_inputs=case,
    )["job_id"])
    restrict = await queue.run_one(queue.submit_pool_research(
        "owner", catalog_id, "restrictions", list(ASINS[:3]), "limit",
    )["job_id"])
    ids = {"fees": fees["job_id"], "restrictions": restrict["job_id"]}
    view = read_pool("owner", catalog_id, evidence_jobs=ids, queue=queue)
    items = {item["asin"]: item for group in view["groups"] for item in group["references"]}
    assert items[ASINS[0]]["fee"]["amount_usd"] == 6.5
    assert items[ASINS[0]]["fee"]["customer_shipping_usd"] == 2.5
    assert items[ASINS[0]]["restriction"]["state"] == "no_reported_restriction"
    assert items[ASINS[1]]["restriction"]["state"] == "restricted"
    assert items[ASINS[2]]["restriction"]["state"] == "unavailable"
    assert items[ASINS[3]]["restriction"]["state"] == "unqueried"
    assert view["research_status"]["restrictions"]["status"] == "partial"
    historical = read_pool("owner", catalog_id, evidence_jobs=ids, queue=queue, now=datetime.now(timezone.utc) + timedelta(days=2))
    assert historical["groups"][0]["references"][0]["fee"]["state"] == "historical"
    assert historical["groups"][0]["references"][0]["restriction"]["state"] == "historical"
    assert len(store.list_opportunities()) == 1 and len(calls) == 6


def test_feedback_repeats_count_confirmed_distinct_families_and_returns_stay_at_node():
    from app.services.opportunity_pool_evidence import _feedback_for_group

    now = datetime.now(timezone.utc)
    evidence = {"source_evidence_id": "review", "observed_at": (now - timedelta(days=1)).isoformat(),
                "expires_at": (now + timedelta(days=6)).isoformat()}
    available = {"status": "available", "last_success": evidence}
    scope = {"marketplace": "US", "keyword": KEYWORD}
    members = [{"asin": asin, "family_key": family} for asin, family in zip(ASINS, ("family:1", "family:1", "family:2", "asin:3"))]
    components = {}
    for asin in ASINS:
        bundle = {"asin": asin, "marketplace": "US", "browse_node_id": "42",
                  "components": {"item_review_topics": available, "browse_node_return_topics": available},
                  "review_topics": [{"topic": " Unstable ", "entity_type": "asin", "entity_id": asin,
                                    "marketplace": MARKET, "sentiment": "negative", "endpoint": "item_review_topics",
                                    "source_evidence_id": "review"}],
                  "return_topics": [{"topic": "Assembly", "entity_type": "browse_node", "entity_id": "42",
                                    "marketplace": MARKET, "endpoint": "browse_node_return_topics", "source_evidence_id": "review"}]}
        components["reference_" + asin] = {"last_success": {"payload": bundle}}
    records = [{"operation": "reference_enrichment", "scope": scope, "components": components}]
    measured = _feedback_for_group({"references": members}, records, scope, now)
    assert measured["review_topics"][0]["family_count"] == 2
    assert sum(item["confirmed_family"] for item in measured["review_topics"][0]["samples"]) == 2
    assert len(measured["review_topics"][0]["samples"]) == 3
    assert len(measured["return_topics"]) == 1 and measured["return_topics"][0]["browse_node_id"] == "42"
    expired = _feedback_for_group({"references": members}, records, scope, now + timedelta(days=8))
    assert len(expired["attempted_asins"]) == 4 and not expired["review_topics"] and not expired["return_topics"]


def test_unit_price_scope_uses_only_matching_confirmed_concept_references():
    from app.services.opportunity_pool_service import _confirmed_units

    query = {"marketplace": "US", "keyword": KEYWORD}
    scope = {**query, "scope_version": 1, "opportunity_id": "op"}
    def concept(identity, count, refs, research_scope=scope):
        return {"current_version_id": identity, "versions": [{"version_id": identity, "scope": research_scope,
            "sales_unit": {"units_per_sale": count}, "comparable_reference_ids": refs}]}
    current = {"research_scope": scope, "references": [
        {"asin": ASINS[0], "reference_id": "a", "scope": scope, "role": "direct"},
        {"asin": ASINS[1], "reference_id": "b", "scope": scope, "role": "direct"},
        {"asin": ASINS[2], "reference_id": "c", "scope": scope, "role": "benchmark"},
    ], "concepts": [concept("v1", 2, ["a", "b", "c"]), concept("v2", 3, ["b"]),
                   concept("old", 5, ["a"], {**scope, "scope_version": 0})]}
    assert _confirmed_units(current, query) == {ASINS[0]: {"count": 2, "concept_versions": ["v1"]}}
    assert not _confirmed_units(current, {**query, "keyword": "different"})
