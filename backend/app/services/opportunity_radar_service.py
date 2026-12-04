"""选品雷达聚合服务。

首页市场探索用它把关键词、供应链、利润、风险和产品方向建议合成一个
可执行的选品摘要。AI 只能解释证据，不能覆盖硬性门禁。
"""
import asyncio
import math
from typing import Any, Optional

from app.schemas.evidence import SourceType, field_evidence
from app.services.ai_product_advisor import build_ai_product_brief
from app.services.competition_insight_service import build_market_capacity_card, build_reverse_keywords
from app.services.competitor_evidence_store import load_competitor_evidence
from app.services.evidence_service import compact_evidence_record, load_evidence_records, summarize_evidence_records
from app.services.external_market_sources import build_market_source_readiness, fetch_first_wave_market_signals, first_wave_source_labels
from app.services.keyword_opportunity_service import build_keyword_opportunity_matrix
from app.services.opportunity_input_builder import score_canonical_opportunity
from app.services.product_direction_recommender import build_evidence_fused_directions
from app.services.risk_service import quick_risk_assess
from app.services.supply_chain_v2 import SupplyChainServiceV2, supplier_search_source


SUPPLY_CHAIN_TIMEOUT_SECONDS = 6


async def build_opportunity_radar(
    *,
    keyword: str,
    category: str = "general",
    target_market: str = "US",
    target_price: Optional[float] = None,
    include_ai: bool = True,
) -> dict:
    """生成首页选品雷达。

    输出原则：
    - 不把缺失数据当 0 分悄悄吞掉，而是进入 missing_data。
    - 风险 BLOCKED、利润过低、无供应商等硬规则优先于 AI 建议。
    - 供应链慢或失败时不阻塞整页，标记为待补数据。
    """
    keyword = (keyword or "").strip().lower()
    category = (category or "general").strip() or "general"
    target_market = (target_market or "US").strip().upper() or "US"
    price = _safe_float(target_price, None)
    if price is not None and price <= 0:
        price = None

    competitor_evidence, evidence_records, external_signals = await asyncio.gather(
        load_competitor_evidence(keyword, platform="amazon", marketplace=target_market),
        load_evidence_records("keyword", keyword, platform="amazon", marketplace=target_market, limit=30),
        fetch_first_wave_market_signals(keyword),
    )
    competition_evidence = _build_competition_evidence(keyword, competitor_evidence)
    keyword_signal = _build_keyword_signal(
        keyword, competitor_evidence, external_signals,
        competition_intensity=competition_evidence.get("competition_intensity"),
    )
    review_signal = _build_review_signal(evidence_records)
    supply_task = asyncio.create_task(_safe_supply_estimate(keyword, category, price if target_market == "US" else None))
    risk_task = asyncio.create_task(_safe_risk_assess(keyword, category, target_market))
    supply_result, risk_result = await asyncio.gather(supply_task, risk_task)

    final_opportunity = _final_opportunity(keyword_signal, competition_evidence, supply_result, risk_result, category)
    final_opportunity = _apply_review_signal_to_final(final_opportunity, review_signal)
    missing_data = _missing_data(keyword_signal, competition_evidence, supply_result, risk_result, final_opportunity)
    product_directions = build_evidence_fused_directions(
        keyword=keyword,
        category=category,
        target_price=price,
        keyword_signal=keyword_signal,
        competition_evidence=competition_evidence,
        competitor_record=competitor_evidence or {},
        review_signal=review_signal,
        supply_result=supply_result,
        risk_result=risk_result,
        limit=4,
    )
    ai_recommendation = await _ai_recommendation(
        keyword=keyword,
        category=category,
        supply_result=supply_result,
        final_opportunity=final_opportunity,
        include_ai=include_ai,
    )
    evidence_quality = _radar_evidence_quality(
        keyword_signal=keyword_signal,
        competition=competition_evidence,
        review_signal=review_signal,
        supply=supply_result,
        risk=risk_result,
        external_signals=external_signals,
        ai=ai_recommendation,
        final=final_opportunity,
    )

    return {
        "keyword": keyword,
        "category": category,
        "target_market": target_market,
        "target_price": price,
        "market_exploration": _market_exploration_summary(keyword_signal, competition_evidence, evidence_records, external_signals),
        "source_readiness": build_market_source_readiness(),
        "external_market_signals": external_signals,
        "summary_decision": _summary_decision(final_opportunity, risk_result, missing_data),
        "final_opportunity": final_opportunity,
        "score_breakdown": final_opportunity.get("score_breakdown", {}),
        "keyword_signal": keyword_signal,
        "competition_evidence": competition_evidence,
        "review_signal": review_signal,
        "supply_chain": _compact_supply(supply_result),
        "risk": _compact_risk(risk_result),
        "product_directions": product_directions,
        "evidence_status": _evidence_status(keyword_signal, competition_evidence, supply_result, risk_result, ai_recommendation, external_signals),
        "evidence_quality": evidence_quality,
        "evidence_used": _evidence_used(
            evidence_records=evidence_records,
            keyword_signal=keyword_signal,
            competition=competition_evidence,
            supply=supply_result,
            risk=risk_result,
            external_signals=external_signals,
            ai=ai_recommendation,
        ),
        "missing_data": missing_data,
        "next_actions": _next_actions(final_opportunity, missing_data, risk_result, supply_result),
        "ai_recommendation": ai_recommendation,
        "data_source": _resolve_source(keyword_signal, supply_result, risk_result, ai_recommendation),
    }


