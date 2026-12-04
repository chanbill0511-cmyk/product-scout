"""机会发现候选生成与证据评分服务。

目标不是假装拥有完整实时市场库，而是把候选来源、估算口径、缺失证据和统一机会
评分明确暴露出来，让机会发现成为后续验证工作流入口。
"""
import hashlib
import math
import re
from typing import Any

from app.services.ai_task_service import ai_task_service
from app.services.amazon_category_taxonomy import resolve_amazon_category
from app.services.opportunity_evidence_context import missing_evidence, present_evidence
from app.services.opportunity_input_builder import score_canonical_opportunity


NICHE_DISCOVERY_PROMPT = """你是亚马逊美国站机会发现分析师。请只返回 JSON，不要 markdown。
你要基于用户种子词生成可验证的细分机会候选。
要求：
1. 不要编造实时数据来源，所有数值都是估算时必须能解释假设。
2. 候选必须是具体可搜索的英文关键词，不要给泛品类词。
3. 每个候选必须包含可执行的 evidence 和 missing_data。
4. competition 只能是 low/medium/high。
5. niche_level 只能是 蓝海/红海。
6. data_confidence 只能是 高/中/低。"""


FALLBACK_NICHES = [
    {"keyword": "portable blender", "category": "kitchen", "search_volume": 35000, "avg_price": 25.99, "competition": "medium", "margin": 35, "growth": 18.5, "niche_level": "蓝海", "trend": "up", "seasonality": "稳定"},
    {"keyword": "desk organizer", "category": "office", "search_volume": 28000, "avg_price": 19.99, "competition": "low", "margin": 40, "growth": 12.3, "niche_level": "蓝海", "trend": "up", "seasonality": "稳定"},
    {"keyword": "slow feeder dog bowl", "category": "pet_supplies", "search_volume": 18000, "avg_price": 14.99, "competition": "low", "margin": 42, "growth": 25.3, "niche_level": "蓝海", "trend": "up", "seasonality": "稳定"},
    {"keyword": "pickleball paddle", "category": "sports", "search_volume": 38000, "avg_price": 49.99, "competition": "medium", "margin": 32, "growth": 35.2, "niche_level": "蓝海", "trend": "up", "seasonality": "Q2-Q3 旺季"},
    {"keyword": "baby muslin blanket", "category": "baby", "search_volume": 18000, "avg_price": 18.99, "competition": "low", "margin": 42, "growth": 15.7, "niche_level": "蓝海", "trend": "up", "seasonality": "稳定"},
    {"keyword": "bluetooth sleep mask", "category": "electronics", "search_volume": 18000, "avg_price": 24.99, "competition": "low", "margin": 45, "growth": 28.5, "niche_level": "蓝海", "trend": "up", "seasonality": "稳定"},
    {"keyword": "macrame wall hanging", "category": "home", "search_volume": 15000, "avg_price": 29.99, "competition": "low", "margin": 50, "growth": 18.2, "niche_level": "蓝海", "trend": "up", "seasonality": "Q4 礼品季"},
    {"keyword": "reusable food bags", "category": "kitchen", "search_volume": 28000, "avg_price": 12.99, "competition": "medium", "margin": 42, "growth": 22.1, "niche_level": "蓝海", "trend": "up", "seasonality": "稳定"},
]


async def discover_niche_candidates(seed: str = "", category: str = "") -> dict:
    seed = (seed or "").strip().lower()
    if not seed:
        candidates = [_enrich_candidate(item, source="mock", confidence=0.25) for item in FALLBACK_NICHES]
        return {
            "candidates": candidates,
            "source": "mock",
            "meta": {
                "mode": "fallback_examples",
                "confidence": 0.25,
                "warnings": ["NO_SEED_KEYWORD", "EXAMPLE_DATA_ONLY"],
            },
        }

    fallback = {"candidates": _deterministic_candidates(seed, category), "data_confidence": "低"}
    ai_result = await ai_task_service.run_json_task(
        task_type="niche_discovery",
        system_prompt=NICHE_DISCOVERY_PROMPT,
        user_prompt=_discovery_prompt(seed, category),
        fallback_data=fallback,
        required_keys=["candidates"],
    )
    source = "ai" if ai_result["source"] == "ai" else "fallback"
    confidence = ai_result["confidence"] if source == "ai" else 0.35
    raw_candidates = ai_result.get("data", {}).get("candidates") or fallback["candidates"]
    candidates = [
        _enrich_candidate(candidate, source=source, confidence=confidence)
        for candidate in raw_candidates
        if isinstance(candidate, dict)
    ]
    return {
        "candidates": candidates,
        "source": "ai" if source == "ai" else "mock",
        "meta": {
            "mode": "ai_generated" if source == "ai" else "deterministic_seed_fallback",
            "model": ai_result.get("model"),
            "confidence": confidence,
            "warnings": ai_result.get("warnings", []),
        },
    }


