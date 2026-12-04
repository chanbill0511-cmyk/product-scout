"""关键词机会矩阵服务。

对标卖家精灵的关键词选品思路：不只看单个搜索量，而是同时比较需求、
竞争、趋势、CPC、长尾程度和竞品证据，输出可直接行动的关键词优先级。
"""
import math
from typing import Any, Optional

from app.services.competitor_evidence_store import load_competitor_evidence


def build_keyword_opportunity_matrix(
    *,
    keyword: str,
    search_volume: Optional[int],
    competition_index: Any,
    cpc: Optional[float],
    trend_points: Optional[list[dict]] = None,
    related_keywords: Optional[list[dict]] = None,
    competitor_evidence: Optional[dict] = None,
    limit: int = 12,
    observed_only: bool = False,
) -> dict:
    keyword = _normalize_keyword(keyword)
    related_keywords = related_keywords or []
    trend_points = trend_points or []
    if observed_only:
        return _build_observed_matrix(keyword, search_volume, competition_index, cpc, related_keywords, competitor_evidence, limit)

    candidates = _candidate_keywords(
        keyword=keyword,
        search_volume=search_volume,
        competition_index=competition_index,
        cpc=cpc,
        related_keywords=related_keywords,
    )
    competitor_signal = _competitor_signal(competitor_evidence)
    trend_signal = _trend_signal(trend_points)

    items = []
    for candidate in candidates:
        item = _score_keyword(
            candidate,
            root_keyword=keyword,
            trend_signal=trend_signal,
            competitor_signal=competitor_signal,
        )
        items.append(item)

    items.sort(
        key=lambda x: (
            x["opportunity_score"],
            x["score_breakdown"]["competition"],
            x["score_breakdown"]["long_tail"],
        ),
        reverse=True,
    )
    for idx, item in enumerate(items[:limit], start=1):
        item["rank"] = idx

    return {
        "root_keyword": keyword,
        "items": items[:limit],
        "signals": {
            "trend": trend_signal,
            "competitor": competitor_signal,
        },
        "data_source": _matrix_source(competitor_signal, trend_signal),
        "summary": _summary(items[:limit], competitor_signal),
    }


def _build_observed_matrix(
    keyword: str, search_volume: Optional[int], competition_index: Optional[float],
    cpc: Optional[float], related_keywords: list[dict], competitor_evidence: Optional[dict], limit: int,
) -> dict:
    candidates = [{
        "keyword": keyword, "search_volume": search_volume, "competition_index": competition_index,
        "cpc": cpc, "source": "root",
    }]
    seen = {keyword}
    for raw in related_keywords:
        related = _normalize_keyword(raw.get("keyword"))
        if related and related not in seen:
            seen.add(related)
            candidates.append({
                "keyword": related, "search_volume": raw.get("search_volume"),
                "competition_index": None, "cpc": raw.get("cpc"), "source": "related",
            })
    items = []
    for rank, candidate in enumerate(candidates[:limit], start=1):
        volume = candidate["search_volume"]
        competition = candidate["competition_index"]
        candidate_cpc = candidate["cpc"]
        items.append({
            **candidate,
            "rank": rank,
            "opportunity_score": None,
            "priority": "WATCH",
            "intent": _intent_label(candidate["keyword"]),
            "score_breakdown": {
                "demand": round(_demand_score(volume), 1) if volume is not None else None,
                "competition": round(100 - competition, 1) if competition is not None else None,
                "trend": None,
                "cpc_efficiency": round(max(0, min(100, 100 - candidate_cpc / 3.5 * 100)), 1) if candidate_cpc is not None else None,
                "long_tail": round(_long_tail_score(candidate["keyword"], keyword), 1),
                "competitor": None,
            },
            "reason_codes": ["NEEDS_VERIFIED_METRICS"],
            "next_action": _next_action("WATCH", candidate["keyword"]),
        })
    competitor = _competitor_signal(competitor_evidence if competition_index is not None else None)
    return {
        "root_keyword": keyword,
        "items": items,
        "signals": {"trend": {"status": "missing", "score": None}, "competitor": competitor},
        "data_source": "mixed" if any(item["search_volume"] is not None for item in items) or competition_index is not None else "missing",
        "summary": "已列出当前站点可核验的关键词指标，缺项待补充。",
    }


async def build_keyword_opportunity_matrix_for_keyword(
    *,
    keyword: str,
    search_volume: int,
    competition_index: Any,
    cpc: float,
    trend_points: Optional[list[dict]] = None,
    related_keywords: Optional[list[dict]] = None,
    limit: int = 12,
) -> dict:
    evidence = await load_competitor_evidence(keyword)
    return build_keyword_opportunity_matrix(
        keyword=keyword,
        search_volume=search_volume,
        competition_index=competition_index,
        cpc=cpc,
        trend_points=trend_points,
        related_keywords=related_keywords,
        competitor_evidence=evidence,
        limit=limit,
    )


