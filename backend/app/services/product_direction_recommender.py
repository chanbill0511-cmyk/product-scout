"""Evidence-fused product direction recommender.

This layer turns imported traffic keywords, competitor structure and review
pain points into concrete product directions. It does not make legal or launch
decisions; it gives testable direction hypotheses with evidence and gates.
"""
from typing import Any, Optional


def build_evidence_fused_directions(
    *,
    keyword: str,
    category: str,
    target_price: Optional[float] = None,
    keyword_signal: Optional[dict] = None,
    competition_evidence: Optional[dict] = None,
    competitor_record: Optional[dict] = None,
    review_signal: Optional[dict] = None,
    supply_result: Optional[dict] = None,
    risk_result: Optional[dict] = None,
    limit: int = 4,
) -> list[dict]:
    """Build testable product directions from the strongest available evidence."""
    keyword = _norm(keyword)
    category = str(category or "general")
    target_price = _safe_float(target_price, None)
    keyword_signal = keyword_signal or {}
    competition_evidence = competition_evidence or {}
    competitor_record = competitor_record or {}
    review_signal = review_signal or {}
    supply_result = supply_result or {}
    risk_result = risk_result or {}

    candidates = _candidate_keywords(keyword, keyword_signal, competition_evidence, competitor_record, limit=max(limit * 3, 8))
    if not candidates:
        candidates = [{"keyword": keyword, "score": 35, "source": "seed_keyword", "reason_codes": ["SEED_KEYWORD_ONLY"]}]

    painpoints = _review_painpoints(review_signal)
    hooks = _painpoint_hooks(painpoints)
    market = competition_evidence.get("market_capacity") or {}
    review_barrier = competition_evidence.get("review_barrier") or market.get("review_barrier") or {}
    price_band = market.get("price_band") or _price_band_from_competitors(competitor_record.get("competitors") or [])
    supply = _supply_context(supply_result)
    risk_notes = _risk_notes(risk_result)
    avoid = _avoidance_notes(risk_result, painpoints)

    directions = []
    for index, item in enumerate(candidates[:limit], start=1):
        kw = item.get("keyword") or keyword
        evidence_strength = _evidence_strength(item, competition_evidence, competitor_record, review_signal, supply_result, risk_result)
        target = _direction_price(target_price, price_band, index)
        direction = {
            "name": _direction_name(kw, index),
            "keyword": kw,
            "category": category,
            "target_price": target,
            "estimated_purchase_rmb": supply.get("price_rmb"),
            "profit_margin_pct": supply.get("profit_margin_pct"),
            "positioning": _positioning(kw, item, review_barrier),
            "angle": _angle(kw, item, painpoints),
            "target_customer": _target_customer(kw, category),
            "differentiation": _differentiation(kw, hooks),
            "differentiation_hooks": _differentiation_hooks(kw, hooks),
            "product_spec_hypothesis": _spec_hypothesis(kw, category, painpoints, supply),
            "avoid_shapes_or_claims": avoid,
            "evidence": _direction_evidence(item, competition_evidence, review_signal, supply_result, risk_result),
            "evidence_strength": evidence_strength,
            "confidence": _direction_confidence(evidence_strength, supply_result, risk_result),
            "source_mix": _source_mix(item, competition_evidence, competitor_record, review_signal, supply_result, risk_result),
            "demand_signal": _demand_signal(item),
            "competition_signal": _competition_signal(competition_evidence),
            "painpoint_signal": _painpoint_signal(review_signal, painpoints),
            "risk_notes": risk_notes,
            "validation_actions": _validation_actions(item, competition_evidence, review_signal, supply_result, risk_result),
            "pass_criteria": _pass_criteria(item, review_barrier, supply, risk_result),
            "recommendation": _recommendation(evidence_strength, supply_result, risk_result),
        }
        directions.append(direction)

    return directions