def _market_exploration_summary(keyword_signal: dict, competition: dict, evidence_records: list[dict], external_signals: dict) -> dict:
    """Compact exploration view that explains how signals become opportunity cards."""
    matrix = keyword_signal.get("opportunity_matrix") or {}
    items = matrix.get("items") or []
    source_labels = first_wave_source_labels()
    real_record_count = sum(
        1
        for record in evidence_records
        if record.get("source_type") == "OBSERVED" and record.get("is_scoring_eligible")
    )
    return {
        "headline": "当前站点已有可查证的市场信号" if real_record_count or competition.get("status") != "missing" else "当前站点市场证据待补充",
        "summary": (
            f"已整理 {len(items)} 条当前站点的关键词线索，"
            "缺失的搜索量和竞争指标等待导入。"
        ),
        "first_wave_sources": source_labels,
        "signals": [
            {
                "key": "demand",
                "label": "需求",
                "status": keyword_signal.get("source"),
                "value": keyword_signal.get("search_volume"),
                "detail": "来自当前站点、同关键词的流量词证据。",
            },
            {
                "key": "competition",
                "label": "竞争",
                "status": competition.get("status"),
                "value": competition.get("competition_intensity"),
                "detail": competition.get("summary"),
            },
            {
                "key": "long_tail",
                "label": "长尾方向",
                "status": matrix.get("data_source"),
                "value": len(items),
                "detail": matrix.get("summary"),
            },
            {
                "key": "external_market",
                "label": "外部热度",
                "status": external_signals.get("status"),
                "value": external_signals.get("community_heat"),
                "detail": external_signals.get("summary"),
            },
        ],
        "external_signals": external_signals,
        "candidate_keywords": [
            {
                "keyword": item.get("keyword"),
                "score": item.get("opportunity_score"),
                "priority": item.get("priority"),
                "next_action": item.get("next_action"),
            }
            for item in items[:5]
        ],
    }


def _build_keyword_signal(
    keyword: str,
    competitor_evidence: Optional[dict] = None,
    external_signals: Optional[dict] = None,
    *,
    competition_intensity: Optional[float] = None,
) -> dict:
    evidence = competitor_evidence or {}
    traffic_keywords = evidence.get("traffic_keywords") or []
    exact_traffic = _best_matching_traffic_keyword(keyword, traffic_keywords)
    traffic = exact_traffic or {}
    search_volume = _observed_search_volume(traffic)
    cpc = _safe_float(traffic.get("cpc"), None)
    if cpc is not None and cpc < 0:
        cpc = None

    matrix = build_keyword_opportunity_matrix(
        keyword=keyword, search_volume=search_volume, competition_index=competition_intensity,
        cpc=cpc, related_keywords=_traffic_related_keywords(traffic_keywords),
        competitor_evidence=competitor_evidence, limit=8, observed_only=True,
    )
    top_item = (matrix.get("items") or [{}])[0]
    demand_strength = _demand_strength(search_volume) if search_volume is not None else None
    demand_evidence_id = evidence.get("traffic_evidence_id")
    return {
        "source": "real" if search_volume is not None and demand_evidence_id else "missing",
        "external_market_source": (external_signals or {}).get("source"),
        "external_market_status": (external_signals or {}).get("status"),
        "external_market_heat": _safe_float((external_signals or {}).get("community_heat"), None),
        "traffic_keyword_source": "real_traffic" if exact_traffic else None,
        "traffic_keyword": exact_traffic,
        "traffic_captured_at": evidence.get("traffic_captured_at"),
        "search_volume": search_volume,
        "competition_index": competition_intensity,
        "cpc": cpc,
        "field_evidence": {
            "search_volume": field_evidence(
                search_volume, SourceType.OBSERVED, confidence=0.85, eligible=bool(demand_evidence_id), evidence_id=demand_evidence_id,
                missing_reason="SEARCH_VOLUME_MISSING" if search_volume is None else None,
            ),
            "cpc": field_evidence(
                cpc, SourceType.OBSERVED, confidence=0.85, eligible=bool(demand_evidence_id), evidence_id=demand_evidence_id,
                missing_reason="CPC_MISSING" if cpc is None else None,
            ),
            "competition_index": field_evidence(
                competition_intensity, SourceType.DERIVED, confidence=0.85,
                eligible=bool(evidence.get("competition_evidence_id")), evidence_id=evidence.get("competition_evidence_id"),
                missing_reason="COMPETITION_EVIDENCE_MISSING" if competition_intensity is None else None,
            ),
        },
        "opportunity_matrix": matrix,
        "demand_strength": demand_strength,
        "competition_intensity": competition_intensity,
        "top_keyword": top_item.get("keyword") or keyword,
        "top_keyword_score": top_item.get("opportunity_score"),
    }


def _build_competition_evidence(keyword: str, record: Optional[dict]) -> dict:
    if not record:
        return {
            "status": "missing",
            "source": "missing",
            "competition_intensity": None,
            "review_barrier": {"median": None, "level": "UNKNOWN"},
            "summary": "未导入真实竞品 CSV，竞争强度和评论门槛仍为估算。",
        }
    market = build_market_capacity_card(record, keyword)
    reverse = build_reverse_keywords(record, keyword, limit=8)
    report = record.get("report") or {}
    has_competitors = market.get("status") == "present"
    competition_intensity = _competition_intensity_from_report(report, market) if has_competitors else None
    return {
        "status": "present" if market.get("status") == "present" else "partial",
        "source": "real_competitor_csv" if market.get("status") == "present" else "real_traffic_only",
        "saved_at": record.get("competition_captured_at"),
        "evidence_id": record.get("competition_evidence_id"),
        "competition_intensity": competition_intensity,
        "report": report if has_competitors else {},
        "market_capacity": market,
        "reverse_keywords": reverse,
        "review_barrier": market.get("review_barrier") or {"median": None, "level": "UNKNOWN"},
        "low_review_ratio": report.get("low_review_ratio"),
        "top3_review_share": report.get("top3_review_share"),
        "brand_hhi": report.get("brand_hhi"),
        "summary": market.get("summary") or reverse.get("summary"),
    }


