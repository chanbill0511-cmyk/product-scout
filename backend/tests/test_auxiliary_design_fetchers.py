"""Auxiliary design patent provider adapter tests."""
import pytest

from app.config import settings
from app.integrations.auxiliary_design_fetchers import (
    AuxiliaryDesignFetcher,
    EUIPODesignFetcher,
    GooglePatentsBigQueryFetcher,
    WIPOPatentscopeFetcher,
)


@pytest.mark.asyncio
async def test_google_bigquery_unconfigured_is_not_executed(monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_PATENTS_BIGQUERY_ENABLED", False)
    monkeypatch.setattr(settings, "GOOGLE_CLOUD_PROJECT", None)
    monkeypatch.setattr("app.integrations.auxiliary_design_fetchers._local_provider_key", lambda _provider: "")

    result = await GooglePatentsBigQueryFetcher().search(["wearable neck fan"])

    assert result["search_executed"] is False
    assert result["status"] == "not_configured"
    assert "GOOGLE_BIGQUERY_NOT_CONFIGURED" in result["errors"]


@pytest.mark.asyncio
async def test_google_bigquery_configured_without_dependency_is_explicit(monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_PATENTS_BIGQUERY_ENABLED", True)
    monkeypatch.setattr(settings, "GOOGLE_CLOUD_PROJECT", "project-id")
    monkeypatch.setattr("app.integrations.auxiliary_design_fetchers.google_patents_is_configured", lambda: True)
    monkeypatch.setattr("app.integrations.auxiliary_design_fetchers._optional_import", lambda _name: None)

    result = await GooglePatentsBigQueryFetcher().search(["wearable neck fan"])

    assert result["search_executed"] is False
    assert result["status"] == "not_executed"
    assert "GOOGLE_CLOUD_BIGQUERY_MISSING" in result["errors"]


@pytest.mark.asyncio
async def test_euipo_and_wipo_configured_return_pending_endpoint(monkeypatch):
    monkeypatch.setattr(settings, "EUIPO_API_KEY", "euipo-key")
    monkeypatch.setattr(settings, "WIPO_API_USERNAME", "user")
    monkeypatch.setattr(settings, "WIPO_API_PASSWORD", "pass")

    euipo = await EUIPODesignFetcher().search(["storage organizer"], target_market="EU")
    wipo = await WIPOPatentscopeFetcher().search(["storage organizer"], target_market="GLOBAL")

    assert euipo["search_executed"] is False
    assert euipo["status"] == "not_executed"
    assert "EUIPO_DESIGN_ENDPOINT_NOT_ENABLED" in euipo["errors"]
    assert wipo["search_executed"] is False
    assert "WIPO_PATENTSCOPE_SOAP_NOT_ENABLED" in wipo["errors"]


@pytest.mark.asyncio
async def test_auxiliary_fetcher_aggregates_provider_status(monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_PATENTS_BIGQUERY_ENABLED", False)
    monkeypatch.setattr(settings, "GOOGLE_CLOUD_PROJECT", None)
    monkeypatch.setattr(settings, "EUIPO_API_KEY", None)
    monkeypatch.setattr(settings, "WIPO_API_USERNAME", None)
    monkeypatch.setattr(settings, "WIPO_API_PASSWORD", None)
    monkeypatch.setattr("app.integrations.auxiliary_design_fetchers._local_provider_key", lambda _provider: "")

    result = await AuxiliaryDesignFetcher().search_all(["wearable neck fan"], target_market="US")

    assert result["search_executed"] is False
    assert set(result["providers"]) == {"google_patents", "euipo", "wipo"}
    assert result["providers"]["google_patents"]["status"] == "not_configured"