def _candidate_keywords(keyword: str, keyword_signal: dict, competition: dict, record: dict, limit: int) -> list[dict]:
    candidates: list[dict] = []
    seen = set()

    def add(raw: dict, source: str, fallback_score: float = 0):
        kw = _norm(raw.get("keyword") or raw.get("term") or "")
        if not kw or kw in seen:
            return
        seen.add(kw)
        score = _safe_float(raw.get("score"), None)
        if score is None:
            score = _safe_float(raw.get("opportunity_score"), None)
        if score is None:
            score = _traffic_score(raw) or fallback_score
        candidates.append({
            "keyword": kw,
            "score": round(score or 0, 2),
            "source": source,
            "search_volume": _safe_float(raw.get("search_volume"), None),
            "click_share": _safe_float(raw.get("click_share"), None),
            "conversion_share": _safe_float(raw.get("conversion_share"), None),
            "organic_rank": raw.get("organic_rank"),
            "reason_codes": raw.get("reason_codes") or [],
            "raw": raw,
        })

    for raw in (record.get("traffic_keywords") or [])[:100]:
        if isinstance(raw, dict):
            add(raw, "real_traffic_keywords", fallback_score=55)
    for raw in ((competition.get("reverse_keywords") or {}).get("items") or [])[:100]:
        if isinstance(raw, dict):
            add(raw, raw.get("data_source") or "reverse_keywords", fallback_score=45)
    for raw in ((keyword_signal.get("opportunity_matrix") or {}).get("items") or [])[:100]:
        if isinstance(raw, dict):
            add(raw, raw.get("data_source") or "keyword_matrix", fallback_score=40)

    if keyword and keyword not in seen:
        add({"keyword": keyword, "score": keyword_signal.get("top_keyword_score") or 35}, "seed_keyword", fallback_score=35)

    candidates.sort(
        key=lambda item: (
            1 if item["source"] == "real_traffic_keywords" else 0,
            _safe_float(item.get("search_volume"), 0) or 0,
            _safe_float(item.get("click_share"), 0) or 0,
            item.get("score") or 0,
        ),
        reverse=True,
    )
    return candidates[:limit]


def _review_painpoints(review_signal: dict) -> list[dict]:
    if review_signal.get("status") != "present":
        return []
    terms = []
    for item in review_signal.get("top_negative_terms") or []:
        if isinstance(item, dict) and item.get("term"):
            terms.append({"term": _norm(item.get("term")), "count": int(_safe_float(item.get("count"), 0) or 0)})
    return terms[:8]


def _painpoint_hooks(painpoints: list[dict]) -> list[str]:
    hooks = []
    for item in painpoints[:4]:
        term = item["term"]
        if term in {"battery", "charge", "charging", "power"}:
            hooks.append("围绕续航/充电稳定性做可验证改款")
        elif term in {"noise", "loud", "sound"}:
            hooks.append("把低噪作为明确规格和测试卖点")
        elif term in {"broken", "break", "cheap", "quality"}:
            hooks.append("强化耐用结构、材料厚度和质检标准")
        elif term in {"size", "small", "large", "fit"}:
            hooks.append("提供尺寸适配或可调节结构")
        elif term in {"leak", "water", "spill"}:
            hooks.append("把防漏/密封作为核心结构验证")
        else:
            hooks.append(f"围绕差评痛点「{term}」做差异化")
    return list(dict.fromkeys(hooks))[:4]


def _supply_context(supply_result: dict) -> dict:
    data = supply_result.get("data") or {}
    selected = data.get("selected_supplier") or {}
    cost = data.get("cost_breakdown") or {}
    compact_selected = supply_result.get("selected_supplier") or {}
    compact_cost = supply_result.get("cost_breakdown") or {}
    return {
        "supplier_name": selected.get("name") or compact_selected.get("name"),
        "price_rmb": _safe_float(selected.get("price_rmb") or compact_selected.get("price_rmb"), None),
        "quality_score": _safe_float(selected.get("quality_score") or compact_selected.get("quality_score"), None),
        "profit_margin_pct": _safe_float(cost.get("profit_margin_pct") or compact_cost.get("profit_margin_pct"), None),
        "source": supply_result.get("source"),
        "status": supply_result.get("status"),
    }


def _direction_price(target_price: Optional[float], price_band: dict, index: int) -> float:
    if target_price and target_price > 0:
        return round(target_price * (1 + (index - 2) * 0.06), 2)
    median = _safe_float(price_band.get("median"), None) if isinstance(price_band, dict) else None
    if median and median > 0:
        return round(median * (1 + (index - 2) * 0.06), 2)
    return round(24.99 * (1 + (index - 2) * 0.06), 2)


