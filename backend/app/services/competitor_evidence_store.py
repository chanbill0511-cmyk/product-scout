"""真实竞品证据仓库。

竞品导入模块和机会发现模块共享这里的关键词级 SERP 证据。Redis 不可用时保留
进程内副本，保证本地桌面版仍能在一次运行期间复用导入数据。
"""
import logging
from datetime import timedelta
from typing import Optional

from app.core.cache import cache
from app.schemas.common import now_iso
from app.services.competition_service import CompetitorInput, CompetitionReport
from app.services.evidence_service import load_evidence_records, save_evidence_record


COMPETITOR_EVIDENCE_TTL = timedelta(days=7)
_MEMORY_STORE: dict[str, dict] = {}
logger = logging.getLogger(__name__)


def normalize_keyword(value: str) -> str:
    return " ".join(str(value or "").strip().lower().split())


def competitor_evidence_key(keyword: str, *, platform: str = "amazon", marketplace: str = "") -> str:
    keyword = normalize_keyword(keyword)
    platform = platform.strip().lower()
    marketplace = marketplace.strip().upper()
    if marketplace:
        return f"competitor:evidence:v2:{platform}:{marketplace}:{keyword}"
    return f"competitor:evidence:{keyword}"


async def save_competitor_evidence(
    *,
    keyword: str,
    report: CompetitionReport,
    competitors: list[CompetitorInput],
    traffic_keywords: Optional[list[dict]] = None,
    warnings: Optional[list[str]] = None,
    source: str = "manual_import",
    top_n: int = 10,
    platform: str = "amazon",
    marketplace: str = "",
) -> dict:
    platform = platform.strip().lower()
    marketplace = marketplace.strip().upper()
    record = {
        "keyword": normalize_keyword(keyword),
        "platform": platform if marketplace else "",
        "marketplace": marketplace,
        "source": source,
        "saved_at": now_iso(),
        "top_n": top_n,
        "warnings": warnings or [],
        "report": competition_report_to_dict(report),
        "competitors": [competitor_to_dict(item) for item in competitors[:top_n]],
        "traffic_keywords": traffic_keywords or [],
    }
    key = competitor_evidence_key(keyword, platform=platform, marketplace=marketplace)
    if marketplace:
        previous = await load_competitor_evidence(keyword, platform=platform, marketplace=marketplace) or {}
    else:
        previous = {}
    record.update(await _write_evidence_hub_records(record))
    if not competitors and previous.get("competitors"):
        for field in ("report", "competitors", "competition_evidence_id", "competition_captured_at", "top_n"):
            record[field] = previous.get(field)
    if not traffic_keywords and previous.get("traffic_keywords"):
        for field in ("traffic_keywords", "traffic_evidence_id", "traffic_captured_at"):
            record[field] = previous.get(field)
    _MEMORY_STORE[key] = record
    await cache.set(key, record, COMPETITOR_EVIDENCE_TTL)
    return record


async def load_competitor_evidence(
    keyword: str, *, platform: str = "amazon", marketplace: str = "",
) -> Optional[dict]:
    platform = platform.strip().lower()
    marketplace = marketplace.strip().upper()
    key = competitor_evidence_key(keyword, platform=platform, marketplace=marketplace)
    for record in (await cache.get(key), _MEMORY_STORE.get(key)):
        if (
            record
            and (record.get("marketplace") or "") == marketplace
            and (not marketplace or record.get("platform") == platform)
        ):
            _MEMORY_STORE[key] = record
            return record
    recovered = await _recover_from_evidence_hub(keyword, platform=platform, marketplace=marketplace)
    if recovered:
        _MEMORY_STORE[key] = recovered
        await cache.set(key, recovered, COMPETITOR_EVIDENCE_TTL)
    return recovered


async def clear_competitor_evidence(
    keyword: str, *, platform: str = "amazon", marketplace: str = "",
) -> None:
    key = competitor_evidence_key(keyword, platform=platform, marketplace=marketplace)
    _MEMORY_STORE.pop(key, None)
    await cache.delete(key)


