"""竞品关键词反查与市场容量卡。

这是对标 SellerSprite 竞品反查/市场分析的本地可执行版本：优先使用用户
导入的真实竞品 CSV 证据，从标题和竞品结构中提取流量词线索与市场进入判断。
"""
import math
import re
from typing import Any, Optional

from app.services.competitor_evidence_store import load_competitor_evidence


STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "your", "you", "are",
    "set", "pack", "pcs", "piece", "pieces", "new", "best", "amazon", "product",
    "black", "white", "blue", "red", "green", "small", "large",
}


async def build_competition_insights(
    keyword: str, *, platform: str = "amazon", marketplace: str = "",
) -> dict:
    record = await load_competitor_evidence(keyword, platform=platform, marketplace=marketplace)
    return {
        "reverse_keywords": build_reverse_keywords(record, keyword),
        "market_capacity": build_market_capacity_card(record, keyword),
    }


def build_reverse_keywords(record: Optional[dict], keyword: str = "", limit: int = 20) -> dict:
    if not record:
        return {
            "status": "missing",
            "data_source": None,
            "source": None,
            "items": [],
            "summary": "未导入真实竞品，无法反查竞品标题流量词。",
            "next_action": "先在竞品导入页上传 Amazon 搜索页 Top10 CSV。",
        }

    traffic_keywords = record.get("traffic_keywords") or []
    if traffic_keywords:
        return _build_real_traffic_reverse_keywords(record, keyword, limit)

    competitors = record.get("competitors") or []
    stats: dict[str, dict] = {}
    for comp in competitors:
        title = comp.get("title") or ""
        tokens = _tokens(title)
        phrases = _phrases(tokens)
        review_weight = 1 + min(2.0, _safe_float(comp.get("review_count"), 0) / 3000)
        rating_gap = max(0, 4.7 - _safe_float(comp.get("rating"), 0))
        for phrase in phrases:
            item = stats.setdefault(phrase, {
                "keyword": phrase,
                "frequency": 0,
                "weighted_score": 0.0,
                "competitor_asins": set(),
                "avg_price_values": [],
                "rating_gap": 0.0,
            })
            item["frequency"] += 1
            item["weighted_score"] += review_weight + rating_gap
            item["rating_gap"] += rating_gap
            if comp.get("asin"):
                item["competitor_asins"].add(comp.get("asin"))
            if _safe_float(comp.get("price"), 0) > 0:
                item["avg_price_values"].append(_safe_float(comp.get("price"), 0))

    root_tokens = set(_tokens(keyword))
    items = []
    for item in stats.values():
        if len(item["keyword"]) < 3:
            continue
        words = set(item["keyword"].split())
        if not words - root_tokens and len(words) == 1:
            continue
        avg_price_values = item.pop("avg_price_values")
        asins = sorted(item.pop("competitor_asins"))
        score = item["weighted_score"] * (1 + min(0.5, len(asins) / 10))
        items.append({
            "keyword": item["keyword"],
            "frequency": item["frequency"],
            "competitor_count": len(asins),
            "sample_asins": asins[:5],
            "avg_price": round(sum(avg_price_values) / len(avg_price_values), 2) if avg_price_values else None,
            "score": round(score, 2),
            "intent": _intent(item["keyword"]),
            "reason_codes": _keyword_reason_codes(item["keyword"], item["frequency"], len(asins), item["rating_gap"]),
        })

    items.sort(key=lambda x: (x["score"], x["competitor_count"], len(x["keyword"].split())), reverse=True)
    top = items[:limit]
    return {
        "status": "present",
        "data_source": "listing_inferred",
        "source": record.get("source"),
        "saved_at": record.get("saved_at"),
        "items": top,
        "summary": f"从 {len(competitors)} 个竞品标题中提取 {len(top)} 个可用流量词线索。",
        "next_action": "将高频长尾词加入关键词机会矩阵，并用于 Listing 标题/五点/广告小预算测试。",
    }