def build_deterministic_niche_candidates(seed: str, category: str = "", confidence: float = 0.35) -> list[dict]:
    """生成可复现候选，供 AI 候选被强筛选清空时兜底。"""
    return [
        _enrich_candidate(candidate, source="fallback", confidence=confidence)
        for candidate in _deterministic_candidates((seed or "").strip().lower(), category)
    ]


def build_niche_detail(keyword: str, category: str = "") -> dict:
    candidate = _enrich_candidate(_deterministic_candidate(keyword, category, 0), source="mock", confidence=0.4)
    search_url = f"https://www.amazon.com/s?k={_quote(keyword)}"
    candidate["top_products"] = [_build_top_product(keyword, candidate, i, search_url) for i in range(5)]
    candidate["recommendation"] = _recommendation(candidate)
    return candidate


def _discovery_prompt(seed: str, category: str) -> str:
    category_hint = f"\n目标品类: {category}" if category else ""
    return f"""种子词: {seed}{category_hint}

返回 JSON:
{{
  "candidates": [
    {{
      "keyword": "specific long-tail keyword",
      "category": "Amazon category id, e.g. kitchen_dining/home_kitchen/pet_supplies/sports_outdoors/electronics/office_products/general",
      "search_volume": 12000,
      "avg_price": 24.99,
      "competition": "low",
      "margin": 35,
      "growth": 12.5,
      "seasonality": "稳定或旺季说明",
      "trend": "up/stable/down",
      "niche_level": "蓝海",
      "evidence": ["为什么是机会"],
      "missing_data": ["还缺什么验证"]
    }}
  ],
  "data_confidence": "中"
}}"""


def _enrich_candidate(raw: dict, source: str, confidence: float) -> dict:
    keyword = str(raw.get("keyword") or "unknown niche").strip().lower()
    category = _refine_category_for_keyword(str(raw.get("category") or "general"), keyword)
    category_context = resolve_amazon_category(category, keyword)
    normalized_category = category_context.get("amazon_category_id") or category
    search_volume = _safe_int(raw.get("search_volume"), _stable_range(keyword, 8000, 38000, "sv"))
    avg_price = _safe_float(raw.get("avg_price"), _stable_range(keyword, 1299, 4999, "price") / 100)
    competition = _normalize_competition(raw.get("competition"))
    margin = _safe_float(raw.get("margin"), _stable_range(keyword, 24, 48, "margin"))
    growth = _safe_float(raw.get("growth"), _stable_range(keyword, 6, 28, "growth"))
    trend = _normalize_trend(raw.get("trend"), growth)
    niche_level = _normalize_niche_level(raw.get("niche_level"), competition)
    seasonality = str(raw.get("seasonality") or "待验证")
    evidence = _list_or_default(raw.get("evidence"), [
        f"{keyword} 具备可搜索的细分需求",
        f"价格带约 ${avg_price:.2f}，适合做利润初筛",
        f"竞争强度估算为 {competition}",
    ])
    missing_data = _list_or_default(raw.get("missing_data"), [
        "缺少 SP-API 实时需求和竞品数据",
        "缺少 1688 供应链可用性验证",
        "缺少专利、商标和合规风险扫描",
    ])
    demand_strength = _demand_score(search_volume)
    competition_intensity = _competition_intensity(competition)
    source_context = _source_context(source, confidence, missing_data)
    final_opportunity = score_canonical_opportunity(
        demand_strength=demand_strength,
        competition_intensity=competition_intensity,
        profit_margin_pct=margin,
        risk_level=None,
        supply_chain_quality=None,
        supply_chain_confidence=None,
        supply_chain_status="unknown",
        source_context=source_context,
    )
    opportunity_score = int(final_opportunity.get("opportunity_score", 0))
    return {
        "keyword": keyword,
        "category": normalized_category,
        "category_context": category_context,
        "selection_tags": category_context.get("selection_tags", []),
        "search_volume": search_volume,
        "avg_price": round(avg_price, 2),
        "competition": competition,
        "margin": round(margin, 1),
        "growth": round(growth, 1),
        "seasonality": seasonality,
        "trend": trend,
        "niche_level": niche_level,
        "opportunity_score": opportunity_score,
        "data_source": source,
        "confidence": round(confidence, 2),
        "evidence": evidence,
        "missing_data": missing_data,
        "scores": {
            "demand_score": round(demand_strength),
            "competition_score": round(100 - competition_intensity),
            "profit_score": round(min(100, margin * 2.5)),
            "trend_score": round(max(0, min(100, growth * 3))),
            "execution_score": 30,
            "overall_score": opportunity_score,
        },
        "analysis": {
            "market_size": f"${search_volume * avg_price * 0.01:.0f}K/月",
            "growth_rate": f"{growth:.1f}%",
            "competitor_count": _stable_range(keyword, 35, 220, "competitors"),
            "avg_price": round(avg_price, 2),
            "avg_margin": f"{margin:.1f}%",
            "seasonality": seasonality,
            "entry_difficulty": "低" if competition == "low" else "中" if competition == "medium" else "高",
            "niche_level": niche_level,
            "trend_direction": trend,
            "evidence": evidence,
        },
        "final_opportunity": final_opportunity,
    }