def competition_report_to_dict(report: CompetitionReport) -> dict:
    return {
        "total_competitors": report.total_competitors,
        "avg_price": report.avg_price,
        "price_range": list(report.price_range),
        "price_distribution": report.price_distribution,
        "avg_rating": report.avg_rating,
        "avg_reviews": report.avg_reviews,
        "rating_distribution": report.rating_distribution,
        "review_distribution": report.review_distribution,
        "brand_hhi": report.brand_hhi,
        "top3_review_share": report.top3_review_share,
        "amazon_brand_share": report.amazon_brand_share,
        "low_review_ratio": report.low_review_ratio,
        "price_dispersion": report.price_dispersion,
        "rating_gap": report.rating_gap,
        "brand_concentration": report.brand_concentration,
        "amazon_brand_count": report.amazon_brand_count,
        "market_dominance": report.market_dominance,
        "entry_barrier": report.entry_barrier,
        "opportunity_score": report.opportunity_score,
        "confidence": report.confidence,
        "data_source": report.data_source,
        "entry_opportunity": report.entry_opportunity,
        "missing_fields": report.missing_fields,
    }


def competitor_to_dict(item: CompetitorInput) -> dict:
    return {
        "asin": item.asin,
        "title": item.title,
        "brand": item.brand,
        "price": item.price,
        "rating": item.rating,
        "review_count": item.review_count,
        "bsr_rank": item.bsr_rank,
        "is_amazon_brand": item.is_amazon_brand,
        "is_fba": item.is_fba,
        "seller_name": item.seller_name,
        "seller_type": item.seller_type,
        "seller_count": item.seller_count,
    }


async def _write_evidence_hub_records(record: dict) -> dict:
    """同步写入统一证据账本。

    这里失败不能影响旧竞品导入链路，所以只记录日志。Evidence Hub 是增强证据层，
    不是导入成功的唯一存储。
    """
    evidence_ids = {}
    try:
        scope = {"platform": record["platform"], "marketplace": record["marketplace"]}
        keyword = record.get("keyword", "")
        report = record.get("report") or {}
        competitors = record.get("competitors") or []
        traffic_keywords = record.get("traffic_keywords") or []
        source = record.get("source") or "competition.import"
        warnings = record.get("warnings") or []

        if competitors or report.get("total_competitors"):
            saved = await save_evidence_record(
                entity_type="keyword",
                entity_id=keyword,
                source=source,
                source_type="real_csv",
                confidence=report.get("confidence", 0.75),
                tags=["competition_structure", "competitor_csv"],
                raw_payload={
                    "report": report,
                    "competitors": competitors,
                    "warnings": warnings,
                },
                normalized_payload={
                    **scope,
                    "evidence_type": "competition_structure",
                    "keyword": keyword,
                    "competitor_count": len(competitors),
                    "top_n": record.get("top_n"),
                    "total_competitors": report.get("total_competitors"),
                    "brand_hhi": report.get("brand_hhi"),
                    "low_review_ratio": report.get("low_review_ratio"),
                    "top3_review_share": report.get("top3_review_share"),
                    "amazon_brand_share": report.get("amazon_brand_share"),
                    "price_dispersion": report.get("price_dispersion"),
                    "entry_barrier": report.get("entry_barrier"),
                    "opportunity_score": report.get("opportunity_score"),
                    "summary": f"竞品结构 {len(competitors)} 个 ASIN，机会分 {report.get('opportunity_score', '—')}",
                },
            )
            evidence_ids["competition_evidence_id"] = saved.get("record_id")
            evidence_ids["competition_captured_at"] = saved.get("captured_at")

        if traffic_keywords:
            saved = await save_evidence_record(
                entity_type="keyword",
                entity_id=keyword,
                source=source,
                source_type="real_csv",
                confidence=0.9,
                tags=["traffic_keywords", "keyword_demand"],
                raw_payload={
                    "traffic_keywords": traffic_keywords,
                    "warnings": warnings,
                },
                normalized_payload={
                    **scope,
                    "evidence_type": "traffic_keywords",
                    "keyword": keyword,
                    "keyword_count": len(traffic_keywords),
                    "top_keywords": [
                        {
                            "keyword": item.get("keyword"),
                            "search_volume": item.get("search_volume"),
                            "click_share": item.get("click_share"),
                            "conversion_share": item.get("conversion_share"),
                            "source": item.get("source"),
                        }
                        for item in traffic_keywords[:20]
                    ],
                    "summary": f"真实流量词 {len(traffic_keywords)} 条",
                },
            )
            evidence_ids["traffic_evidence_id"] = saved.get("record_id")
            evidence_ids["traffic_captured_at"] = saved.get("captured_at")
    except Exception:
        logger.exception("Failed to write competitor evidence to Evidence Hub")
    return evidence_ids


