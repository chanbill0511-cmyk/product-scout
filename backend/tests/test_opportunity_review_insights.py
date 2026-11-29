from datetime import datetime, timedelta, timezone
import uuid

import pytest

from app.services import opportunity_review_insights as service

ASIN = "B012345678"


def project(*, expired=False):
    now = datetime.now(timezone.utc)
    observed = (now - timedelta(days=10 if expired else 1)).isoformat()
    expires = (now + timedelta(days=-1 if expired else 6)).isoformat()

    def topic(collection, entity_type, entity):
        endpoint = service.ENDPOINTS[collection][0]
        evidence_id = "amazon_" + endpoint
        return (
            {"topic": "Unstable" if entity_type == "asin" else "Assembly", "entity_type": entity_type,
             "entity_id": entity, "sentiment": "negative" if entity_type == "asin" else "return",
             "marketplace": "ATVPDKIKX0DER", "endpoint": endpoint, "source_evidence_id": evidence_id},
            {"status": "available", "last_success": {"observed_at": observed, "expires_at": expires,
                                                    "source_evidence_id": evidence_id}},
        )

    review, reviews = topic("review_topics", "asin", ASIN)
    returns, return_component = topic("return_topics", "browse_node", "123")
    payload = {"asin": ASIN, "marketplace": "US", "browse_node_id": "123",
               "review_topics": [review, {**review, "entity_id": "B012345679"}],
               "return_topics": [returns], "components": {"item_review_topics": reviews,
                                                          "browse_node_return_topics": return_component}}
    record = {"snapshot_id": str(uuid.uuid4()), "operation": "reference_enrichment",
              "components": {"reference_" + ASIN: {"status": "partial", "last_success": {"payload": payload}}}}
    return service._project(record, ASIN, now, archived=True)


def test_feedback_project_keeps_exact_product_and_node_and_marks_historical():
    review = project()
    assert review["archived"] and review["partial"]
    assert [topic["entity_id"] for topic in review["topics"]] == [ASIN, "123"]
    assert all(not topic["historical"] for topic in review["topics"])
    history = project(expired=True)
    assert all(topic["historical"] for topic in history["topics"])


@pytest.mark.asyncio
async def test_local_summary_ignores_bad_evidence_indices_and_never_sends_node_topics(monkeypatch):
    calls = []
    monkeypatch.setattr(service, "external_calls_disabled", lambda: False)

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": '{"suggestions":[{"index":7,"note":"fake"},{"index":0,"note":"验证稳定性"}]}'}}

    class LocalClient:
        def __init__(self, **kwargs):
            assert kwargs["trust_env"] is False and kwargs["follow_redirects"] is False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def post(self, url, *, json):
            calls.append(url)
            assert "Unstable" in json["messages"][1]["content"] and "Assembly" not in json["messages"][1]["content"]
            return Response()

    monkeypatch.setattr(service.httpx, "AsyncClient", LocalClient)
    result = await service.summarize_feedback(project())
    assert calls == ["http://127.0.0.1:11434/api/chat"]
    assert result["suggestions"] == [{"topic": "Unstable", "evidence_id": "amazon_item_review_topics", "note": "验证稳定性"}]
    assert (await service.summarize_feedback(project(expired=True)))["status"] == "no_observations"
