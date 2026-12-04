"""USPTO design fetcher behavior tests."""
import pytest

from app.config import settings
from app.integrations.uspto_design_fetcher import USPTODesignFetcher


class FakeResponse:
    def __init__(self, status_code=200, payload=None, headers=None, text=""):
        self.status_code = status_code
        self._payload = payload or {}
        self.headers = headers or {"content-type": "application/json"}
        self.text = text

    def json(self):
        return self._payload


@pytest.mark.asyncio
async def test_legacy_probe_rejects_html_response(monkeypatch):
    class FakeClient:
        async def get(self, *_args, **_kwargs):
            return FakeResponse(headers={"content-type": "text/html"}, text="<html>ODP</html>")

    fetcher = USPTODesignFetcher()

    async def fake_client():
        return FakeClient()

    monkeypatch.setattr(settings, "PATENTSVIEW_API_KEY", None)
    monkeypatch.setattr(fetcher, "_get_client", fake_client)

    result = await fetcher.search_design_patents(["wearable neck fan"], max_results=3)

    assert result["search_executed"] is False
    assert "PATENTSVIEW_API_KEY_REQUIRED" in result["errors"]
    assert "PATENTSVIEW_RETURNED_NON_JSON" in result["errors"]
    assert result["candidates"] == []


@pytest.mark.asyncio
async def test_search_api_normalizes_design_patents_with_api_key(monkeypatch):
    class FakeClient:
        async def post(self, *_args, **_kwargs):
            return FakeResponse(payload={
                "patents": [
                    {
                        "patent_number": "D123456",
                        "patent_title": "Ornamental design for a wearable neck fan",
                        "patent_date": "2024-01-02",
                        "patent_type": "design",
                        "assignees": [{"assignee_organization": "Example Brand"}],
                    }
                ]
            })

    fetcher = USPTODesignFetcher()

    async def fake_client():
        return FakeClient()

    monkeypatch.setattr(settings, "PATENTSVIEW_API_KEY", "test-key")
    monkeypatch.setattr(fetcher, "_get_client", fake_client)

    result = await fetcher.search_design_patents(["wearable neck fan"], max_results=3)

    assert result["search_executed"] is True
    assert result["api_mode"] == "search_api"
    assert result["candidates"][0]["patent_number"] == "D123456"
    assert result["candidates"][0]["source"] == "uspto_patentsview"
    assert result["candidates"][0]["source_url"].endswith("/USD123456S/en")