async def _recover_from_evidence_hub(keyword: str, *, platform: str, marketplace: str) -> Optional[dict]:
    """从持久化 Evidence Hub 回补竞品证据。

    桌面版重启后内存缓存会丢失；Redis 也可能未持久化。Evidence Hub 是 JSONL，
    可作为稳定兜底，确保导入中心写入的真实 CSV 不会在重启后从算法链路消失。
    """
    keyword_norm = normalize_keyword(keyword)
    if not keyword_norm:
        return None
    try:
        records = await load_evidence_records(
            "keyword", keyword_norm, platform=platform if marketplace else "",
            marketplace=marketplace, limit=80,
        )
    except Exception:
        logger.exception("Failed to recover competitor evidence from Evidence Hub")
        return None

    competition_record = None
    traffic_record = None
    for record in records:
        if not record.get("is_scoring_eligible"):
            continue
        payload = record.get("normalized_payload") or {}
        tags = record.get("tags") or []
        evidence_type = payload.get("evidence_type")
        if not competition_record and (evidence_type == "competition_structure" or "competition_structure" in tags):
            competition_record = record
        if not traffic_record and (evidence_type == "traffic_keywords" or "traffic_keywords" in tags):
            traffic_record = record
        if competition_record and traffic_record:
            break

    if not competition_record and not traffic_record:
        return None

    comp_raw = (competition_record or {}).get("raw_payload") or {}
    traffic_raw = (traffic_record or {}).get("raw_payload") or {}
    comp_payload = (competition_record or {}).get("normalized_payload") or {}
    traffic_payload = (traffic_record or {}).get("normalized_payload") or {}
    report = comp_raw.get("report") or {}
    competitors = comp_raw.get("competitors") or []
    traffic_keywords = traffic_raw.get("traffic_keywords") or []
    if not traffic_keywords:
        traffic_keywords = traffic_payload.get("top_keywords") or []

    if not report and not competitors and not traffic_keywords:
        return None

    latest_at = max(
        [str(item.get("created_at") or "") for item in [competition_record, traffic_record] if item],
        default="",
    )
    source = (
        (competition_record or {}).get("source")
        or (traffic_record or {}).get("source")
        or "evidence_hub.recovered"
    )
    return {
        "keyword": keyword_norm,
        "platform": platform if marketplace else "",
        "marketplace": marketplace,
        "competition_evidence_id": (competition_record or {}).get("record_id"),
        "traffic_evidence_id": (traffic_record or {}).get("record_id"),
        "competition_captured_at": (competition_record or {}).get("captured_at"),
        "traffic_captured_at": (traffic_record or {}).get("captured_at"),
        "source": f"evidence_hub.{source}",
        "saved_at": latest_at,
        "top_n": comp_payload.get("top_n") or len(competitors) or 10,
        "warnings": [],
        "report": report,
        "competitors": competitors,
        "traffic_keywords": traffic_keywords,
        "recovered_from": "evidence_hub",
    }