def build_market_capacity_card(record: Optional[dict], keyword: str = "") -> dict:
    if not record:
        return {
            "status": "missing",
            "capacity_score": 0,
            "entry_window": "UNKNOWN",
            "summary": "未导入真实竞品，无法生成市场容量卡。",
            "next_actions": ["上传 Amazon 搜索页 Top10 竞品 CSV", "补充价格、评论数、评分、BSR 字段"],
        }

    report = record.get("report") or {}
    competitors = record.get("competitors") or []
    if not competitors:
        return {
            "status": "missing",
            "capacity_score": 0,
            "entry_window": "UNKNOWN",
            "summary": "已导入真实流量词，但缺少竞品结构字段，无法计算价格带和评论门槛。",
            "next_actions": ["补充 Amazon Top10 竞品 CSV：asin/title/brand/price/review_count/rating", "保留真实流量词用于关键词验证"],
            "traffic_keyword_count": len(record.get("traffic_keywords") or []),
        }
    prices = [_safe_float(c.get("price"), 0) for c in competitors if _safe_float(c.get("price"), 0) > 0]
    reviews = [_safe_float(c.get("review_count"), 0) for c in competitors if _safe_float(c.get("review_count"), 0) >= 0]

    opportunity = _safe_float(report.get("opportunity_score"), 0)
    low_review_ratio = _safe_float(report.get("low_review_ratio"), 0)
    top3_share = _safe_float(report.get("top3_review_share"), 1)
    brand_hhi = _safe_float(report.get("brand_hhi"), 3000)
    price_dispersion = _safe_float(report.get("price_dispersion"), 0)

    review_barrier = _review_barrier(reviews)
    concentration_score = max(0, 100 - min(100, brand_hhi / 40) - top3_share * 20)
    entry_score = min(100, low_review_ratio * 220)
    price_score = min(100, price_dispersion * 180)
    capacity_score = round(opportunity * 0.45 + entry_score * 0.25 + concentration_score * 0.2 + price_score * 0.1, 1)
    entry_window = "OPEN" if capacity_score >= 70 else "TESTABLE" if capacity_score >= 50 else "NARROW" if capacity_score >= 35 else "CLOSED"

    return {
        "status": "present",
        "keyword": record.get("keyword") or keyword,
        "capacity_score": capacity_score,
        "entry_window": entry_window,
        "price_band": _price_band(prices),
        "review_barrier": review_barrier,
        "market_structure": {
            "brand_hhi": brand_hhi,
            "top3_review_share": top3_share,
            "low_review_ratio": low_review_ratio,
            "amazon_brand_share": report.get("amazon_brand_share"),
            "market_dominance": report.get("market_dominance"),
        },
        "summary": _capacity_summary(capacity_score, entry_window, low_review_ratio, review_barrier),
        "reason_codes": _capacity_reason_codes(entry_window, low_review_ratio, top3_share, brand_hhi, price_dispersion),
        "next_actions": _capacity_actions(entry_window),
        "evidence_source": "real_serp_csv",
    }


def _build_real_traffic_reverse_keywords(record: dict, keyword: str, limit: int) -> dict:
    root_tokens = set(_tokens(keyword))
    items = []
    for raw in (record.get("traffic_keywords") or [])[:500]:
        kw = str(raw.get("keyword") or "").strip().lower()
        if not kw:
            continue
        score = _traffic_keyword_score(raw)
        items.append({
            "keyword": kw,
            "frequency": 1,
            "competitor_count": raw.get("ranked_asin_count") or (1 if raw.get("asin") else 0),
            "sample_asins": [raw.get("asin")] if raw.get("asin") else [],
            "avg_price": None,
            "score": round(score, 2),
            "intent": _intent(kw),
            "data_source": "real_traffic",
            "search_volume": raw.get("search_volume"),
            "search_frequency_rank": raw.get("search_frequency_rank"),
            "click_share": raw.get("click_share"),
            "conversion_share": raw.get("conversion_share"),
            "organic_rank": raw.get("organic_rank"),
            "sponsored_rank": raw.get("sponsored_rank"),
            "traffic_source": raw.get("source") or record.get("source"),
            "reason_codes": _real_traffic_reason_codes(raw, kw, root_tokens),
        })

    items.sort(
        key=lambda x: (
            _safe_float(x.get("search_volume"), 0),
            _safe_float(x.get("click_share"), 0) + _safe_float(x.get("conversion_share"), 0),
            x["score"],
        ),
        reverse=True,
    )
    top = items[:limit]
    return {
        "status": "present",
        "data_source": "real_traffic",
        "source": record.get("source"),
        "saved_at": record.get("saved_at"),
        "items": top,
        "summary": f"已导入 {len(record.get('traffic_keywords') or [])} 个真实流量词，优先按搜索量/点击份额/转化份额排序。",
        "next_action": "将高搜索量且转化份额较好的长尾词放入关键词矩阵，优先验证竞品评论门槛和利润。",
    }


def _traffic_keyword_score(item: dict) -> float:
    volume = _safe_float(item.get("search_volume"), 0)
    click = _safe_float(item.get("click_share"), 0)
    conversion = _safe_float(item.get("conversion_share"), 0)
    sfr = _safe_float(item.get("search_frequency_rank"), 0)
    organic = _safe_float(item.get("organic_rank"), 0)
    volume_score = min(100, math.log10(volume + 1) / 5 * 100) if volume else 0
    share_score = min(100, (click + conversion) * 180)
    rank_score = max(0, 100 - min(100, sfr / 1000)) if sfr else 0
    organic_score = max(0, 100 - min(100, organic * 2)) if organic else 0
    weights = 0
    total = 0
    for score, weight, present in (
        (volume_score, 0.45, volume > 0),
        (share_score, 0.25, click > 0 or conversion > 0),
        (rank_score, 0.20, sfr > 0),
        (organic_score, 0.10, organic > 0),
    ):
        if present:
            total += score * weight
            weights += weight
    return total / weights if weights else 0


