"""Google Patents Public Datasets via BigQuery.

Queries the `patents-public-data.patents.publications` table for utility/design
patent records matching a product title/keywords. Results are normalised to the
same schema used by PatentFetcher so downstream code can consume them uniformly.
"""

import logging
import re
from pathlib import Path
from typing import Optional

from app.config import settings

logger = logging.getLogger(__name__)


def resolve_google_credentials_path() -> Optional[Path]:
    """Resolve GOOGLE_APPLICATION_CREDENTIALS from cwd or backend root."""
    creds_path = getattr(settings, "GOOGLE_APPLICATION_CREDENTIALS", None)
    if not creds_path:
        return None

    path = Path(creds_path)
    if path.is_absolute():
        return path

    backend_root = Path(__file__).resolve().parents[2]
    for base in (Path.cwd(), backend_root):
        candidate = base / path
        if candidate.exists():
            return candidate
    return backend_root / path


def google_patents_is_configured() -> bool:
    return bool(
        settings.GOOGLE_PATENTS_BIGQUERY_ENABLED
        and settings.GOOGLE_CLOUD_PROJECT
        and resolve_google_credentials_path()
        and resolve_google_credentials_path().exists()
    )


def build_google_bigquery_client(project_id: Optional[str] = None):
    from google.cloud import bigquery
    from google.oauth2 import service_account

    credentials = None
    resolved_creds = resolve_google_credentials_path()
    if resolved_creds and resolved_creds.exists():
        credentials = service_account.Credentials.from_service_account_file(
            str(resolved_creds),
            scopes=["https://www.googleapis.com/auth/cloud-platform"],
        )

    return bigquery.Client(project=project_id or settings.GOOGLE_CLOUD_PROJECT, credentials=credentials)


class GooglePatentsFetcher:
    """BigQuery-backed client for Google Patents public data."""

    DATASET = "patents-public-data.patents.publications"

    def __init__(self, project_id: Optional[str] = None):
        self.project_id = project_id or settings.GOOGLE_CLOUD_PROJECT
        self._client = None

    def _get_client(self):
        if self._client is None:
            try:
                self._client = build_google_bigquery_client(self.project_id)
            except ImportError as exc:  # pragma: no cover - dependency guard
                raise RuntimeError(
                    "google-cloud-bigquery is not installed. "
                    "Run: pip install google-cloud-bigquery"
                ) from exc
        return self._client

    def _build_query(self, keywords: list[str], limit: int = 20) -> str:
        # Build a safe list of quoted literal tokens; strip quotes to avoid injection.
        tokens = []
        for kw in keywords:
            clean = kw.replace("\\", "").replace("'", "").replace("`", "").strip()
            if clean:
                tokens.append(clean)

        if not tokens:
            tokens = ["product"]

        # The Google Patents public dataset stores text in *_localized repeated
        # records (language, text). Query title only for online requests; adding
        # abstract/claims multiplies BigQuery scan cost on this public table.
        where_clauses = []
        search_term = tokens[0]
        where_clauses.append(
            f"""
            EXISTS (
              SELECT 1 FROM UNNEST(title_localized) tl
              WHERE tl.language = 'en' AND search(tl.text, '{search_term}')
            )
            """
        )

        # Utility + design patents. publication_number prefix US-D... = design.
        return f"""
        SELECT
            publication_number,
            (SELECT STRING_AGG(tl.text, ' ') FROM UNNEST(title_localized) tl WHERE tl.language = 'en') AS title,
            publication_date,
            country_code,
            kind_code,
            "" AS abstract,
            "" AS inventor,
            "" AS assignee,
            CONCAT('https://patents.google.com/patent/', publication_number, '/en') AS url,
            CASE
              WHEN publication_number LIKE 'US-D%' THEN 3
              WHEN EXISTS (SELECT 1 FROM UNNEST(title_localized) tl WHERE tl.language = 'en' AND search(tl.text, '{search_term}')) THEN 2
              ELSE 1
            END AS relevance_bucket
        FROM `{self.DATASET}`
        WHERE ({' OR '.join(where_clauses)})
          AND country_code = 'US'
          AND (kind_code IN ('A1', 'A2', 'A', 'B1', 'B2') OR publication_number LIKE 'US-D%')
        ORDER BY relevance_bucket DESC, publication_date DESC
        LIMIT {int(limit)}
        """

    def _extract_keywords(self, product_title: str, category: str = "") -> list[str]:
        """Extract meaningful English search tokens from product title."""
        text = re.sub(r"[^a-zA-Z0-9\s]", " ", product_title)
        stop = {
            "with", "that", "this", "from", "your", "have", "been", "they", "will",
            "when", "what", "which", "their", "about", "would", "could", "should",
            "than", "also", "into", "some", "more", "very", "just", "each", "made",
            "make", "does", "only", "other", "many", "such", "these", "those",
        }
        tokens = []
        seen = set()
        for word in text.lower().split():
            if len(word) > 3 and word not in stop and word not in seen:
                tokens.append(word)
                seen.add(word)

        if not tokens and category:
            tokens = [category.lower().replace("_", " ")]

        if not tokens:
            tokens = ["device"]

        return tokens[:5]

    def _normalize(self, rows: list[dict]) -> list[dict]:
        """Normalise BigQuery rows to PatentFetcher-style dicts."""
        results = []
        for row in rows:
            results.append({
                "patent_number": row.get("publication_number", "").replace("US-", ""),
                "title": row.get("title", ""),
                "date": str(row.get("publication_date", row.get("filing_date", ""))),
                "abstract": row.get("abstract", "") or "",
                "claims_count": 0,
                "type": "design" if str(row.get("publication_number", "")).startswith("US-D") else "utility",
                "assignee": row.get("assignee", ""),
                "inventor": row.get("inventor", ""),
                "source": "google_patents_bigquery",
                "url": row.get("url", ""),
                "country_code": row.get("country_code", ""),
                "relevance_bucket": row.get("relevance_bucket", 0),
            })
        return results

    async def search(
        self,
        product_title: str,
        category: str = "",
        max_results: int = 20,
    ) -> list[dict]:
        """Search Google Patents public data via BigQuery."""
        if not settings.GOOGLE_PATENTS_BIGQUERY_ENABLED or not self.project_id:
            logger.info("Google Patents BigQuery integration is disabled.")
            return []

        keywords = self._extract_keywords(product_title, category)
        query = self._build_query(keywords, limit=max_results)

        logger.info(
            "Google Patents BigQuery search: project=%s keywords=%s",
            self.project_id,
            keywords,
        )

        try:
            from google.cloud import bigquery

            client = self._get_client()
            job_config = bigquery.QueryJobConfig(
                maximum_bytes_billed=max(1, int(settings.GOOGLE_BIGQUERY_MAX_BYTES_BILLED)),
                use_query_cache=True,
            )
            job = client.query(query, job_config=job_config)
            rows = list(job.result())
            patents = self._normalize(rows)
            logger.info(
                "Google Patents BigQuery returned %d patents; bytes=%s billed=%s",
                len(patents),
                getattr(job, "total_bytes_processed", None),
                getattr(job, "total_bytes_billed", None),
            )
            return patents
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("Google Patents BigQuery query failed: %s", exc)
            return []