def _deterministic_candidates(seed: str, category: str = "") -> list[dict]:
    modifiers = ["portable", "small", "premium", "travel", "organizer", "refillable"]
    use_cases = ["for home", "for office", "for travel", "for kids", "set", "kit"]
    candidates = [_deterministic_candidate(seed, category, 0)]
    for i in range(1, 6):
        prefix = modifiers[_stable_range(seed, 0, len(modifiers) - 1, f"m{i}")]
        suffix = use_cases[_stable_range(seed, 0, len(use_cases) - 1, f"u{i}")]
        keyword = f"{prefix} {seed} {suffix}".replace("  ", " ").strip()
        candidates.append(_deterministic_candidate(keyword, category, i))
    return candidates


def _deterministic_candidate(keyword: str, category: str, index: int) -> dict:
    competition_options = ["low", "medium", "high"]
    competition = competition_options[_stable_range(keyword, 0, 2, "comp")]
    return {
        "keyword": keyword,
        "category": _refine_category_for_keyword(category, keyword) if category else _guess_category(keyword),
        "search_volume": _stable_range(keyword, 6000, 42000, "sv"),
        "avg_price": round(_stable_range(keyword, 1199, 5999, "price") / 100, 2),
        "competition": competition,
        "margin": _stable_range(keyword, 22, 48, "margin"),
        "growth": round(_stable_range(keyword, 40, 320, "growth") / 10, 1),
        "seasonality": "待验证",
        "trend": "up" if index % 3 != 0 else "stable",
        "niche_level": "蓝海" if competition != "high" else "红海",
        "evidence": ["基于种子词生成的细分候选", "用于发现方向，需补充真实市场数据"],
        "missing_data": ["缺少 Amazon 实时需求数据", "缺少供应链验证", "缺少风险扫描"],
    }


def _refine_category_for_keyword(category: str, keyword: str) -> str:
    selected = resolve_amazon_category(category, "")
    guessed = resolve_amazon_category(_guess_category(keyword), keyword)
    selected_path = selected.get("amazon_category_path") or []
    guessed_path = guessed.get("amazon_category_path") or []
    if selected_path and guessed_path and selected_path[0] == guessed_path[0] and len(guessed_path) > len(selected_path):
        return str(guessed.get("amazon_category_id") or category)
    return category or str(guessed.get("amazon_category_id") or "general")


def _source_context(source: str, confidence: float, missing_data: list[str]) -> dict:
    freshness = "ai_estimated" if source == "ai" else "deterministic_estimate"
    missing_text = "、".join(missing_data)
    return {
        "demand_strength": present_evidence(source, confidence, freshness),
        "competition_intensity": present_evidence(source, confidence, freshness),
        "profit_margin_pct": present_evidence(source, min(confidence, 0.55), "estimated_margin"),
        "risk_level": missing_evidence("risk_scan", "风险扫描缺失"),
        "supply_chain_quality": missing_evidence("supplier_scoring", "供应链质量缺失"),
        "supply_chain_confidence": missing_evidence("supplier_scoring", "供应链价格可信度缺失"),
        "supplier_availability": missing_evidence("selected_supplier", missing_text or "供应商可用性未知"),
    }