def _real_traffic_reason_codes(item: dict, keyword: str, root_tokens: set[str]) -> list[str]:
    codes = ["REAL_TRAFFIC_KEYWORD"]
    if _safe_float(item.get("search_volume"), 0) >= 1000:
        codes.append("SEARCH_VOLUME_PRESENT")
    if item.get("search_frequency_rank"):
        codes.append("ABA_OR_RANK_SIGNAL")
    if _safe_float(item.get("click_share"), 0) > 0 or _safe_float(item.get("conversion_share"), 0) > 0:
        codes.append("CLICK_CONVERSION_SHARE_PRESENT")
    if len(set(keyword.split()) - root_tokens) >= 1 and len(keyword.split()) >= 3:
        codes.append("REAL_LONG_TAIL")
    return codes


def _tokens(text: str) -> list[str]:
    out = []
    for token in re.split(r"[^a-zA-Z0-9]+", str(text or "").lower()):
        if len(token) >= 3 and token not in STOPWORDS and not token.isdigit():
            out.append(token)
    return out


def _phrases(tokens: list[str]) -> list[str]:
    phrases = []
    phrases.extend(tokens)
    for n in (2, 3):
        for i in range(0, max(0, len(tokens) - n + 1)):
            phrases.append(" ".join(tokens[i:i + n]))
    return phrases


def _intent(keyword: str) -> str:
    if any(x in keyword for x in ("replacement", "refill", "accessory", "parts")):
        return "accessory"
    if any(x in keyword for x in ("holder", "organizer", "storage", "case")):
        return "use_case"
    if len(keyword.split()) >= 3:
        return "long_tail"
    return "category"


def _keyword_reason_codes(keyword: str, frequency: int, competitor_count: int, rating_gap: float) -> list[str]:
    codes = []
    if frequency >= 3:
        codes.append("HIGH_SERP_FREQUENCY")
    if len(keyword.split()) >= 3:
        codes.append("LONG_TAIL_TRAFFIC")
    if competitor_count >= 3:
        codes.append("MULTI_COMPETITOR_SIGNAL")
    if rating_gap >= 1:
        codes.append("REVIEW_PAINPOINT_HINT")
    return codes or ["WEAK_SIGNAL"]


def _price_band(prices: list[float]) -> dict:
    if not prices:
        return {"min": None, "median": None, "max": None, "spread": None}
    ordered = sorted(prices)
    mid = len(ordered) // 2
    median = ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2
    return {
        "min": round(ordered[0], 2),
        "median": round(median, 2),
        "max": round(ordered[-1], 2),
        "spread": round((ordered[-1] - ordered[0]) / max(median, 1), 2),
    }


def _review_barrier(reviews: list[float]) -> dict:
    if not reviews:
        return {"median": None, "level": "UNKNOWN"}
    ordered = sorted(reviews)
    mid = len(ordered) // 2
    median = ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2
    level = "LOW" if median < 300 else "MEDIUM" if median < 1500 else "HIGH" if median < 5000 else "VERY_HIGH"
    return {"median": int(median), "level": level}


def _capacity_summary(score: float, window: str, low_review_ratio: float, review_barrier: dict) -> str:
    labels = {"OPEN": "进入窗口较好", "TESTABLE": "可小样本测试", "NARROW": "窗口较窄", "CLOSED": "不建议直接进入"}
    return f"{labels.get(window, '待确认')}，容量分 {score}；低评论首页比 {low_review_ratio:.0%}，评论门槛 {review_barrier.get('level')}。"


def _capacity_reason_codes(window: str, low_review_ratio: float, top3_share: float, brand_hhi: float, price_dispersion: float) -> list[str]:
    codes = [f"ENTRY_{window}"]
    if low_review_ratio >= 0.2:
        codes.append("LOW_REVIEW_ENTRY_WINDOW")
    if top3_share >= 0.5:
        codes.append("TOP3_REVIEW_CONCENTRATION")
    if brand_hhi >= 2500:
        codes.append("BRAND_CONCENTRATION")
    if price_dispersion >= 0.25:
        codes.append("PRICE_BAND_SPACE")
    return codes


def _capacity_actions(window: str) -> list[str]:
    if window in {"OPEN", "TESTABLE"}:
        return ["补供应链报价和利润测算", "围绕反查长尾词做广告小预算测试", "检查外观专利和合规风险"]
    if window == "NARROW":
        return ["只保留差异化强或供应链优势明显的方案", "优先寻找低评论细分长尾词", "不要直接打大词"]
    return ["暂缓进入该关键词主市场", "寻找更细分关键词或替代品类"]


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        value = float(value)
        if math.isfinite(value):
            return value
    except (TypeError, ValueError):
        pass
    return default
