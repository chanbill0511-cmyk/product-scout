"""Settings API patent source status tests."""
import pytest

from app.api.v1 import settings as settings_api
from app.config import settings


@pytest.mark.asyncio
async def test_patent_sources_report_unconfigured_sources(monkeypatch):
    monkeypatch.setattr(settings, "PATENTSVIEW_API_KEY", None)
    monkeypatch.setattr(settings, "EUIPO_API_KEY", None)
    monkeypatch.setattr(settings, "WIPO_API_USERNAME", None)
    monkeypatch.setattr(settings, "WIPO_API_PASSWORD", None)
    monkeypatch.setattr(settings, "GOOGLE_PATENTS_BIGQUERY_ENABLED", False)
    monkeypatch.setattr(settings, "GOOGLE_CLOUD_PROJECT", None)

    response = await settings_api.get_patent_source_settings()

    assert response.success is True
    assert response.data["configured_count"] == 0
    assert response.data["sources"]["uspto"]["status"] == "needs_key"
    assert response.data["sources"]["google_patents"]["status"] == "manual_link_only"
    assert response.data["sources"]["euipo"]["mode"] == "manual_review_link"
    assert response.data["sources"]["wipo"]["mode"] == "manual_review_link"


@pytest.mark.asyncio
async def test_patent_sources_report_configured_uspto_and_google(monkeypatch):
    monkeypatch.setattr(settings, "PATENTSVIEW_API_KEY", "test-key")
    monkeypatch.setattr(settings, "GOOGLE_PATENTS_BIGQUERY_ENABLED", True)
    monkeypatch.setattr(settings, "GOOGLE_CLOUD_PROJECT", "project-id")
    monkeypatch.setattr(settings_api, "google_patents_is_configured", lambda: True)
    monkeypatch.setattr(settings, "EUIPO_API_KEY", None)
    monkeypatch.setattr(settings, "WIPO_API_USERNAME", None)
    monkeypatch.setattr(settings, "WIPO_API_PASSWORD", None)

    response = await settings_api.get_patent_source_settings()

    assert response.success is True
    assert response.data["configured_count"] == 2
    assert response.data["sources"]["uspto"]["status"] == "ready"
    assert response.data["sources"]["google_patents"]["status"] == "bigquery_ready"
    assert response.data["sources"]["uspto"]["configured"] is True


@pytest.mark.asyncio
async def test_patent_sources_reads_local_patentsview_key(monkeypatch, tmp_path):
    local_file = tmp_path / "api_keys.json"
    local_file.write_text('{"patentsview": {"key": "local-key", "label": "USPTO PatentsView"}}')

    monkeypatch.setattr(settings, "PATENTSVIEW_API_KEY", None)
    monkeypatch.setattr(settings_api, "SETTINGS_FILE", local_file)
    monkeypatch.setattr(settings_api, "_load_keys", lambda: {
        "patentsview": {"key": "local-key", "label": "USPTO PatentsView", "models": []}
    })

    response = await settings_api.get_patent_source_settings()

    assert response.success is True
    assert response.data["sources"]["uspto"]["configured"] is True
    assert response.data["sources"]["uspto"]["status"] == "ready"


@pytest.mark.asyncio
async def test_patent_sources_read_local_google_euipo_wipo_keys(monkeypatch):
    monkeypatch.setattr(settings, "PATENTSVIEW_API_KEY", None)
    monkeypatch.setattr(settings, "GOOGLE_PATENTS_BIGQUERY_ENABLED", False)
    monkeypatch.setattr(settings, "GOOGLE_CLOUD_PROJECT", None)
    monkeypatch.setattr(settings, "EUIPO_API_KEY", None)
    monkeypatch.setattr(settings, "WIPO_API_USERNAME", None)
    monkeypatch.setattr(settings, "WIPO_API_PASSWORD", None)
    monkeypatch.setattr(settings_api, "_load_keys", lambda: {
        "patentsview": {"key": ""},
        "google_patents": {"key": "google-project-id"},
        "euipo": {"key": "euipo-key"},
        "wipo": {"key": "wipo-user:wipo-password"},
    })
    monkeypatch.setattr(settings_api, "google_patents_is_configured", lambda: False)

    response = await settings_api.get_patent_source_settings()

    assert response.success is True
    assert response.data["configured_count"] == 2
    assert response.data["sources"]["google_patents"]["status"] == "manual_link_only"
    assert response.data["sources"]["euipo"]["status"] == "api_key_configured"
    assert response.data["sources"]["wipo"]["status"] == "credentials_configured"