def _positioning(keyword: str, item: dict, review_barrier: dict) -> str:
    barrier = str(review_barrier.get("level") or "UNKNOWN")
    source = item.get("source")
    if source == "real_traffic_keywords":
        base = "真实流量词切入，优先验证搜索量、点击份额和转化份额。"
    elif "long" in " ".join(item.get("reason_codes") or []).lower() or len(keyword.split()) >= 4:
        base = "长尾细分切入，适合小批量验证和精准 Listing。"
    else:
        base = "主词需求较泛，需要用可见差异化和价格带验证。"
    if barrier == "LOW":
        return base + " 当前评论门槛偏低，可优先测试新品切入。"
    if barrier == "HIGH":
        return base + " 评论门槛偏高，必须避开头部同质化卖点。"
    return base


def _angle(keyword: str, item: dict, painpoints: list[dict]) -> str:
    if painpoints:
        return f"围绕「{painpoints[0]['term']}」痛点的 {keyword} 改款"
    if item.get("source") == "real_traffic_keywords":
        return f"围绕真实搜索词「{keyword}」的需求验证款"
    if "portable" in keyword or "travel" in keyword:
        return "便携/旅行场景验证款"
    if "rechargeable" in keyword or "wireless" in keyword:
        return "无线/充电规格验证款"
    return "差异化入门测试款"


def _target_customer(keyword: str, category: str) -> str:
    text = f"{keyword} {category}".lower()
    if "pet" in text or "dog" in text or "cat" in text:
        return "重视安全、清洁和耐用性的宠物家庭"
    if "baby" in text:
        return "对安全认证和易清洁敏感的家庭用户"
    if "office" in text:
        return "重视收纳效率和桌面美观的办公用户"
    if "travel" in text or "portable" in text:
        return "需要轻量便携和快速收纳的出行用户"
    return "对价格、质量和场景图敏感的中端用户"


def _differentiation(keyword: str, hooks: list[str]) -> list[str]:
    notes = list(hooks)
    if hooks:
        notes.insert(0, "优先围绕评论痛点改款")
    if "portable" in keyword or "mini" in keyword:
        notes.append("突出便携尺寸、收纳和旅行场景")
    if "rechargeable" in keyword or "wireless" in keyword:
        notes.append("明确电池容量、续航和安全认证")
    notes.extend([
        "结构/材质做出可见差异，避免供应商通用外观",
        "重做包装、说明书和场景图，形成自有 Listing 资产",
    ])
    return list(dict.fromkeys(notes))[:4]


def _differentiation_hooks(keyword: str, hooks: list[str]) -> list[str]:
    result = _differentiation(keyword, hooks)
    result.append("把差异点转成样品验收标准，不只写成卖点")
    return list(dict.fromkeys(result))[:5]


def _spec_hypothesis(keyword: str, category: str, painpoints: list[dict], supply: dict) -> list[str]:
    specs = []
    terms = {item["term"] for item in painpoints}
    if {"battery", "charge", "charging", "power"} & terms or "rechargeable" in keyword:
        specs.append("定义续航、充电接口、过充保护和电池认证要求")
    if {"noise", "loud", "sound"} & terms:
        specs.append("要求供应商提供噪音分贝测试或样品实测")
    if {"broken", "break", "cheap", "quality"} & terms:
        specs.append("提高关键受力部位材料/厚度，并做跌落或疲劳测试")
    if {"leak", "water", "spill"} & terms:
        specs.append("做密封、防漏和清洁便利性验证")
    if supply.get("quality_score") is not None:
        specs.append(f"优先沿用质量分 {supply['quality_score']:.0f}+ 的供应商方案再改款")
    specs.append("所有外观件先做专利粗筛，避免复刻头部竞品轮廓")
    return list(dict.fromkeys(specs))[:5]


