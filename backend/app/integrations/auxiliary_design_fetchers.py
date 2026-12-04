"""Auxiliary design patent data source adapters.

These adapters make the non-USPTO sources explicit and auditable. They do not
pretend that a manual review link is an API result. A source only reports
``search_executed=True`` when a machine query actually runs.
"""
import importlib
import json
import logging
from pathlib import Path

from app.config import settings
from app.integrations.google_patents_fetcher import GooglePatentsFetcher, google_patents_is_configured


logger = logging.getLogger(__name__)


class AuxiliaryDesignFetcher:
    async def search_all(self, queries: list[str], target_market: str = "US", max_results: int = 10) -> dict:
        google = await GooglePatentsBigQueryFetcher().search(queries, max_results=max_results)
        euipo = await EUIPODesignFetcher().search(queries, target_market=target_market, max_results=max_results)
        wipo = await WIPOPatentscopeFetcher().search(queries, target_market=target_market, max_results=max_results)
        providers = {
            "google_patents": google,
            "euipo": euipo,
            "wipo": wipo,
        }
        candidates = []
        for provider_result in providers.values():
            candidates.extend(provider_result.get("candidates", []))
        return {
            "search_executed": any(item.get("search_executed") for item in providers.values()),
            "providers": providers,
            "candidates": candidates[:max_results],
        }


class GooglePatentsBigQueryFetcher:
    def __init__(self):
        self.project_id = settings.GOOGLE_CLOUD_PROJECT or _local_provider_key("google_patents")
        self.enabled = bool(settings.GOOGLE_PATENTS_BIGQUERY_ENABLED and self.project_id)

    async def search(self, queries: list[str], max_results: int = 10) -> dict:
        if not self.enabled or not self.project_id or not google_patents_is_configured():
            return _not_configured("google_patents", "GOOGLE_BIGQUERY_NOT_CONFIGURED")
        bigquery = _optional_import("google.cloud.bigquery")
        if bigquery is None:
            return _not_executed("google_patents", "GOOGLE_CLOUD_BIGQUERY_MISSING")

        query_text = _clean_query(queries)
        if not query_text:
            return _not_executed("google_patents", "NO_QUERY_TERMS")

        try:
            rows = await GooglePatentsFetcher(project_id=self.project_id).search(
                query_text,
                max_results=max_results,
            )
            return {
                "source": "google_patents_bigquery",
                "search_executed": True,
                "status": "executed",
                "errors": [],
                "candidates": [_normalize_google_patent(row) for row in rows],
            }
        except Exception as exc:
            logger.warning("Google Patents BigQuery search failed: %s", exc)
            return _not_executed("google_patents", "GOOGLE_BIGQUERY_QUERY_FAILED")


class EUIPODesignFetcher:
    def __init__(self):
        self.api_key = settings.EUIPO_API_KEY or _local_provider_key("euipo")

    async def search(self, queries: list[str], target_market: str = "US", max_results: int = 10) -> dict:
        if not self.api_key:
            return _not_configured("euipo", "EUIPO_API_KEY_NOT_CONFIGURED")
        return _not_executed("euipo", "EUIPO_DESIGN_ENDPOINT_NOT_ENABLED")


class WIPOPatentscopeFetcher:
    def __init__(self):
        self.credentials = (
            "configured"
            if settings.WIPO_API_USERNAME and settings.WIPO_API_PASSWORD
            else _local_provider_key("wipo")
        )

    async def search(self, queries: list[str], target_market: str = "US", max_results: int = 10) -> dict:
        if not self.credentials:
            return _not_configured("wipo", "WIPO_CREDENTIALS_NOT_CONFIGURED")
        return _not_executed("wipo", "WIPO_PATENTSCOPE_SOAP_NOT_ENABLED")


def _not_configured(source: str, code: str) -> dict:
    return {
        "source": source,
        "search_executed": False,
        "status": "not_configured",
        "errors": [code],
        "candidates": [],
    }


def _not_executed(source: str, code: str) -> dict:
    return {
        "source": source,
        "search_executed": False,
        "status": "not_executed",
        "errors": [code],
        "candidates": [],
    }


def _optional_import(module_name: str):
    try:
        return importlib.import_module(module_name)
    except Exception:
        return None


def _local_provider_key(provider: str) -> str:
    from app.services.credential_store import read_credentials
    return read_credentials().get(provider, {}).get("key", "") or ""


def _clean_query(queries: list[str]) -> str:
    for query in queries:
        text = " ".join(str(query or "").strip().split())
        if text:
            return text[:120].replace("'", "\\'")
    return ""


def _normalize_google_patent(patent: dict) -> dict:
    publication_number = str(patent.get("patent_number", "") or "")
    return {
        "patent_number": publication_number,
        "title": str(patent.get("title", "") or ""),
        "abstract": str(patent.get("abstract", "") or ""),
        "date": str(patent.get("date", "") or ""),
        "type": patent.get("type", "unknown"),
        "assignee": patent.get("assignee", ""),
        "source": "google_patents_bigquery",
        "source_url": patent.get("url") or (
            f"https://patents.google.com/patent/{publication_number}/en"
            if publication_number
            else "https://patents.google.com/"
        ),
    }


auxiliary_design_fetcher = AuxiliaryDesignFetcher()