def _candidate_keywords(
    *,
    keyword: str,
    search_volume: int,
    competition_index: Any,
    cpc: float,
    related_keywords: list[dict],
) -> list[dict]:
    candidates = [{
        "keyword": keyword,
        "search_volume": _safe_int(search_volume),
        "competition_index": _normalize_competition(competition_index),
        "cpc": _safe_float(cpc, 0.8),
        "source": "root",
    }]
    seen = {keyword}
    for raw in related_keywords:
        if not isinstance(raw, dict):
            continue
        kw = _normalize_keyword(raw.get("keyword"))
        if not kw or kw in seen:
            continue
        seen.add(kw)
        candidates.append({
            "keyword": kw,
            "search_volume": _safe_int(raw.get("search_volume"), max(100, int(search_volume * 0.35))),
            "competition_index": _normalize_competition(raw.get("competition", competition_index)),
            "cpc": _safe_float(raw.get("cpc"), cpc or 0.8),
            "source": "related",
        })
    return candidates


def _score_keyword(candidate: dict, root_keyword: str, trend_signal: dict, competitor_signal: dict) -> dict:
    kw = candidate["keyword"]
    volume = _safe_int(candidate.get("search_volume"))
    competition = _normalize_competition(candidate.get("competition_index"))
    cpc = _safe_float(candidate.get("cpc"), 0.8)

    demand_score = _demand_score(volume)
    competition_score = max(0, min(100, 100 - competition))
    trend_score = trend_signal.get("score", 50)
    cpc_efficiency = max(0, min(100, 100 - (cpc / 3.5) * 100))
    long_tail_score = _long_tail_score(kw, root_keyword)
    competitor_score = competitor_signal.get("score")

    weights = {
        "demand": 0.28,
        "competition": 0.25,
        "trend": 0.18,
        "cpc": 0.12,
        "long_tail": 0.12,
        "competitor": 0.05 if competitor_score is not None else 0.0,
    }
    if competitor_score is None:
        # 竞品证据缺失时，把权重分给竞争和长尾，避免凭空假装有真实 SERP 证据。
        weights["competition"] += 0.03
        weights["long_tail"] += 0.02

    total = (
        demand_score * weights["demand"] +
        competition_score * weights["competition"] +
        trend_score * weights["trend"] +
        cpc_efficiency * weights["cpc"] +
        long_tail_score * weights["long_tail"] +
        (competitor_score or 0) * weights["competitor"]
    )
    score = round(max(0, min(100, total)), 1)
    priority = _priority(score, volume, competition)
    return {
        "keyword": kw,
        "source": candidate.get("source", "related"),
        "search_volume": volume,
        "competition_index": round(competition, 1),
        "cpc": round(cpc, 2),
        "opportunity_score": score,
        "priority": priority,
        "intent": _intent_label(kw),
        "score_breakdown": {
            "demand": round(demand_score, 1),
            "competition": round(competition_score, 1),
            "trend": round(trend_score, 1),
            "cpc_efficiency": round(cpc_efficiency, 1),
            "long_tail": round(long_tail_score, 1),
            "competitor": round(competitor_score, 1) if competitor_score is not None else None,
        },
        "reason_codes": _reason_codes(score, volume, competition, long_tail_score, trend_signal, competitor_signal),
        "next_action": _next_action(priority, kw),
    }


def _competitor_signal(record: Optional[dict]) -> dict:
    if not record:
        return {
            "status": "missing",
            "score": None,
            "summary": "未导入该关键词真实竞品证据",
        }
    report = record.get("report") or {}
    opportunity = _safe_float(report.get("opportunity_score"), 50)
    low_review_ratio = _safe_float(report.get("low_review_ratio"), 0)
    top3_share = _safe_float(report.get("top3_review_share"), 1)
    brand_hhi = _safe_float(report.get("brand_hhi"), 3000)
    score = opportunity * 0.55 + min(100, low_review_ratio * 220) * 0.2 + max(0, 100 - top3_share * 100) * 0.15 + max(0, 100 - brand_hhi / 50) * 0.1
    return {
        "status": "present",
        "score": round(max(0, min(100, score)), 1),
        "source": record.get("source"),
        "saved_at": record.get("saved_at"),
        "summary": f"已导入竞品 {report.get('total_competitors', 0)} 个，竞争机会分 {opportunity:.1f}",
        "metrics": {
            "total_competitors": report.get("total_competitors"),
            "opportunity_score": opportunity,
            "low_review_ratio": low_review_ratio,
            "top3_review_share": top3_share,
            "brand_hhi": brand_hhi,
        },
    }