def _avoidance_notes(risk_result: dict, painpoints: list[dict]) -> list[str]:
    notes = ["避免直接复刻头部竞品轮廓、开孔、按键和装饰纹理", "避免标题使用品牌词、认证词和未经验证的功效宣称"]
    if risk_result.get("risk_gate") in {"NEEDS_REVIEW", "HIGH_RISK", "BLOCKED"} or risk_result.get("source") in {"mock", "missing"}:
        notes.insert(0, "风险未确认前不得上架或下单大货")
    if any(item["term"] in {"battery", "charge", "power"} for item in painpoints):
        notes.append("电池/充电类卖点必须先确认认证和运输限制")
    return list(dict.fromkeys(notes))[:4]


def _direction_evidence(item: dict, competition: dict, review_signal: dict, supply: dict, risk: dict) -> list[str]:
    evidence = [f"关键词来源 {item.get('source')} / 分数 {item.get('score', '—')}"]
    if item.get("search_volume"):
        evidence.append(f"真实搜索量 {int(item['search_volume'])}")
    if item.get("click_share") is not None or item.get("conversion_share") is not None:
        evidence.append(f"点击/转化份额 {item.get('click_share', '—')} / {item.get('conversion_share', '—')}")
    barrier = competition.get("review_barrier") or {}
    if competition.get("status") in {"present", "partial"}:
        evidence.append(f"评论门槛 {barrier.get('level', 'UNKNOWN')} / 中位数 {barrier.get('median', '—')}")
    if review_signal.get("status") == "present":
        evidence.append(f"评论信号 {review_signal.get('sentiment_risk')} / 调整 {review_signal.get('score_adjustment', 0):+}")
    supply_ctx = _supply_context(supply)
    if supply_ctx.get("status") == "present":
        evidence.append(f"供应商质量 {supply_ctx.get('quality_score', '—')} / 利润 {supply_ctx.get('profit_margin_pct', '—')}%")
    evidence.append(f"风险门禁 {risk.get('risk_gate', '待确认')}")
    return evidence[:6]


def _evidence_strength(item: dict, competition: dict, record: dict, review: dict, supply: dict, risk: dict) -> int:
    score = 0
    if item.get("source") == "real_traffic_keywords" or item.get("search_volume"):
        score += 25
    elif item.get("source") in {"keyword_matrix", "listing_inferred"}:
        score += 12
    if competition.get("status") == "present" and (record.get("competitors") or []):
        score += 25
    elif competition.get("status") == "partial":
        score += 12
    if review.get("status") == "present":
        score += 20
    if supply.get("status") == "present":
        score += 20
    if risk.get("source") == "real" or risk.get("risk_gate") == "PASS":
        score += 10
    return max(0, min(100, score))


def _direction_confidence(evidence_strength: int, supply: dict, risk: dict) -> float:
    confidence = evidence_strength / 100
    if supply.get("status") != "present":
        confidence -= 0.08
    if risk.get("source") in {"mock", "missing"}:
        confidence -= 0.08
    return round(max(0.1, min(0.95, confidence)), 2)


def _source_mix(item: dict, competition: dict, record: dict, review: dict, supply: dict, risk: dict) -> dict:
    return {
        "traffic": "real" if item.get("source") == "real_traffic_keywords" else item.get("source"),
        "competition": "real" if competition.get("status") == "present" and record.get("competitors") else competition.get("status"),
        "reviews": "real" if review.get("status") == "present" else "missing",
        "supply_chain": "real" if supply.get("status") == "present" else "missing",
        "risk": "real" if risk.get("source") == "real" else risk.get("source") or "missing",
    }


def _demand_signal(item: dict) -> dict:
    return {
        "keyword": item.get("keyword"),
        "source": item.get("source"),
        "score": item.get("score"),
        "search_volume": item.get("search_volume"),
        "click_share": item.get("click_share"),
        "conversion_share": item.get("conversion_share"),
    }


def _competition_signal(competition: dict) -> dict:
    market = competition.get("market_capacity") or {}
    return {
        "status": competition.get("status"),
        "entry_window": market.get("entry_window"),
        "review_barrier": competition.get("review_barrier"),
        "low_review_ratio": competition.get("low_review_ratio"),
        "brand_hhi": competition.get("brand_hhi"),
    }