def _build_review_signal(evidence_records: list[dict]) -> dict:
    review_records = [
        record for record in evidence_records
        if (
            record.get("is_scoring_eligible")
            or (
                record.get("is_scoring_eligible") is None
                and str(record.get("source_type") or "").lower() in {"real_csv", "real_api", "real_scraper", "manual", "observed"}
            )
        )
        and (
            "review_signals" in (record.get("tags") or [])
            or (record.get("normalized_payload") or {}).get("evidence_type") == "review_signals"
        )
    ]
    if not review_records:
        return {
            "status": "missing",
            "source": "missing",
            "score_adjustment": 0,
            "sentiment_risk": "UNKNOWN",
            "summary": "未导入评论证据，差异化痛点仍待验证。",
            "reason_codes": ["NO_REVIEW_SIGNAL"],
            "top_negative_terms": [],
        }
    record = review_records[0]
    payload = record.get("normalized_payload") or {}
    review_count = int(_safe_float(payload.get("review_count"), 0) or 0)
    negative_pct = _safe_float(payload.get("negative_pct"), 0) or 0
    average_rating = _safe_float(payload.get("average_rating"), 0) or 0
    sentiment_risk = str(payload.get("sentiment_risk") or "UNKNOWN").upper()
    terms = payload.get("top_negative_terms") or []

    adjustment = 0
    reason_codes: list[str] = []
    if 12 <= negative_pct < 35 and terms:
        adjustment += 4
        reason_codes.append("REVIEW_PAINPOINT_DIFFERENTIATION")
    if len(terms) >= 3:
        adjustment += 2
        reason_codes.append("NEGATIVE_TERM_CLUSTER")
    if negative_pct >= 35:
        adjustment -= 8
        reason_codes.append("REVIEW_SENTIMENT_RISK_HIGH")
    if average_rating and average_rating < 3.8:
        adjustment -= 5
        reason_codes.append("LOW_AVERAGE_REVIEW_RATING")
    if review_count < 10:
        reason_codes.append("LOW_REVIEW_SAMPLE_SIZE")

    adjustment = max(-12, min(6, adjustment))
    return {
        "status": "present",
        "source": record.get("source") or "review_csv",
        "record_id": record.get("record_id"),
        "confidence": record.get("confidence", 0),
        "freshness": record.get("freshness"),
        "review_count": review_count,
        "average_rating": average_rating,
        "negative_pct": negative_pct,
        "sentiment_risk": sentiment_risk,
        "top_negative_terms": terms[:8],
        "score_adjustment": adjustment,
        "reason_codes": reason_codes or ["WEAK_REVIEW_SIGNAL"],
        "summary": payload.get("summary") or f"评论 {review_count} 条，负面 {negative_pct}%，情绪风险 {sentiment_risk}。",
    }


async def _safe_supply_estimate(keyword: str, category: str, target_price: Optional[float]) -> dict:
    try:
        service = SupplyChainServiceV2()
        result = await asyncio.wait_for(
            service.full_estimate(keyword, category, target_price),
            timeout=SUPPLY_CHAIN_TIMEOUT_SECONDS,
        )
        supplier_search = result.get("supplier_search") or {}
        source = supplier_search_source(supplier_search)
        if source not in {"1688", "1688_snapshot"}:
            error = {
                "mock": "SIMULATED_SUPPLY_EXCLUDED",
                "low_quality": "SUPPLY_QUALITY_GATE_FAILED",
            }.get(source, "SUPPLY_DATA_MISSING")
            return {"status": "missing", "source": "simulated" if source == "mock" else source,
                    "data": {}, "error": error}
        return {"status": "present", "source": "real", "data": result, "error": None}
    except asyncio.TimeoutError:
        return {"status": "missing", "source": "missing", "data": {}, "error": "SUPPLY_CHAIN_TIMEOUT"}
    except Exception as exc:
        return {"status": "missing", "source": "missing", "data": {}, "error": f"SUPPLY_CHAIN_FAILED:{type(exc).__name__}"}


async def _safe_risk_assess(keyword: str, category: str, target_market: str) -> dict:
    try:
        report = quick_risk_assess(
            title=keyword,
            category=category,
            target_market=target_market,
            patent_search_performed=False,
        )
        return {
            "status": "present",
            "source": "inferred",
            "source_type": "INFERRED",
            "risk_score": report.risk_score,
            "risk_level": report.risk_level,
            "risk_gate": report.risk_gate,
            "is_blocked": report.is_blocked,
            "summary": report.summary,
            "warning_flags": report.warning_flags,
            "action_items": report.action_items,
            "confidence": report.confidence,
            "category_context": report.category_context,
        }
    except Exception as exc:
        return {"status": "missing", "source": "missing", "error": f"RISK_FAILED:{type(exc).__name__}"}


