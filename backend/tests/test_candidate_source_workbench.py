from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Barrier

import httpx
import pytest

from app.api.v1 import candidates
from app.core.selection_db import DocumentTransaction
from app.integrations import scraper_1688_client
from app.main import app
from app.services.candidate_project_service import CANDIDATE_NAMESPACE, CandidateProjectStore


def source_payload(offer_id="123456", units=2, *, name="First candidate"):
    return {
        "marketplace": "US", "keyword": "glass bottles", "name": name, "category": "general",
        "source": {"kind": "OFFER_URL", "url": f"https://detail.1688.com/offer/{offer_id}.html"},
        "variant": {"name": "Clear glass", "attributes": {"size": "500mL"}},
        "sales_unit": {"label": "retail pack", "units_per_sale": units},
    }


def source_edit(payload):
    return {key: payload[key] for key in ("source", "variant", "sales_unit")}


def quotation(*, units=2, variant="Clear glass"):
    return {
        "supplier_name": "Verified supplier", "role": "PRIMARY", "match_confirmed": True,
        "sku_id": "fixture-SKU", "quantity_min": 10, "freight_terms": "excluded", "quote_source": "supplier_written",
        "quoted_price": 18, "quote_currency": "CNY", "quote_reference": "Written quote fixture 1",
        "quoted_at": datetime.now(timezone.utc).isoformat(), "variant": variant,
        "quote_sales_unit": {"label": "retail pack", "units_per_sale": units},
        "moq": 10, "reason": "Supplier confirmed this exact packaging and variant.",
    }


@pytest.fixture
async def workbench(tmp_path, monkeypatch):
    store = CandidateProjectStore(tmp_path / "selection.sqlite3")
    monkeypatch.setattr(candidates, "candidate_project_store", store)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client, store


async def create(client, payload):
    response = await client.post("/api/v1/candidates/from-1688", json=payload)
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def test_candidate_source_reuse_rekey_conflict_and_unit_gate(workbench):
    client, store = workbench
    first = (await create(client, source_payload()))["project"]
    duplicate = source_payload(name="Ignored name")
    duplicate["source"]["url"] += "?spm=tracking"
    duplicate["variant"] = {"name": "  CLEAR glass  ", "attributes": {"SIZE": "500ml"}}
    reused = await create(client, duplicate)
    assert reused["reused"]
    assert reused["project"]["project_id"] == first["project_id"]
    assert reused["project"]["revision"] == 1
    assert reused["project"]["name"] == "First candidate"
    path = f"/api/v1/candidates/{first['project_id']}"

    other = (await create(client, source_payload(units=4)))["project"]
    collision = await client.patch(path + "/source", headers={"If-Match": "1"}, json=source_edit(source_payload(units=4)))
    assert collision.status_code == 409
    assert collision.json()["detail"] == {"code": "CANDIDATE_SOURCE_CONFLICT", "project_id": other["project_id"]}
    assert store.get(first["project_id"])["revision"] == 1

    direct_patch = await client.patch(path, headers={"If-Match": "1"}, json={"source_1688_url": other["source_1688_url"] + "?new"})
    assert direct_patch.status_code == 422
    mismatch = await client.post(path + "/supplier-confirmations", headers={"If-Match": "1"}, json=quotation(units=1))
    mismatch_project = mismatch.json()["data"]
    assert mismatch_project["sections"]["supply_chain"]["supplier_confirmations"][-1]["quote_id"] is None
    assert mismatch_project["reference_options"]["quote_ids"] == []

    exact = await client.post(path + "/supplier-confirmations", headers={"If-Match": "2"}, json=quotation())
    scoped = exact.json()["data"]
    quote = scoped["sections"]["supply_chain"]["supplier_confirmations"][-1]
    assert scoped["reference_options"]["quote_ids"] == [quote["quote_id"]]
    assert quote["candidate_sales_unit"] == first["sales_unit"]
    assert quote["candidate_variant"] == first["variant"]
    assert quote["offer_id"] == first["source"]["offer_id"]

    replacement = await client.patch(path + "/source", headers={"If-Match": "3"}, json=source_edit(source_payload(units=3)))
    changed = replacement.json()["data"]
    assert changed["reference_options"]["quote_ids"] == []
    assert changed["sections"]["supply_chain"]["supplier_confirmations"][-1]["quote_id"] == quote["quote_id"]
    assert changed["system_assessment"]["evidence_gate"]["checks"]["supplier_match"]["status"] == "missing"
    assert changed["source_history"][0]["sales_unit"]["units_per_sale"] == 2

    restored_identity = await client.patch(path + "/source", headers={"If-Match": "4"}, json=source_edit(source_payload()))
    same_identity_new_generation = restored_identity.json()["data"]
    assert same_identity_new_generation["source_generation"] == 3
    assert same_identity_new_generation["reference_options"]["quote_ids"] == []
    released = await create(client, source_payload(units=3))
    assert not released["reused"]
    assert released["project"]["project_id"] != first["project_id"]


