"""USPTO design patent fetcher.

Uses the free PatentsView API as the first official US data source for early
design patent screening. It never returns mock candidates: when the API is not
reachable, callers must keep the result as pending review.
"""
import json
import logging
import re
from pathlib import Path
from typing import Any, Optional

import httpx

from app.config import settings


logger = logging.getLogger(__name__)

PATENTSVIEW_LEGACY_URL = "https://api.patentsview.org/patents/query"
PATENTSVIEW_SEARCH_URL = "https://search.patentsview.org/api/v1/patent/"
USPTO_PATENT_CENTER_URL = "https://patentcenter.uspto.gov/"


class USPTODesignFetcher:
    def __init__(self):
        self._client: Optional[httpx.AsyncClient] = None
        self._cache: dict[str, dict] = {}

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=12.0, follow_redirects=True)
        return self._client

    async def search_design_patents(
        self,
        queries: list[str],
        locarno_candidates: Optional[list[dict]] = None,
        max_results: int = 12,
    ) -> dict:
        """Search USPTO/PatentsView for design patent candidates.

        search_executed means at least one official API request completed
        successfully, even if the candidate list is empty.
        """
        cleaned_queries = _dedupe([q.strip() for q in queries if str(q).strip()])[:5]
        loc_queries = _locarno_queries(locarno_candidates or [])
        cleaned_queries = _dedupe(cleaned_queries + loc_queries)[:7]
        cache_key = "|".join(cleaned_queries).lower() + f":{max_results}"
        if cache_key in self._cache:
            return self._cache[cache_key]
        result = {
            "search_executed": False,
            "source": "uspto_patentsview",
            "sources_checked": ["USPTO PatentsView"],
            "candidates": [],
            "errors": [],
            "api_mode": "search_api" if _patentsview_api_key() else "legacy_probe",
        }
        if not cleaned_queries:
            result["errors"].append("NO_QUERY_TERMS")
            return result
        if not _patentsview_api_key():
            result["errors"].append("PATENTSVIEW_API_KEY_REQUIRED")

        candidates = []
        query_batch = cleaned_queries if _patentsview_api_key() else cleaned_queries[:1]
        for query in query_batch:
            response = await self._search_one(query, max_results=max(3, max_results // 2))
            if response["executed"]:
                result["search_executed"] = True
            if response["error"]:
                result["errors"].append(response["error"])
            for candidate in response["candidates"]:
                candidate["matched_query"] = query
                candidates.append(candidate)

        result["candidates"] = _dedupe_candidates(candidates)[:max_results]
        self._cache[cache_key] = result
        return result

    async def _search_one(self, query: str, max_results: int = 8) -> dict:
        if _patentsview_api_key():
            return await self._search_search_api(query, max_results=max_results)
        return await self._search_legacy_probe(query, max_results=max_results)

    async def _search_search_api(self, query: str, max_results: int = 8) -> dict:
        client = await self._get_client()
        payloads = [
            _search_api_payload(query, max_results, mode="phrase"),
            _search_api_payload(query, max_results, mode="all"),
            _search_api_payload(_simplify_query(query), max_results, mode="all"),
        ]
        errors = []
        for payload in payloads:
            try:
                resp = await client.post(
                    PATENTSVIEW_SEARCH_URL,
                    json=payload,
                    headers={"X-Api-Key": _patentsview_api_key()},
                )
                if resp.status_code != 200:
                    errors.append(f"PATENTSVIEW_HTTP_{resp.status_code}")
                    continue
                data = resp.json() or {}
                patents = data.get("patents") or data.get("data", {}).get("patents") or []
                return {"executed": True, "candidates": [_normalize_patent(p) for p in patents], "error": ""}
            except Exception as exc:
                logger.warning("USPTO Search API failed for query=%s: %s", query, exc)
                errors.append("PATENTSVIEW_SEARCH_API_UNAVAILABLE")
        return {"executed": False, "candidates": [], "error": errors[-1] if errors else "PATENTSVIEW_SEARCH_API_FAILED"}

    async def _search_legacy_probe(self, query: str, max_results: int = 8) -> dict:
        client = await self._get_client()
        q = {
            "_and": [
                {"_eq": {"patent_type": "design"}},
                {
                    "_or": [
                        {"_text_phrase": {"patent_title": query}},
                        {"_text_phrase": {"patent_abstract": query}},
                    ]
                },
            ]
        }
        params = {
            "q": json.dumps(q),
            "f": json.dumps([
                "patent_number",
                "patent_title",
                "patent_date",
                "patent_abstract",
                "patent_type",
                "assignee_organization",
                "inventor_first_name",
                "inventor_last_name",
            ]),
            "o": json.dumps({"page": 1, "per_page": max_results}),
        }
        try:
            resp = await client.get(PATENTSVIEW_LEGACY_URL, params=params)
            if resp.status_code != 200:
                return {"executed": False, "candidates": [], "error": f"PATENTSVIEW_HTTP_{resp.status_code}"}
            content_type = resp.headers.get("content-type", "")
            if "json" not in content_type.lower():
                return {"executed": False, "candidates": [], "error": "PATENTSVIEW_RETURNED_NON_JSON"}
            patents = (resp.json() or {}).get("patents", [])
            return {"executed": True, "candidates": [_normalize_patent(p) for p in patents], "error": ""}
        except Exception as exc:
            logger.warning("USPTO design patent search failed for query=%s: %s", query, exc)
            return {"executed": False, "candidates": [], "error": "PATENTSVIEW_UNAVAILABLE"}


def _normalize_patent(patent: dict[str, Any]) -> dict:
    patent_number = str(patent.get("patent_number") or patent.get("patent_id") or "")
    return {
        "patent_number": patent_number,
        "title": patent.get("patent_title") or patent.get("title") or "",
        "date": patent.get("patent_date") or patent.get("date") or patent.get("patent_year") or "",
        "abstract": patent.get("patent_abstract") or patent.get("abstract") or "",
        "type": patent.get("patent_type") or patent.get("type") or "design",
        "assignee": _first_assignee(patent),
        "inventor": _first_inventor(patent),
        "source": "uspto_patentsview",
        "source_url": _patent_url(patent_number),
    }


def _patentsview_api_key() -> str:
    if settings.PATENTSVIEW_API_KEY:
        return settings.PATENTSVIEW_API_KEY
    from app.services.credential_store import read_credentials
    return read_credentials().get('patentsview', {}).get("key", "") or ""


def _first_assignee(patent: dict) -> str:
    assignees = patent.get("assignees") or []
    if assignees:
        return assignees[0].get("assignee_organization") or ""
    return patent.get("assignee_organization") or ""


def _first_inventor(patent: dict) -> str:
    inventors = patent.get("inventors") or []
    if inventors:
        first = inventors[0].get("inventor_first_name") or ""
        last = inventors[0].get("inventor_last_name") or ""
        return f"{first} {last}".strip()
    first = patent.get("inventor_first_name") or ""
    last = patent.get("inventor_last_name") or ""
    return f"{first} {last}".strip()


def _patent_url(patent_number: str) -> str:
    if not patent_number:
        return USPTO_PATENT_CENTER_URL
    normalized = patent_number.upper()
    if re.fullmatch(r"D\d+", normalized):
        google_number = f"USD{normalized[1:]}S"
    elif normalized.isdigit():
        google_number = f"US{normalized}"
    else:
        google_number = normalized if normalized.startswith("US") else f"US{normalized}"
    return f"https://patents.google.com/patent/{google_number}/en"


def _dedupe(items: list[str]) -> list[str]:
    seen = set()
    out = []
    for item in items:
        key = item.lower()
        if key and key not in seen:
            seen.add(key)
            out.append(item)
    return out


def _search_api_payload(query: str, max_results: int, mode: str) -> dict:
    text_op = "_text_phrase" if mode == "phrase" else "_text_all"
    return {
        "q": {
            "_and": [
                {"patent_type": "design"},
                {
                    "_or": [
                        {"patent_title": {text_op: query}},
                        {"patent_abstract": {text_op: query}},
                    ]
                },
            ]
        },
        "f": [
            "patent_number",
            "patent_title",
            "patent_date",
            "patent_abstract",
            "patent_type",
            "assignees.assignee_organization",
            "inventors.inventor_first_name",
            "inventors.inventor_last_name",
        ],
        "o": {"size": max_results},
    }


def _simplify_query(query: str) -> str:
    words = [w for w in re.split(r"[^a-zA-Z0-9]+", query.lower()) if len(w) >= 4]
    drop = {"design", "patent", "ornamental", "product", "appearance"}
    return " ".join([w for w in words if w not in drop][:5]) or query


def _locarno_queries(candidates: list[dict]) -> list[str]:
    queries = []
    for item in candidates[:3]:
        class_no = str(item.get("class_no") or "").strip()
        label = str(item.get("label") or "").strip()
        if label:
            queries.append(f"{label} design")
        if class_no:
            queries.append(f"Locarno {class_no} design")
    return queries


def _dedupe_candidates(candidates: list[dict]) -> list[dict]:
    seen = set()
    out = []
    for candidate in candidates:
        key = candidate.get("patent_number") or f"{candidate.get('title')}:{candidate.get('date')}"
        if key and key not in seen:
            seen.add(key)
            out.append(candidate)
    return out


uspto_design_fetcher = USPTODesignFetcher()