def _final_opportunity(keyword_signal: dict, competition_evidence: dict, supply_result: dict, risk_result: dict, category: str = "") -> dict:
    supply_data = supply_result.get("data") or {}
    selected = supply_data.get("selected_supplier") or {}
    cost_point = (supply_data.get("field_evidence") or {}).get("cost_breakdown") or {}
    cost = cost_point.get("value") or {} if cost_point.get("is_scoring_eligible") else {}
    supplier_search = supply_data.get("supplier_search") or {}
    suppliers = supplier_search.get("results") or supplier_search.get("suppliers") or []
    quality_gate = supplier_search.get("quality_gate") or {}

    supply_status = "unknown"
    if supply_result.get("status") == "present":
        supply_status = "available" if suppliers and bool(quality_gate.get("passed", True)) else "unavailable"

    # v5.2: 解析类目标签，供评分修正使用
    from app.services.category_profile_service import _get_tags
    cat_tags = _get_tags(category, keyword_signal.get("keyword", ""))
    demand_point = (keyword_signal.get("field_evidence") or {}).get("search_volume") or {}
    has_observed_demand = bool(demand_point.get("is_scoring_eligible"))
    competition_point = (keyword_signal.get("field_evidence") or {}).get("competition_index") or {}
    has_observed_competition = bool(competition_point.get("is_scoring_eligible"))

    return score_canonical_opportunity(
        demand_strength=keyword_signal.get("demand_strength") if has_observed_demand else None,
        competition_intensity=competition_evidence.get("competition_intensity") if has_observed_competition else None,
        profit_margin_pct=_safe_float(cost.get("profit_margin_pct"), None),
        risk_level=risk_result.get("risk_level", "UNKNOWN"),
        supply_chain_quality=_safe_float(selected.get("quality_score"), None),
        supply_chain_confidence=_safe_float(selected.get("effective_confidence"), None),
        supply_chain_status=supply_status,
        excluded_supplier_count=len([s for s in supply_data.get("supplier_scoring") or [] if s.get("excluded_reason")]),
        category=category,
        category_tags=cat_tags,
        source_context={
            "demand_strength": {
                "source": keyword_signal.get("source"),
                "confidence": 0.85 if has_observed_demand else 0,
                "missing_reason": "缺少真实搜索量、ABA 或流量词证据" if not has_observed_demand else None,
            },
            "competition_intensity": {
                "source": competition_evidence.get("source") if has_observed_competition else "unknown",
                "confidence": 0.85 if competition_evidence.get("status") == "present" else 0.55 if competition_evidence.get("status") == "partial" else 0,
                "missing_reason": "缺少真实竞品结构证据" if not has_observed_competition else None,
            },
            "profit_margin_pct": {
                "source": "unknown", "confidence": 0,
                "missing_reason": "正式利润需用已确认报价和费用重新测算",
            },
            "risk_level": {"source": risk_result.get("source"), "confidence": risk_result.get("confidence", 0.35)},
            "supply_chain_quality": {"source": supply_result.get("source"), "confidence": selected.get("effective_confidence", 0)},
            "supply_chain_confidence": {"source": supply_result.get("source"), "confidence": selected.get("effective_confidence", 0)},
            "supplier_availability": {"source": supply_result.get("source"), "confidence": selected.get("effective_confidence", 0)},
        },
    )


def _apply_review_signal_to_final(final: dict, review_signal: dict) -> dict:
    if review_signal.get("status") != "present":
        return final
    result = dict(final)
    adjustment = int(_safe_float(review_signal.get("score_adjustment"), 0) or 0)
    if adjustment:
        result["opportunity_score"] = max(0, min(100, int(result.get("opportunity_score") or 0) + adjustment))
        breakdown = dict(result.get("score_breakdown") or {})
        breakdown["review_signal"] = adjustment
        result["score_breakdown"] = breakdown
    reason_codes = list(result.get("reason_codes") or [])
    for code in review_signal.get("reason_codes") or []:
        if code not in reason_codes:
            reason_codes.append(code)
    result["reason_codes"] = reason_codes
    result["review_signal"] = {
        "score_adjustment": adjustment,
        "sentiment_risk": review_signal.get("sentiment_risk"),
        "summary": review_signal.get("summary"),
    }
    if review_signal.get("sentiment_risk") == "HIGH" and result.get("decision") in {"BUY", "STRONG_BUY"}:
        result["decision"] = "WATCH"
        result.setdefault("decision_caps", []).append("评论情绪风险 HIGH，最高只能 WATCH")
        result["summary"] = "评论负面风险偏高，需验证是否为品类共性售后问题。"
    return result


def _product_directions(
    *,
    keyword: str,
    category: str,
    target_price: float,
    keyword_signal: dict,
    competition_evidence: dict,
    review_signal: dict,
    supply_result: dict,
    risk_result: dict,
) -> list[dict]:
    matrix_items = (keyword_signal.get("opportunity_matrix") or {}).get("items") or []
    supply_data = supply_result.get("data") or {}
    selected = supply_data.get("selected_supplier") or {}
    cost = supply_data.get("cost_breakdown") or {}
    purchase_rmb = _safe_float(selected.get("price_rmb"), None)
    profit_margin = _safe_float(cost.get("profit_margin_pct"), None)
    directions = []
    for index, item in enumerate(matrix_items[:4], start=1):
        kw = item.get("keyword") or keyword
        long_tail = (item.get("score_breakdown") or {}).get("long_tail", 50)
        directions.append({
            "name": _direction_name(kw, index),
            "keyword": kw,
            "category": category,
            "target_price": round(target_price * (1 + (index - 2) * 0.08), 2),
            "estimated_purchase_rmb": purchase_rmb,
            "profit_margin_pct": profit_margin,
            "positioning": _positioning(kw, long_tail),
            "differentiation": _differentiation(kw, review_signal),
            "avoid_shapes_or_claims": _avoidance_notes(risk_result),
            "evidence": _direction_evidence(item, competition_evidence, review_signal, supply_result, risk_result),
            "validation_actions": [
                "导入 Amazon Top 10 竞品 CSV，确认评论门槛和价格带",
                "联系 3 个 1688 供应商索样并确认 MOQ/阶梯价",
                "执行风险扫描，外观/商标/合规未确认前不放行",
            ],
            "recommendation": _direction_recommendation(item, supply_result, risk_result, profit_margin),
        })
    return directions


