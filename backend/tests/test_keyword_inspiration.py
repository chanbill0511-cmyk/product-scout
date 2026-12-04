import httpx
import pytest

from app.core.selection_db import SelectionDB
from app.services.keyword_inspiration import keyword_inspiration

NOW = "2026-12-04T13:00:00+00:00"


def ref(asin, brand, parent, *, source="OBSERVED", title="No-Drill Under Desk Cable Management Tray"):
    return dict(asin=asin, marketplace="US", brand=brand, title=title, source_type=source, parent_asins=[parent],
                browse_nodes=[dict(classifications=[dict(classificationId="6577543011")])])


def snapshot(db, id_, owner, products, *, keyword="under desk cable management tray", status="succeeded"):
    with db.write() as tx:
        tx.insert("opportunity_discovery_jobs", id_, dict(owner=owner, scope={"marketplace": "US"}, status=status,
                  operation="catalog_search", phase="finished", parameters={"keyword": keyword},
                  result=dict(observed_at=NOW, references=products)), created_at=NOW)


def test_catalog_suggestions_require_multiple_real_brand_families_and_use_scoped_topics(tmp_path):
    db = SelectionDB(tmp_path / "selection.sqlite3")
    snapshot(db, "mine", "owner", [ref("B000000001", "First", "B000000099"), ref("B000000002", "First", "B000000099"),
                                   ref("B000000003", "Faked", "B000000098", source="MOCK")])
    snapshot(db, "theirs", "other", [ref("B000000004", "Another", "B000000097")])
    snapshot(db, "failed", "owner", [ref("B000000005", "Another", "B000000097")], status="failed")
    initial = keyword_inspiration(db, "owner", "storage_organization")
    assert [term["kind"] for term in initial["groups"][0]["terms"]] == ["base"]
    assert initial["groups"][0]["terms"][0]["families"] == 1

    snapshot(db, "new", "owner", [ref("B000000006", "Third", "B000000096")])
    evidence = dict(topic="Assembly/Installation", kind="review", entity_id="B000000006",
                    source_evidence_id="topic-observation", report_period=[{"start_date": "2026-11-01", "end_date": "2026-11-27"}])
    keys = set()
    def feedback(scope):
        keys.update(scope)
        return {("item_review_topics", "B000000006"): [evidence]}

    [group] = keyword_inspiration(db, "owner", "storage_organization", "under desk cable management tray",
                                   feedback_loader=feedback)["groups"]
    base, feature = group["terms"]
    assert (base["kind"], base["families"]) == ("base", 2)
    assert feature["keyword"] == "no-drill under desk cable management tray"
    assert (feature["brands"], feature["families"]) == (2, 2)
    assert feature["feedback"] == evidence
    assert ("item_review_topics", "B000000003") not in keys
    assert ("item_review_topics", "B000000004") not in keys
    assert keyword_inspiration(db, "other", "storage_organization", "unrelated cup")["groups"] == []


@pytest.mark.owner_auth_boundary
async def test_inspiration_api_requires_the_owner(monkeypatch, tmp_path):
    from app.api.v1 import opportunities as route
    from app.main import app

    db = SelectionDB(tmp_path / "selection.sqlite3")
    monkeypatch.setattr(route.opportunity_discovery_jobs, "db", db)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/opportunities/discover/inspiration")
    assert response.status_code == 401


async def test_inspiration_api_reads_the_existing_catalog_without_dispatch(monkeypatch, tmp_path):
    from app.api.v1 import opportunities as route
    from app.main import app

    db = SelectionDB(tmp_path / "selection.sqlite3")
    snapshot(db, "mine", "isolated-functional-owner", [ref("B000000001", "First", "B000000099")])
    monkeypatch.setattr(route.opportunity_discovery_jobs, "db", db)

    def outside_call(*args, **kwargs):
        pytest.fail("Reading inspiration must not submit a catalog job")
    monkeypatch.setattr(route.opportunity_discovery_jobs, "submit_discovery", outside_call)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/opportunities/discover/inspiration")
    assert response.status_code == 200
    [group] = response.json()["data"]["groups"]
    assert group["terms"][0]["keyword"] == "under desk cable management tray"