async def test_candidate_capture_only_accepts_persisted_offer_without_listing_price(workbench, monkeypatch):
    client, _ = workbench
    requested = []

    class FakeScraper:
        async def get_crawl_run(self, task_id):
            requested.append(task_id)
            return {
                "run": {"task_id": task_id, "status": "succeeded"},
                "result": {
                    "source": "mock" if task_id == "demo" else "1688",
                    "products": [{"offer_id": "123456", "title": "Captured listing", "price_range": {"min": 2}}],
                },
            }

    monkeypatch.setattr(scraper_1688_client, "scraper_1688", FakeScraper())
    payload = source_payload()
    payload["source"] = {"kind": "CAPTURE", "capture_task_id": "capture-run", "offer_id": "123456"}
    saved = (await create(client, payload))["project"]
    assert requested == ["capture-run"]
    assert saved["source"]["title"] == "Captured listing"
    assert "price_range" not in saved["source"]
    assert saved["sections"]["supply_chain"] == {}
    assert saved["sections"]["cost"] == {}
    assert saved["system_assessment"]["evidence_gate"]["checks"]["supplier_match"]["status"] == "missing"

    for source in (
        {"kind": "CAPTURE", "capture_task_id": "capture-run", "offer_id": "7654321"},
        {"kind": "CAPTURE", "capture_task_id": "demo", "offer_id": "123456"},
        {"kind": "OFFER_URL", "url": "https://detail.1688.com.evil.invalid/offer/123456.html"},
    ):
        response = await client.post("/api/v1/candidates/from-1688", json={**payload, "source": source})
        assert response.status_code == 422


async def test_manual_draft_without_a_sales_unit_cannot_qualify_a_quote(workbench):
    client, _ = workbench
    created = await client.post("/api/v1/candidates", json={"keyword": "manual research"})
    project = created.json()["data"]
    path = f"/api/v1/candidates/{project['project_id']}"
    result = await client.post(path + "/supplier-confirmations", headers={"If-Match": "1"}, json=quotation())
    quote = result.json()["data"]["sections"]["supply_chain"]["supplier_confirmations"][-1]
    assert quote["quote_id"] is None


def test_candidate_source_index_race_and_rekey_rollback(tmp_path, monkeypatch):
    left = CandidateProjectStore(tmp_path / "selection.sqlite3")
    right = CandidateProjectStore(left.path)
    first = source_payload()
    source = {"kind": "OFFER_URL", "offer_id": "123456", "offer_url": first["source"]["url"]}
    barrier = Barrier(2)

    def create_concurrently(store):
        barrier.wait(timeout=5)
        return store.create_from_source(first, source, first["variant"], first["sales_unit"])

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(create_concurrently, (left, right)))
    assert sorted(reused for _, reused in results) == [False, True]
    assert len({project["project_id"] for project, _ in results}) == 1
    project = results[0][0]
    replace = DocumentTransaction.replace

    def fail_after_candidate_write(self, namespace, *args, **kwargs):
        updated = replace(self, namespace, *args, **kwargs)
        if namespace == CANDIDATE_NAMESPACE:
            raise RuntimeError("rekey failed")
        return updated

    other_unit = {"label": "retail pack", "units_per_sale": 5}
    with monkeypatch.context() as patch:
        patch.setattr(DocumentTransaction, "replace", fail_after_candidate_write)
        with pytest.raises(RuntimeError, match="rekey failed"):
            left.replace_source(project["project_id"], source, first["variant"], other_unit, expected_revision=1)
    old, reused = right.create_from_source(first, source, first["variant"], first["sales_unit"])
    assert reused and old["project_id"] == project["project_id"] and old["revision"] == 1
    new, reused = right.create_from_source(first, source, first["variant"], other_unit)
    assert not reused and new["project_id"] != project["project_id"]


@pytest.mark.parametrize("change", [
    {"quote_reference": "供应商 R$ 13.50"}, {"quote_reference": "报价币种不明"}, {"quote_source": None}, {"quote_source": "listing"}, {"quote_currency": None}, {"sku_id": ""},
    {"freight_terms": None}, {"quantity_min": None}, {"quantity_min": 9}, {"quantity_max": 9},
    {"quote_reference": "1688 商品详情 页面记录"}, {"quote_reference": "1688 列表价 18元"},
    {"quote_reference": "https://detail.1688.com/offer/123456.html"},
])
def test_incomplete_or_display_price_is_not_a_supplier_quote(change):
    from app.services.supplier_quote import quote_admission_issues
    assert not quote_admission_issues(quotation())
    assert quote_admission_issues({**quotation(), **change})