def _painpoint_signal(review: dict, painpoints: list[dict]) -> dict:
    return {
        "status": review.get("status"),
        "sentiment_risk": review.get("sentiment_risk"),
        "score_adjustment": review.get("score_adjustment", 0),
        "top_terms": painpoints[:5],
    }


def _risk_notes(risk: dict) -> list[str]:
    notes = []
    if risk.get("risk_gate") in {"NEEDS_REVIEW", "HIGH_RISK", "BLOCKED"}:
        notes.append(f"风险门禁 {risk.get('risk_gate')}，先复核再推进")
    if risk.get("source") in {"mock", "missing"}:
        notes.append("当前风险为快检/估算，不能作为放行依据")
    return notes[:3]


def _validation_actions(item: dict, competition: dict, review: dict, supply: dict, risk: dict) -> list[str]:
    actions = []
    if item.get("source") == "real_traffic_keywords":
        actions.append("用该真实流量词建小预算广告或关键词追踪，验证点击与转化")
    else:
        actions.append("导入真实流量词 CSV，验证该方向需求")
    if competition.get("status") != "present":
        actions.append("导入 Amazon Top 10/20 竞品 CSV，确认价格带、评论门槛和品牌集中度")
    if review.get("status") != "present":
        actions.append("导入竞品评论 CSV，提取差评痛点和改款优先级")
    if supply.get("status") != "present":
        actions.append("采集并联系 3 个 1688 供应商，确认 MOQ、阶梯价和样品")
    if risk.get("source") in {"mock", "missing"} or risk.get("risk_gate") in {"NEEDS_REVIEW", "HIGH_RISK", "BLOCKED"}:
        actions.append("执行外观专利/商标/合规复核，未确认前不下大货")
    actions.append("做 1 个样品验收表，把差异化卖点转成可测规格")
    return list(dict.fromkeys(actions))[:6]


def _pass_criteria(item: dict, review_barrier: dict, supply: dict, risk: dict) -> list[str]:
    criteria = []
    if item.get("search_volume"):
        criteria.append("目标词搜索量/点击份额可复查，且不是单一品牌词流量")
    criteria.append("Top 10 中至少存在低评论或非垄断竞品切入口")
    if review_barrier.get("median"):
        criteria.append(f"首批上架目标评论门槛低于中位数 {review_barrier.get('median')}")
    if supply.get("profit_margin_pct") is not None:
        criteria.append(f"样品报价下净利率保持 {supply['profit_margin_pct']:.0f}% 附近或更高")
    criteria.append("风险扫描无 BLOCKED，外观和商标命中仅为可解释低风险")
    return criteria[:5]


def _recommendation(evidence_strength: int, supply: dict, risk: dict) -> str:
    if risk.get("risk_gate") == "BLOCKED":
        return "REJECT"
    if evidence_strength >= 75 and supply.get("status") == "present" and risk.get("source") not in {"mock", "missing"}:
        return "TEST_SAMPLE"
    if evidence_strength >= 55:
        return "WATCH_VALIDATE"
    return "NEEDS_DATA"


def _price_band_from_competitors(competitors: list[dict]) -> dict:
    prices = sorted([_safe_float(item.get("price"), 0) for item in competitors if _safe_float(item.get("price"), 0) > 0])
    if not prices:
        return {}
    return {"min": prices[0], "max": prices[-1], "median": prices[len(prices) // 2]}


def _traffic_score(raw: dict) -> float:
    volume = _safe_float(raw.get("search_volume"), 0) or 0
    click = _safe_float(raw.get("click_share"), 0) or 0
    conversion = _safe_float(raw.get("conversion_share"), 0) or 0
    score = min(60, volume / 300) + min(25, (click + conversion) * 80)
    return min(100, score)


def _direction_name(keyword: str, index: int) -> str:
    words = " ".join(keyword.split()[:4]).title()
    return f"{words or 'Product'} 方向 {index}"


def _norm(value: Any) -> str:
    return " ".join(str(value or "").strip().lower().split())


def _safe_float(value: Any, default: Optional[float]) -> Optional[float]:
    try:
        parsed = float(value)
        if parsed == parsed:
            return parsed
    except (TypeError, ValueError):
        pass
    return default