def _demand_score(search_volume: int) -> float:
    if search_volume >= 50000:
        return 100
    if search_volume >= 20000:
        return 75 + (search_volume - 20000) / 30000 * 20
    if search_volume >= 8000:
        return 45 + (search_volume - 8000) / 12000 * 30
    return max(10, search_volume / 8000 * 45)


def _competition_intensity(level: str) -> float:
    return {"low": 28, "medium": 55, "high": 82}.get(level, 55)


def _build_top_product(keyword: str, niche: dict, index: int, search_url: str) -> dict:
    return {
        "asin": "",
        "title": f"{keyword.title()} Reference Product {index + 1}",
        "price": round(niche.get("avg_price", 25) * (0.82 + index * 0.08), 2),
        "rating": round(4.0 + (_stable_range(keyword, 0, 8, f"rating{index}") / 10), 1),
        "reviews": _stable_range(keyword, 120, 5200, f"reviews{index}"),
        "url": search_url,
        "rank": index + 1,
        "data_accuracy": "deterministic_estimate",
    }


def _recommendation(niche: dict) -> str:
    final = niche.get("final_opportunity") or {}
    decision = final.get("decision", "WATCH")
    if decision in ("BUY", "STRONG_BUY"):
        return "可进入验证队列，但必须先补齐供应链、风险和竞品证据后再决策。"
    if final.get("blocking_risks"):
        return "当前存在阻断或关键缺失，先处理阻断原因再复评。"
    return "当前仅适合作为观察方向，需补齐真实需求、竞品、供应链和风险数据。"


def _guess_category(keyword: str) -> str:
    text = keyword.lower()
    mapping = {
        "kitchen_dining": ["kitchen", "food", "bottle", "blender", "cup"],
        "pet_supplies": ["dog", "cat", "pet"],
        "sports_outdoors": ["yoga", "pickleball", "camping", "fitness"],
        "electronics": ["bluetooth", "usb", "phone", "charger", "led"],
        "office_products": ["desk", "office", "organizer"],
        "baby": ["baby", "kids", "toddler"],
        "home_kitchen": ["home", "wall", "storage", "decor"],
    }
    for category, tokens in mapping.items():
        if any(token in text for token in tokens):
            return category
    return "general"


def _quote(value: str) -> str:
    return re.sub(r"\s+", "+", value.strip())


def _stable_range(seed: str, low: int, high: int, salt: str) -> int:
    if high <= low:
        return low
    raw = hashlib.sha1(f"{seed}:{salt}".encode("utf-8")).hexdigest()
    return low + (int(raw[:8], 16) % (high - low + 1))


def _safe_float(value: Any, default: float) -> float:
    try:
        parsed = float(str(value).replace("$", "").replace("%", "").replace(",", ""))
        return parsed if math.isfinite(parsed) else float(default)
    except (TypeError, ValueError):
        return float(default)


def _safe_int(value: Any, default: int) -> int:
    try:
        parsed = float(str(value).replace(",", ""))
        return int(parsed) if math.isfinite(parsed) else int(default)
    except (TypeError, ValueError):
        return int(default)


def _normalize_competition(value: Any) -> str:
    text = str(value or "").lower()
    if text in {"low", "低"}:
        return "low"
    if text in {"high", "高", "激烈", "very high"}:
        return "high"
    return "medium"


def _normalize_trend(value: Any, growth: float) -> str:
    text = str(value or "").lower()
    if text in {"up", "上升"}:
        return "up"
    if text in {"down", "下降"}:
        return "down"
    return "up" if growth > 8 else "stable"


def _normalize_niche_level(value: Any, competition: str) -> str:
    text = str(value or "")
    if text in {"蓝海", "红海"}:
        return text
    return "红海" if competition == "high" else "蓝海"


def _list_or_default(value: Any, default: list[str]) -> list[str]:
    if isinstance(value, list):
        cleaned = [str(v) for v in value if str(v).strip()]
        return cleaned or default
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return default