async def _ai_recommendation(
    *,
    keyword: str,
    category: str,
    supply_result: dict,
    final_opportunity: dict,
    include_ai: bool,
) -> dict:
    if not include_ai:
        return {"enabled": False, "source": "disabled", "data": None}
    try:
        supply_data = supply_result.get("data") or {}
        brief = await build_ai_product_brief({
            "mode": "full_chain",
            "keyword": keyword,
            "category": category,
            "supplier_search": supply_data.get("supplier_search") or {},
            "selected_supplier": supply_data.get("selected_supplier") or {},
            "supplier_scoring": supply_data.get("supplier_scoring") or [],
            "cost_breakdown": supply_data.get("cost_breakdown") or {},
            "final_opportunity": final_opportunity,
        }, mode="full_chain")
        return {
            "enabled": True,
            "source": brief.get("source"),
            "model": brief.get("model"),
            "confidence": brief.get("confidence"),
            "cache_hit": brief.get("cache_hit", False),
            "data": brief.get("data"),
        }
    except Exception as exc:
        return {"enabled": True, "source": "fallback", "error": f"AI_ADVISOR_FAILED:{type(exc).__name__}", "data": None}


def _summary_decision(final: dict, risk: dict, missing: list[str]) -> dict:
    decision = final.get("decision", "WATCH")
    if risk.get("risk_gate") == "BLOCKED" or risk.get("is_blocked"):
        decision = "BLOCKED"
    elif missing and decision != "REJECT":
        decision = "INSUFFICIENT_DATA"
    labels = {
        "STRONG_BUY": "可以打样",
        "BUY": "继续验证",
        "WATCH": "观察",
        "REJECT": "放弃",
        "BLOCKED": "已阻断",
        "INSUFFICIENT_DATA": "待补数据",
    }
    return {
        "decision": decision,
        "label": labels.get(decision, decision),
        "headline": _headline(decision, final, missing),
        "confidence": final.get("confidence", 0),
    }


def _headline(decision: str, final: dict, missing: list[str]) -> str:
    if decision in {"REJECT", "BLOCKED"}:
        return "当前存在阻断或商业可行性不足，不建议推进。"
    if decision == "INSUFFICIENT_DATA":
        return f"核心证据不足，需先补齐 {missing[0]} 等数据，暂不输出正式推荐。" if missing else "核心证据不足，暂不输出正式推荐。"
    if decision in {"STRONG_BUY", "BUY"}:
        return "当前证据支持进入小批量验证，仍需完成风险与样品复核。"
    return "机会尚未充分成立，建议按验证清单继续补数据。"


def _missing_data(keyword_signal: dict, competition: dict, supply: dict, risk: dict, final: dict) -> list[str]:
    missing = []
    if keyword_signal.get("source") != "real":
        missing.append("真实搜索量/ABA/关键词转化率")
    if competition.get("status") == "missing":
        missing.append("真实竞品 CSV 竞争结构")
    elif competition.get("status") == "partial":
        missing.append("竞品价格/评论/品牌结构字段")
    if supply.get("status") != "present":
        missing.append("1688 供应链实时估价")
    else:
        supplier_search = ((supply.get("data") or {}).get("supplier_search") or {})
        if not (supplier_search.get("results") or supplier_search.get("suppliers")):
            missing.append("可用供应商")
    if not (((supply.get("data") or {}).get("field_evidence") or {}).get("cost_breakdown") or {}).get("is_scoring_eligible"):
        missing.append("基于已确认报价和费用的正式利润")
    if risk.get("status") != "present" or risk.get("risk_gate") == "NEEDS_REVIEW":
        missing.append("正式专利/商标/合规复核")
    if final.get("confidence", 0) < 0.6:
        missing.append("综合评分置信度不足")
    return _dedupe(missing)


def _next_actions(final: dict, missing: list[str], risk: dict, supply: dict) -> list[str]:
    actions = []
    if "真实搜索量/ABA/关键词转化率" in missing:
        actions.append("导入真实竞品 CSV 或接入关键词 API，验证需求与竞争强度")
    if "1688 供应链实时估价" in missing or supply.get("status") != "present":
        actions.append("进入供应链页采集 1688，并确认至少 3 个有效供应商")
    if risk.get("risk_gate") in {"NEEDS_REVIEW", "HIGH_RISK", "BLOCKED"} or "正式专利/商标/合规复核" in missing:
        actions.append("执行风险扫描，外观专利/商标/认证未确认前不得放行")
    if final.get("decision") in {"BUY", "STRONG_BUY"}:
        actions.append("联系 Top 3 供应商索样，记录样品成本、交期和认证文件")
    actions.append("把候选加入关注列表，连续记录价格、评论、BSR 变化")
    return _dedupe(actions)[:6]


def _compact_supply(result: dict) -> dict:
    data = result.get("data") or {}
    selected = data.get("selected_supplier") or {}
    supplier_search = data.get("supplier_search") or {}
    cost = data.get("cost_breakdown")
    return {
        "status": result.get("status"),
        "source": result.get("source"),
        "error": result.get("error"),
        "supplier_total": supplier_search.get("total_results"),
        "result_count": supplier_search.get("result_count"),
        "quality_score": selected.get("quality_score"),
        "selected_supplier": selected or None,
        "cost_breakdown": cost,
        "field_evidence": data.get("field_evidence") or {
            "cost_breakdown": field_evidence(None, SourceType.UNKNOWN, missing_reason="NO_ELIGIBLE_SUPPLY_QUOTE"),
        },
        "quality_gate": supplier_search.get("quality_gate"),
        "crawl_status": supplier_search.get("crawl_status"),
    }