def _trend_signal(points: list[dict]) -> dict:
    values = [_point_value(p) for p in points if _point_value(p) is not None]
    if len(values) < 3:
        return {"status": "missing", "score": 50, "direction": "UNKNOWN", "summary": "趋势点不足"}
    head = values[: max(1, len(values) // 3)]
    tail = values[-max(1, len(values) // 3):]
    first_avg = sum(head) / len(head)
    last_avg = sum(tail) / len(tail)
    change = (last_avg - first_avg) / max(first_avg, 1)
    volatility = _stddev(values) / max(sum(values) / len(values), 1)
    score = 50 + change * 60 - min(25, volatility * 20)
    direction = "UP" if change > 0.12 else "DOWN" if change < -0.12 else "STABLE"
    return {
        "status": "present",
        "score": round(max(0, min(100, score)), 1),
        "direction": direction,
        "change_pct": round(change * 100, 1),
        "volatility": round(volatility, 2),
        "summary": f"趋势 {direction}，近段变化 {change * 100:.1f}%",
    }


def _demand_score(volume: int) -> float:
    if volume <= 0:
        return 0
    # 对数压缩，避免大词无脑碾压长尾词。
    return max(0, min(100, math.log10(volume + 1) / math.log10(100000 + 1) * 100))


def _long_tail_score(keyword: str, root_keyword: str) -> float:
    words = keyword.split()
    count = len(words)
    if count >= 4:
        base = 92
    elif count == 3:
        base = 78
    elif count == 2:
        base = 58
    else:
        base = 32
    if keyword == root_keyword:
        base -= 8
    if any(token in keyword for token in ("for ", "with ", "without ", "small", "mini", "large", "portable", "rechargeable")):
        base += 8
    return max(0, min(100, base))


def _priority(score: float, volume: int, competition: float) -> str:
    if score >= 75 and volume >= 800 and competition <= 60:
        return "PRIORITIZE"
    if score >= 60 and volume >= 300:
        return "TEST"
    if score >= 42:
        return "WATCH"
    return "AVOID"


def _intent_label(keyword: str) -> str:
    if any(x in keyword for x in ("best", "top", "review")):
        return "comparison"
    if any(x in keyword for x in ("replacement", "refill", "accessories", "parts")):
        return "accessory"
    if any(x in keyword for x in ("for ", "with ", "without ", "small", "mini", "large")):
        return "long_tail_purchase"
    return "category"


def _reason_codes(score: float, volume: int, competition: float, long_tail: float, trend: dict, competitor: dict) -> list[str]:
    codes = []
    if volume >= 10000:
        codes.append("HIGH_DEMAND")
    elif volume >= 1000:
        codes.append("VALIDATED_DEMAND")
    else:
        codes.append("LOW_VOLUME_TEST_ONLY")
    if competition <= 35:
        codes.append("LOW_COMPETITION")
    elif competition >= 70:
        codes.append("HIGH_COMPETITION")
    if long_tail >= 75:
        codes.append("LONG_TAIL_ENTRY")
    if trend.get("direction") == "UP":
        codes.append("TREND_UP")
    elif trend.get("direction") == "DOWN":
        codes.append("TREND_DOWN")
    if competitor.get("status") == "present":
        codes.append("REAL_COMPETITOR_SIGNAL")
    if score >= 75:
        codes.append("KEYWORD_PRIORITY")
    return codes


def _next_action(priority: str, keyword: str) -> str:
    if priority == "PRIORITIZE":
        return f"优先围绕 '{keyword}' 做竞品 CSV 导入、供应链验证和 Listing 关键词布局。"
    if priority == "TEST":
        return f"用 '{keyword}' 做小样本广告/搜索页验证，确认点击成本和转化意图。"
    if priority == "WATCH":
        return f"暂列观察词，补真实搜索量、竞品和趋势证据后再推进。"
    return f"暂不作为主攻词，除非供应链或差异化优势很强。"


def _summary(items: list[dict], competitor_signal: dict) -> str:
    if not items:
        return "暂无可评分关键词。"
    top = items[0]
    real_note = "已结合真实竞品证据" if competitor_signal.get("status") == "present" else "未结合真实竞品证据"
    return f"优先词为 {top['keyword']}，机会分 {top['opportunity_score']}，建议 {top['priority']}；{real_note}。"


def _matrix_source(competitor_signal: dict, trend_signal: dict) -> str:
    has_real = competitor_signal.get("status") == "present" or trend_signal.get("status") == "present"
    return "mixed" if has_real else "mock"


def _normalize_keyword(value: Any) -> str:
    return " ".join(str(value or "").strip().lower().split())


def _normalize_competition(value: Any) -> float:
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"低", "low"}:
            return 25.0
        if text in {"中", "medium"}:
            return 50.0
        if text in {"高", "high"}:
            return 78.0
        try:
            value = float(text)
        except ValueError:
            return 55.0
    value = _safe_float(value, 55)
    if value <= 1:
        value *= 100
    return max(0, min(100, value))


def _point_value(point: dict) -> Optional[float]:
    if not isinstance(point, dict):
        return None
    value = point.get("volume", point.get("value"))
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _stddev(values: list[float]) -> float:
    if not values:
        return 0
    mean = sum(values) / len(values)
    return math.sqrt(sum((v - mean) ** 2 for v in values) / len(values))


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default