def _compact_risk(risk: dict) -> dict:
    return {
        "status": risk.get("status"),
        "source": risk.get("source"),
        "risk_score": risk.get("risk_score"),
        "risk_level": risk.get("risk_level"),
        "risk_gate": risk.get("risk_gate"),
        "is_blocked": risk.get("is_blocked"),
        "summary": risk.get("summary"),
        "warning_flags": risk.get("warning_flags", []),
        "action_items": risk.get("action_items", []),
        "category_context": risk.get("category_context", {}),
        "error": risk.get("error"),
    }


def _evidence_status(keyword_signal: dict, competition: dict, supply: dict, risk: dict, ai: dict, external_signals: dict) -> dict:
    return {
        "keyword": _status(keyword_signal.get("source"), "关键词矩阵"),
        "external_market": _status("real" if external_signals.get("status") == "present" else "missing", "第一批外部源"),
        "competition": _status(competition.get("source"), "真实竞品导入"),
        "supply_chain": _status(supply.get("source"), "供应链"),
        "risk": _status(risk.get("source"), "风险扫描"),
        "ai": _status(ai.get("source"), "AI 建议") if ai.get("enabled") else {"status": "disabled", "label": "AI 建议"},
    }


def _evidence_used(
    *,
    evidence_records: list[dict],
    keyword_signal: dict,
    competition: dict,
    supply: dict,
    risk: dict,
    external_signals: dict,
    ai: dict,
) -> dict:
    compact_records = [compact_evidence_record(record) for record in evidence_records[:20]]
    hub_summary = summarize_evidence_records(evidence_records)
    runtime_sources = [
        {
            "component": "keyword_signal",
            "source": keyword_signal.get("source"),
            "confidence": 0.85 if keyword_signal.get("source") == "real" else 0.45,
            "summary": f"搜索量 {keyword_signal.get('search_volume')}，竞争指数 {keyword_signal.get('competition_index')}",
        },
        {
            "component": "competition",
            "source": competition.get("source"),
            "confidence": 0.85 if competition.get("source") == "real_competitor_csv" else 0.55 if competition.get("source") == "real_traffic_only" else 0.0,
            "summary": competition.get("summary"),
        },
        {
            "component": "supply_chain",
            "source": supply.get("source"),
            "confidence": _safe_float((((supply.get("data") or {}).get("selected_supplier") or {}).get("effective_confidence")), 0),
            "summary": _supply_evidence_summary(supply),
        },
        {
            "component": "risk",
            "source": risk.get("source"),
            "confidence": _safe_float(risk.get("confidence"), 0.0),
            "summary": risk.get("summary") or risk.get("error"),
        },
    ]
    runtime_sources.append({
        "component": "external_market",
        "source": ",".join(external_signals.get("ready_sources_used") or []) or external_signals.get("source"),
        "confidence": 0.7 if external_signals.get("status") == "present" else 0.0,
        "summary": external_signals.get("summary") or external_signals.get("missing_reason"),
    })
    if ai.get("enabled"):
        runtime_sources.append({
            "component": "ai_recommendation",
            "source": ai.get("source"),
            "confidence": _safe_float(ai.get("confidence"), 0.0),
            "summary": ((ai.get("data") or {}).get("headline") if isinstance(ai.get("data"), dict) else None) or ai.get("error"),
        })
    missing_evidence = []
    if not any("traffic_keywords" in (record.get("tags") or []) for record in evidence_records) and keyword_signal.get("source") != "real":
        missing_evidence.append("真实流量词/搜索量证据")
    if external_signals.get("status") != "present":
        missing_evidence.append("第一批外部市场信号")
    if not any("competition_structure" in (record.get("tags") or []) for record in evidence_records) and competition.get("status") == "missing":
        missing_evidence.append("真实竞品结构证据")
    if supply.get("status") != "present":
        missing_evidence.append("供应链采集证据")
    if risk.get("risk_gate") == "NEEDS_REVIEW" or risk.get("source") in {"mock", "missing"}:
        missing_evidence.append("真实专利/商标/合规证据")

    return {
        "hub_summary": hub_summary,
        "records": compact_records,
        "runtime_sources": runtime_sources,
        "missing_evidence": _dedupe(missing_evidence),
    }


def _radar_evidence_quality(
    *,
    keyword_signal: dict,
    competition: dict,
    review_signal: dict,
    supply: dict,
    risk: dict,
    external_signals: dict,
    ai: dict,
    final: dict,
) -> dict:
    dimensions = {
        "demand": {
            "label": "需求",
            "status": "real" if keyword_signal.get("source") == "real" else "missing",
            "source": keyword_signal.get("traffic_keyword_source") or keyword_signal.get("source"),
            "confidence": 0.85 if keyword_signal.get("source") == "real" else 0,
            "summary": f"搜索量 {keyword_signal.get('search_volume')}，竞争指数 {keyword_signal.get('competition_index')}",
            "score_impact": (final.get("score_breakdown") or {}).get("demand"),
        },
        "competition": {
            "label": "竞争",
            "status": "real" if competition.get("source") == "real_competitor_csv" else "partial" if competition.get("source") == "real_traffic_only" else "missing",
            "source": competition.get("source"),
            "confidence": 0.85 if competition.get("source") == "real_competitor_csv" else 0.55 if competition.get("source") == "real_traffic_only" else 0,
            "summary": competition.get("summary"),
            "score_impact": (final.get("score_breakdown") or {}).get("competition"),
        },
        "profit": {
            "label": "利润",
            "status": "estimated" if (supply.get("data") or {}).get("cost_breakdown") else "missing",
            "source": "supply_chain_v2.cost_breakdown" if (supply.get("data") or {}).get("cost_breakdown") else "missing",
            "confidence": _safe_float((((supply.get("data") or {}).get("selected_supplier") or {}).get("effective_confidence")), 0),
            "summary": _profit_evidence_summary(supply),
            "score_impact": (final.get("score_breakdown") or {}).get("profit"),
        },
        "supply_chain": {
            "label": "供应链",
            "status": "real" if supply.get("status") == "present" else "missing",
            "source": supply.get("source"),
            "confidence": _safe_float((((supply.get("data") or {}).get("selected_supplier") or {}).get("effective_confidence")), 0),
            "summary": _supply_evidence_summary(supply),
            "score_impact": (final.get("score_breakdown") or {}).get("supply_chain"),
        },
        "risk": {
            "label": "风险",
            "status": "real" if risk.get("source") == "real" else "estimated" if risk.get("status") == "present" else "missing",
            "source": risk.get("source"),
            "confidence": _safe_float(risk.get("confidence"), 0),
            "summary": risk.get("summary") or risk.get("error"),
            "score_impact": (final.get("score_breakdown") or {}).get("risk"),
        },
        "external_market": {
            "label": "外部市场",
            "status": "real" if external_signals.get("status") == "present" else "missing",
            "source": ",".join(external_signals.get("ready_sources_used") or []) or external_signals.get("source"),
            "confidence": 0.7 if external_signals.get("status") == "present" else 0,
            "summary": external_signals.get("summary") or external_signals.get("missing_reason"),
            "score_impact": None,
        },
    }
    if review_signal.get("status") == "present":
        dimensions["review_signal"] = {
            "label": "评论痛点",
            "status": "real",
            "source": review_signal.get("source"),
            "confidence": _safe_float(review_signal.get("confidence"), 0),
            "summary": review_signal.get("summary"),
            "score_impact": review_signal.get("score_adjustment"),
        }
    if ai.get("enabled"):
        dimensions["ai"] = {
            "label": "AI 解释",
            "status": "ai" if ai.get("source") == "ai" else ai.get("source") or "fallback",
            "source": ai.get("model") or ai.get("source"),
            "confidence": _safe_float(ai.get("confidence"), 0),
            "summary": ((ai.get("data") or {}).get("headline") if isinstance(ai.get("data"), dict) else None) or ai.get("error"),
            "score_impact": None,
        }

    required = ["demand", "competition", "profit", "supply_chain", "risk"]
    real_count = sum(1 for key in required if dimensions[key]["status"] == "real")
    estimated_count = sum(1 for key in required if dimensions[key]["status"] in {"estimated", "partial"})
    missing = [dimensions[key]["label"] for key in required if dimensions[key]["status"] == "missing"]
    coverage_score = round(real_count / len(required), 2)
    score_inputs = []
    for key, item in (final.get("input_sources") or {}).items():
        if not isinstance(item, dict):
            continue
        score_inputs.append({
            "key": key,
            "label": item.get("label") or key,
            "status": item.get("status"),
            "source": item.get("source"),
            "confidence": item.get("confidence", 0),
            "value": item.get("value"),
            "missing_reason": item.get("missing_reason"),
        })
    return {
        "coverage_score": coverage_score,
        "real_count": real_count,
        "estimated_count": estimated_count,
        "missing_count": len(missing),
        "missing_dimensions": missing,
        "dimensions": dimensions,
        "score_inputs": score_inputs,
        "decision_caps": final.get("decision_caps") or [],
        "summary": f"真实证据覆盖 {real_count}/{len(required)}，估算 {estimated_count} 项，缺失 {len(missing)} 项。",
    }


def _profit_evidence_summary(supply: dict) -> str:
    data = supply.get("data") or {}
    cost = data.get("cost_breakdown") or {}
    if not cost:
        return supply.get("error") or "利润待供应链报价和售价验证"
    return f"初筛利润率 {cost.get('profit_margin_pct', '—')}%，净利润 {cost.get('net_profit', '—')}"


def _supply_evidence_summary(supply: dict) -> str:
    data = supply.get("data") or {}
    supplier_search = data.get("supplier_search") or {}
    selected = data.get("selected_supplier") or {}
    if supply.get("status") != "present":
        return supply.get("error") or "供应链待采集"
    return f"供应商 {supplier_search.get('total_results', '—')} 个，选中 {selected.get('name') or '—'}，质量分 {selected.get('quality_score', '—')}"


def _status(source: str, label: str) -> dict:
    if source == "real":
        return {"status": "real", "label": label, "detail": "真实/本地持久化证据"}
    if source == "ai":
        return {"status": "ai", "label": label, "detail": "AI 辅助解释"}
    if source == "inferred":
        return {"status": "inferred", "label": label, "detail": "规则推断，置信度受限"}
    if source == "missing":
        return {"status": "missing", "label": label, "detail": "待补数据"}
    return {"status": source or "mock", "label": label, "detail": "估算/降级数据"}


def _resolve_source(keyword_signal: dict, supply: dict, risk: dict, ai: dict) -> str:
    sources = {keyword_signal.get("source"), supply.get("source"), risk.get("source"), ai.get("source")}
    if "real" in sources and ("ai" in sources or "inferred" in sources or "mock" in sources or "simulated" in sources or "missing" in sources):
        return "mixed"
    if "real" in sources:
        return "real"
    if "ai" in sources:
        return "ai"
    return "mock"


def _direction_name(keyword: str, index: int) -> str:
    words = " ".join((keyword or "").split()[:4])
    return f"{words.title()} 方向 {index}"


def _positioning(keyword: str, long_tail_score: float) -> str:
    if long_tail_score >= 70:
        return "长尾细分切入，适合先做小批量验证和精准 Listing。"
    return "主词需求更泛，必须靠差异化卖点和价格带验证。"


def _differentiation(keyword: str, review_signal: Optional[dict] = None) -> list[str]:
    notes = ["结构/材质做出可见差异", "包装、说明书和场景图重做，避免供应商通用图", "围绕差评痛点设计一个明确卖点"]
    review_priority = []
    if (review_signal or {}).get("status") == "present":
        terms = [
            str(item.get("term") or "")
            for item in (review_signal.get("top_negative_terms") or [])
            if isinstance(item, dict) and item.get("term")
        ]
        if terms:
            review_priority.append(f"优先围绕评论痛点改款：{', '.join(terms[:3])}")
        if review_signal.get("sentiment_risk") == "HIGH":
            review_priority.insert(0, "先验证差评是否为品类共性缺陷，避免进入高售后方向")
    if "portable" in keyword or "mini" in keyword:
        notes.insert(0, "突出便携尺寸、收纳和旅行场景")
    for item in reversed(review_priority):
        notes.insert(0, item)
    if "rechargeable" in keyword or "wireless" in keyword:
        notes.insert(0, "核对电池/充电安全认证并强化续航卖点")
    return notes[:4]


def _avoidance_notes(risk: dict) -> list[str]:
    notes = ["避免直接复刻头部竞品轮廓、开孔、按键和装饰纹理", "避免标题使用品牌词、认证词和未经验证的功效宣称"]
    if risk.get("risk_gate") in {"NEEDS_REVIEW", "HIGH_RISK", "BLOCKED"}:
        notes.insert(0, "风险未确认前不得上架或下单大货")
    return notes


def _direction_evidence(item: dict, competition: dict, review_signal: dict, supply: dict, risk: dict) -> list[str]:
    evidence = [
        f"关键词机会分 {item.get('opportunity_score', '—')}",
        f"竞争分 {(item.get('score_breakdown') or {}).get('competition', '—')}",
    ]
    if competition.get("status") in {"present", "partial"}:
        barrier = competition.get("review_barrier") or {}
        evidence.append(f"评论门槛 {barrier.get('level', 'UNKNOWN')} / 中位数 {barrier.get('median', '—')}")
    if supply.get("status") == "present":
        selected = ((supply.get("data") or {}).get("selected_supplier") or {})
        evidence.append(f"供应商质量分 {selected.get('quality_score', '—')}")
    else:
        evidence.append("供应链待采集")
    if review_signal.get("status") == "present":
        evidence.append(f"评论信号 {review_signal.get('sentiment_risk')} / 调整 {review_signal.get('score_adjustment', 0):+}")
    evidence.append(f"风险门禁 {risk.get('risk_gate', '待确认')}")
    return evidence


def _direction_recommendation(item: dict, supply: dict, risk: dict, profit_margin: Optional[float]) -> str:
    if risk.get("risk_gate") == "BLOCKED":
        return "REJECT"
    if supply.get("status") != "present":
        return "WATCH"
    if profit_margin is not None and profit_margin < 10:
        return "WATCH"
    if _safe_float(item.get("opportunity_score"), 0) >= 70:
        return "TEST_SAMPLE"
    return "WATCH"


def _demand_strength(volume: int) -> float:
    if volume <= 0:
        return 0
    return max(0, min(100, math.log10(volume + 1) / 5 * 100))


def _safe_float(value: Any, default: Any = 0.0):
    try:
        n = float(value)
        if math.isfinite(n):
            return n
    except (TypeError, ValueError):
        pass
    return default


def _observed_search_volume(item: dict) -> Optional[int]:
    value = _safe_float(item.get("search_volume"), None)
    return int(value) if value is not None and value >= 0 else None


def _best_matching_traffic_keyword(keyword: str, traffic_keywords: list[dict]) -> Optional[dict]:
    normalized = " ".join(keyword.split()).lower()
    matches = [
        item for item in traffic_keywords
        if " ".join(str(item.get("keyword") or "").lower().split()) == normalized
    ]
    return max(matches, key=lambda item: _safe_float(item.get("search_volume"), -1), default=None)


def _traffic_related_keywords(traffic_keywords: list[dict]) -> list[dict]:
    return [
        {
            "keyword": item["keyword"],
            "search_volume": _observed_search_volume(item),
            "cpc": _safe_float(item.get("cpc"), None),
        }
        for item in traffic_keywords[:12] if item.get("keyword")
    ]


def _competition_intensity_from_report(report: dict, market: dict) -> Optional[float]:
    if not report:
        return None
    hhi = _safe_float(report.get("brand_hhi"), None)
    top3 = _safe_float(report.get("top3_review_share"), None)
    low_review = _safe_float(report.get("low_review_ratio"), None)
    barrier = (market.get("review_barrier") or {}).get("level")
    barrier_score = {"LOW": 15, "MEDIUM": 35, "HIGH": 60, "VERY_HIGH": 80}.get(barrier)
    if None in (hhi, top3, low_review, barrier_score):
        return None
    intensity = min(100, hhi / 50) * 0.30 + min(100, top3 * 100) * 0.30 + max(0, 100 - low_review * 180) * 0.20 + barrier_score * 0.20
    return round(max(0, min(100, intensity)), 1)


def _dedupe(items: list[str]) -> list[str]:
    seen = set()
    result = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result
