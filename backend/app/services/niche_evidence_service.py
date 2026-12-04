"""机会发现证据聚合层。

把候选方向转换为统一机会评分可用的证据输入。这里不伪造真实数据：
拿不到真实竞品、供应链或风险证据时，只能使用低置信估算，并让统一评分继续降级。
"""
import asyncio
import math
from typing import Any, Optional

from app.services.competitor_evidence_store import load_competitor_evidence
from app.services.competition_service import CompetitionService
from app.services.evidence_service import load_evidence_records
from app.services.niche_ai_service import _competition_intensity, _demand_score
from app.services.opportunity_evidence_context import missing_evidence, present_evidence
from app.services.opportunity_input_builder import score_canonical_opportunity
from app.services.product_direction_recommender import build_evidence_fused_directions
from app.services.risk_service import quick_risk_assess
from app.services.supply_chain_v2 import SupplyChainServiceV2


EVIDENCE_TIMEOUT_SECONDS = 8


async def enrich_niche_with_evidence(
    detail: dict,
    *,
    include_supply_chain: bool = True,
    evidence_timeout: float = EVIDENCE_TIMEOUT_SECONDS,
) -> dict:
    """为机会详情补充竞品、风险、供应链证据，并重算 final_opportunity。"""
    keyword = str(detail.get("keyword") or "").strip()
    category = str(detail.get("category") or "general")
    avg_price = _safe_float(detail.get("avg_price") or detail.get("analysis", {}).get("avg_price"), 24.99)
    base_confidence = _safe_confidence(detail.get("confidence"), 0.35)

    competition_task = _with_timeout(_collect_competition(keyword), evidence_timeout)
    review_task = _with_timeout(_collect_review_signal(keyword), evidence_timeout)
    supply_task = (
        _with_timeout(_collect_supply_chain(keyword, category, avg_price), evidence_timeout)
        if include_supply_chain else _not_run("supply_chain", "未执行供应链验证")
    )

    competition_result, review_signal, supply_result = await asyncio.gather(competition_task, review_task, supply_task)
    risk_result = _collect_risk(keyword, category)

    demand_strength = _resolved_demand_strength(detail, competition_result)
    competition_intensity = _resolved_competition_intensity(detail, competition_result)
    profit_margin = _resolved_profit_margin(detail, supply_result)

    supply_status = "available" if supply_result.get("status") == "present" else "unknown"
    supply_quality = supply_result.get("quality_score") if supply_status == "available" else None
    supply_confidence = supply_result.get("price_confidence") if supply_status == "available" else None
    risk_level = risk_result.get("risk_level") if risk_result.get("status") == "present" else None

    source_context = {
        "demand_strength": present_evidence(
            "competitor_evidence_store.traffic_keywords" if _has_real_traffic_signal(competition_result) else detail.get("data_source", "niche_estimate"),
            0.9 if _has_real_traffic_signal(competition_result) else base_confidence,
            "real_traffic_keywords" if _has_real_traffic_signal(competition_result) else "niche_candidate_estimate",
        ),
        "competition_intensity": _competition_source_context(competition_result, base_confidence),
        "profit_margin_pct": _profit_source_context(supply_result, base_confidence),
        "risk_level": _risk_source_context(risk_result),
        "supply_chain_quality": _supply_source_context(supply_result, "供应链质量缺失"),
        "supply_chain_confidence": _supply_source_context(supply_result, "供应链价格可信度缺失"),
        "supplier_availability": _supplier_availability_context(supply_result),
    }

    final = score_canonical_opportunity(
        demand_strength=demand_strength,
        competition_intensity=competition_intensity,
        profit_margin_pct=profit_margin,
        risk_level=risk_level,
        supply_chain_quality=supply_quality,
        supply_chain_confidence=supply_confidence,
        supply_chain_status=supply_status,
        excluded_supplier_count=supply_result.get("excluded_supplier_count", 0),
        source_context=source_context,
    )

    evidence_layers = {
        "demand": _demand_layer(detail, demand_strength, base_confidence, competition_result),
        "competition": competition_result,
        "profit": _profit_layer(detail, supply_result, profit_margin),
        "supply_chain": supply_result,
        "risk": risk_result,
    }
    detail["evidence_layers"] = evidence_layers
    detail["final_opportunity"] = final
    detail["evidence_quality"] = _evidence_quality_summary(evidence_layers, final)
    detail["review_signal"] = review_signal
    detail["product_directions"] = build_evidence_fused_directions(
        keyword=keyword,
        category=category,
        target_price=avg_price,
        keyword_signal={
            "opportunity_matrix": {
                "items": [
                    {
                        "keyword": detail.get("keyword"),
                        "opportunity_score": detail.get("opportunity_score"),
                        "search_volume": detail.get("search_volume"),
                        "source": detail.get("data_source"),
                    }
                ]
            },
            "top_keyword_score": detail.get("opportunity_score"),
        },
        competition_evidence=_competition_for_direction(competition_result),
        competitor_record=_competitor_record_from_layer(competition_result),
        review_signal=review_signal,
        supply_result=supply_result,
        risk_result=risk_result,
        limit=4,
    )
    detail["confidence"] = final.get("evidence_confidence", detail.get("confidence", 0))
    detail["opportunity_score"] = final.get("opportunity_score", detail.get("opportunity_score", 0))
    detail["scores"]["overall_score"] = detail["opportunity_score"]
    detail["missing_data"] = _merge_missing_data(detail.get("missing_data", []), final)
    detail["evidence"] = _merge_evidence(detail.get("evidence", []), evidence_layers)
    detail["recommendation"] = _recommendation(final)

    # v5.2: 添加类目验证清单
    from app.services.category_validation_rules import get_validation_rules
    from app.services.amazon_category_taxonomy import resolve_amazon_category

    cat_ctx = resolve_amazon_category(
        detail.get("category", ""),
        detail.get("keyword", "")
    )
    cat_tags = cat_ctx.get("selection_tags", [])
    detail["category_validation_checks"] = get_validation_rules(
        cat_ctx.get("amazon_category_id", "general"),
        cat_tags,
    )

    return detail


async def _collect_competition(keyword: str) -> dict:
    stored = await load_competitor_evidence(keyword)
    if stored:
        return _competition_layer_from_stored_evidence(stored)

    try:
        report = await CompetitionService().analyze_by_keyword(keyword)
    except Exception as exc:
        return _missing_layer("competition", "competition_service", f"竞争分析失败: {exc}")

    if not report or report.confidence <= 0 or report.total_competitors <= 0:
        reason = "缺少真实 SERP/竞品列表，竞争强度仅能按候选估算"
        if report and report.missing_fields:
            reason = "、".join(str(item) for item in report.missing_fields)
        return _missing_layer("competition", f"competition_service.{getattr(report, 'data_source', 'unknown')}", reason)

    status = "present" if report.data_source == "real" else "estimated"
    confidence = min(report.confidence, 0.5) if report.data_source != "real" else report.confidence
    return {
        "key": "competition",
        "status": status,
        "source": f"competition_service.{report.data_source}",
        "confidence": round(confidence, 2),
        "summary": f"竞品 {report.total_competitors} 个，进入壁垒 {report.entry_barrier}，竞争机会分 {report.opportunity_score}",
        "competition_intensity": round(max(0, min(100, 100 - report.opportunity_score)), 1),
        "metrics": {
            "total_competitors": report.total_competitors,
            "avg_price": report.avg_price,
            "brand_hhi": report.brand_hhi,
            "low_review_ratio": report.low_review_ratio,
            "amazon_brand_share": report.amazon_brand_share,
            "top3_review_share": report.top3_review_share,
            "entry_barrier": report.entry_barrier,
            "market_dominance": report.market_dominance,
        },
    }


def _competition_layer_from_stored_evidence(record: dict) -> dict:
    report = record.get("report") or {}
    competitors = record.get("competitors") or []
    traffic_keywords = record.get("traffic_keywords") or []
    traffic_signal = _best_traffic_keyword(record)
    opportunity_score = _safe_float(report.get("opportunity_score"), 0)
    total = _safe_int(report.get("total_competitors"), 0)
    confidence = _safe_confidence(report.get("confidence"), 0.85)
    if not competitors and traffic_keywords:
        return {
            "key": "competition",
            "status": "missing",
            "source": f"competitor_evidence_store.{record.get('source', 'traffic_keywords')}",
            "confidence": 0,
            "summary": f"已导入真实流量词 {len(traffic_keywords)} 条，但缺少 SERP Top N 竞品结构。",
            "competition_intensity": None,
            "metrics": {
                "total_competitors": 0,
                "traffic_keyword_count": len(traffic_keywords),
                "exact_traffic_keyword": traffic_signal.get("keyword") if traffic_signal else None,
                "exact_traffic_search_volume": traffic_signal.get("search_volume") if traffic_signal else None,
                "top_traffic_keywords": traffic_keywords[:5],
                "competitors_sample": [],
                "saved_at": record.get("saved_at"),
            },
        }
    return {
        "key": "competition",
        "status": "present",
        "source": f"competitor_evidence_store.{record.get('source', 'manual_import')}",
        "confidence": round(max(confidence, 0.85), 2),
        "summary": f"已导入真实竞品 {total} 个，进入壁垒 {report.get('entry_barrier', 'UNKNOWN')}，竞争机会分 {opportunity_score}",
        "competition_intensity": round(max(0, min(100, 100 - opportunity_score)), 1),
        "metrics": {
            "total_competitors": total,
            "avg_price": report.get("avg_price"),
            "brand_hhi": report.get("brand_hhi"),
            "low_review_ratio": report.get("low_review_ratio"),
            "amazon_brand_share": report.get("amazon_brand_share"),
            "top3_review_share": report.get("top3_review_share"),
            "entry_barrier": report.get("entry_barrier"),
            "market_dominance": report.get("market_dominance"),
            "traffic_keyword_count": len(traffic_keywords),
            "exact_traffic_keyword": traffic_signal.get("keyword") if traffic_signal else None,
            "exact_traffic_search_volume": traffic_signal.get("search_volume") if traffic_signal else None,
            "top_traffic_keywords": traffic_keywords[:5],
            "competitors_sample": competitors[:10],
            "saved_at": record.get("saved_at"),
        },
    }


async def _collect_review_signal(keyword: str) -> dict:
    try:
        records = await load_evidence_records("keyword", keyword, limit=50)
    except Exception as exc:
        return {
            "status": "missing",
            "source": "evidence_hub",
            "summary": f"评论证据读取失败: {exc}",
            "top_negative_terms": [],
            "score_adjustment": 0,
            "sentiment_risk": "UNKNOWN",
        }
    review_records = [
        record for record in records
        if "review_signals" in (record.get("tags") or [])
        or (record.get("normalized_payload") or {}).get("evidence_type") == "review_signals"
    ]
    if not review_records:
        return {
            "status": "missing",
            "source": "missing",
            "summary": "未导入评论证据，产品方向暂缺真实痛点。",
            "top_negative_terms": [],
            "score_adjustment": 0,
            "sentiment_risk": "UNKNOWN",
        }
    record = review_records[0]
    payload = record.get("normalized_payload") or {}
    negative_pct = _safe_float(payload.get("negative_pct"), 0) or 0
    terms = payload.get("top_negative_terms") or []
    adjustment = 0
    if 12 <= negative_pct < 35 and terms:
        adjustment += 4
    if len(terms) >= 3:
        adjustment += 2
    if negative_pct >= 35:
        adjustment -= 8
    return {
        "status": "present",
        "source": record.get("source") or "review_csv",
        "record_id": record.get("record_id"),
        "confidence": record.get("confidence", 0),
        "freshness": record.get("freshness"),
        "review_count": _safe_int(payload.get("review_count"), 0),
        "average_rating": _safe_float(payload.get("average_rating"), 0),
        "negative_pct": negative_pct,
        "sentiment_risk": str(payload.get("sentiment_risk") or "UNKNOWN").upper(),
        "top_negative_terms": terms[:8],
        "score_adjustment": max(-12, min(6, adjustment)),
        "summary": payload.get("summary") or f"评论 {payload.get('review_count', 0)} 条，负面 {negative_pct}%。",
    }


async def _collect_supply_chain(keyword: str, category: str, selling_price: float) -> dict:
    try:
        result = await SupplyChainServiceV2().full_estimate(keyword, category, selling_price)
    except Exception as exc:
        return _missing_layer("supply_chain", "supply_chain_v2", f"供应链验证失败: {exc}")

    selected = result.get("selected_supplier") or {}
    scoring = result.get("supplier_scoring") or []
    status = selected.get("selection_status")
    effective_confidence = _safe_confidence(selected.get("effective_confidence"), 0)
    quality_score = _safe_float(selected.get("quality_score"), 0)
    usable = bool(selected.get("data_quality_usable"))
    has_supplier = bool(selected.get("name")) and status == "SELECTED" and usable

    if not has_supplier:
        reason = selected.get("selection_reason") or "未获得可用于推荐的供应链证据"
        warnings = selected.get("data_quality_warnings") or []
        if warnings:
            reason = f"{reason}；{'、'.join(str(w) for w in warnings[:3])}"
        return {
            "key": "supply_chain",
            "status": "missing",
            "source": "supply_chain_v2",
            "confidence": 0,
            "summary": reason,
            "selection_status": status or "UNKNOWN",
            "excluded_supplier_count": sum(1 for s in scoring if s.get("excluded_reason")),
            "metrics": {
                "supplier_count": len((result.get("supplier_search") or {}).get("suppliers") or []),
                "data_quality_score": selected.get("data_quality_score"),
                "crawl_status": ((result.get("supplier_search") or {}).get("crawl_status") or {}).get("status"),
            },
        }

    cost = result.get("cost_breakdown") or {}
    return {
        "key": "supply_chain",
        "status": "present",
        "source": "supply_chain_v2.1688",
        "confidence": round(effective_confidence, 2),
        "summary": f"已选择供应商 {selected.get('name')}，质量分 {quality_score:.1f}，利润率 {cost.get('profit_margin_pct', 0)}%",
        "quality_score": quality_score,
        "price_confidence": _safe_confidence(selected.get("price_confidence"), effective_confidence),
        "profit_margin_pct": _safe_float(cost.get("profit_margin_pct"), 0),
        "excluded_supplier_count": sum(1 for s in scoring if s.get("excluded_reason")),
        "metrics": {
            "supplier_name": selected.get("name"),
            "price_rmb": selected.get("price_rmb"),
            "moq": selected.get("moq"),
            "selection_status": status,
            "data_quality_score": selected.get("data_quality_score"),
            "capital_pressure": selected.get("capital_pressure", {}),
        },
    }


def _collect_risk(keyword: str, category: str) -> dict:
    try:
        report = quick_risk_assess(keyword, category, patent_search_performed=False)
    except Exception as exc:
        return _missing_layer("risk", "risk_service", f"风险快检失败: {exc}")

    if report.data_source != "real" or report.confidence < 0.5:
        return {
            "key": "risk",
            "status": "missing",
            "source": "risk_service.quick_check",
            "confidence": round(report.confidence, 2),
            "summary": "未执行真实专利/商标检索，风险等级不能作为放行依据",
            "risk_level": report.risk_level,
            "metrics": {
                "risk_score": report.risk_score,
                "risk_gate": report.risk_gate,
                "compliance_status": report.compliance_status,
                "warning_flags": report.warning_flags,
                "action_items": report.action_items[:5],
            },
        }

    return {
        "key": "risk",
        "status": "present",
        "source": "risk_service.real_scan",
        "confidence": round(report.confidence, 2),
        "summary": report.summary,
        "risk_level": report.risk_level,
        "metrics": {"risk_score": report.risk_score, "risk_gate": report.risk_gate},
    }


async def _with_timeout(coro, timeout: float) -> dict:
    try:
        return await asyncio.wait_for(coro, timeout=timeout)
    except asyncio.TimeoutError:
        return _missing_layer("timeout", "evidence_timeout", f"证据采集超过 {timeout:.0f}s，已降级为待验证")


async def _not_run(key: str, reason: str) -> dict:
    return _missing_layer(key, "not_run", reason)


def _resolved_competition_intensity(detail: dict, competition_result: dict) -> float:
    if competition_result.get("competition_intensity") is not None:
        return _safe_float(competition_result.get("competition_intensity"), 55)
    return _competition_intensity(str(detail.get("competition") or "medium"))


def _resolved_demand_strength(detail: dict, competition_result: dict) -> float:
    traffic_volume = _traffic_search_volume(competition_result)
    if traffic_volume is not None:
        detail["search_volume"] = traffic_volume
        return _demand_score(traffic_volume)
    return _demand_score(_safe_int(detail.get("search_volume"), 0))


def _resolved_profit_margin(detail: dict, supply_result: dict) -> float:
    if supply_result.get("profit_margin_pct") is not None:
        return _safe_float(supply_result.get("profit_margin_pct"), 0)
    return _safe_float(detail.get("margin"), 0)


def _competition_source_context(result: dict, base_confidence: float) -> dict:
    if result.get("status") in {"present", "estimated"}:
        return present_evidence(result.get("source", "competition"), result.get("confidence", base_confidence), result.get("status"))
    return present_evidence("niche_candidate_estimate", min(base_confidence, 0.35), "fallback_competition_estimate")


def _profit_source_context(supply_result: dict, base_confidence: float) -> dict:
    if supply_result.get("status") == "present":
        return present_evidence("supply_chain_v2.cost_breakdown", supply_result.get("confidence", 0.5), "runtime_supply_estimate")
    return present_evidence("niche_candidate_estimate", min(base_confidence, 0.35), "fallback_margin_estimate")


def _risk_source_context(result: dict) -> dict:
    if result.get("status") == "present":
        return present_evidence(result.get("source", "risk_service"), result.get("confidence", 0.7), "runtime_risk_scan")
    return missing_evidence(result.get("source", "risk_service"), result.get("summary") or "风险扫描缺失")


def _supply_source_context(result: dict, reason: str) -> dict:
    if result.get("status") == "present":
        return present_evidence(result.get("source", "supply_chain_v2"), result.get("confidence", 0.5), "runtime_supply_chain")
    return missing_evidence(result.get("source", "supply_chain_v2"), result.get("summary") or reason)


def _supplier_availability_context(result: dict) -> dict:
    if result.get("status") == "present":
        return present_evidence(result.get("source", "supply_chain_v2"), result.get("confidence", 0.5), "runtime_supply_chain")
    return missing_evidence(result.get("source", "supply_chain_v2"), result.get("summary") or "供应商可用性未知")


def _demand_layer(detail: dict, demand_strength: float, confidence: float, competition_result: dict) -> dict:
    traffic_volume = _traffic_search_volume(competition_result)
    if traffic_volume is not None:
        metrics = (competition_result.get("metrics") or {})
        return {
            "key": "demand",
            "status": "present",
            "source": "competitor_evidence_store.traffic_keywords",
            "confidence": 0.9,
            "summary": f"真实流量词验证搜索量 {traffic_volume}，需求强度 {round(demand_strength, 1)}",
            "metrics": {
                "search_volume": traffic_volume,
                "demand_strength": round(demand_strength, 1),
                "traffic_keyword_count": metrics.get("traffic_keyword_count", 0),
                "matched_keyword": metrics.get("exact_traffic_keyword"),
            },
        }
    return {
        "key": "demand",
        "status": "estimated",
        "source": detail.get("data_source", "niche_estimate"),
        "confidence": round(confidence, 2),
        "summary": f"候选需求强度 {round(demand_strength, 1)}，搜索量估算 {detail.get('search_volume', 0)}",
        "metrics": {"search_volume": detail.get("search_volume"), "demand_strength": round(demand_strength, 1)},
    }


def _profit_layer(detail: dict, supply_result: dict, margin: float) -> dict:
    if supply_result.get("status") == "present":
        return {
            "key": "profit",
            "status": "present",
            "source": "supply_chain_v2.cost_breakdown",
            "confidence": supply_result.get("confidence", 0.5),
            "summary": f"基于供应链估算利润率 {round(margin, 1)}%",
            "metrics": {"profit_margin_pct": round(margin, 1)},
        }
    return {
        "key": "profit",
        "status": "estimated",
        "source": detail.get("data_source", "niche_estimate"),
        "confidence": min(_safe_confidence(detail.get("confidence"), 0.35), 0.35),
        "summary": f"候选阶段利润率估算 {round(margin, 1)}%，需供应链报价复核",
        "metrics": {"profit_margin_pct": round(margin, 1)},
    }


def _evidence_quality_summary(layers: dict, final: dict) -> dict:
    required_keys = ["demand", "competition", "profit", "supply_chain", "risk"]
    real_keys = [
        key for key in required_keys
        if (layers.get(key) or {}).get("status") == "present"
    ]
    estimated_keys = [
        key for key in required_keys
        if (layers.get(key) or {}).get("status") == "estimated"
    ]
    missing_keys = [
        key for key in required_keys
        if (layers.get(key) or {}).get("status") == "missing"
    ]
    coverage = round(len(real_keys) / len(required_keys), 2)
    input_sources = final.get("input_sources") or {}
    score_inputs = [
        {
            "key": key,
            "label": source.get("label") or key,
            "source": source.get("source"),
            "status": source.get("status"),
            "confidence": source.get("confidence", 0),
            "value": source.get("value"),
            "missing_reason": source.get("missing_reason"),
        }
        for key, source in input_sources.items()
        if isinstance(source, dict)
    ]
    return {
        "coverage_score": coverage,
        "real_dimensions": real_keys,
        "estimated_dimensions": estimated_keys,
        "missing_dimensions": missing_keys,
        "score_inputs": score_inputs,
        "summary": (
            f"真实证据覆盖 {len(real_keys)}/{len(required_keys)}；"
            f"估算 {len(estimated_keys)} 项，缺失 {len(missing_keys)} 项。"
        ),
        "decision_caps": final.get("decision_caps") or [],
        "data_completeness": final.get("data_completeness") or {},
        "evidence_confidence": final.get("evidence_confidence", 0),
    }


def _competition_for_direction(layer: dict) -> dict:
    metrics = layer.get("metrics") or {}
    return {
        "status": layer.get("status"),
        "source": layer.get("source"),
        "summary": layer.get("summary"),
        "review_barrier": metrics.get("review_barrier") or {"median": None, "level": "UNKNOWN"},
        "low_review_ratio": metrics.get("low_review_ratio"),
        "brand_hhi": metrics.get("brand_hhi"),
        "market_capacity": {
            "entry_window": metrics.get("entry_window"),
            "price_band": metrics.get("price_band") or {},
        },
        "reverse_keywords": {
            "items": [
                {
                    "keyword": item.get("keyword"),
                    "search_volume": item.get("search_volume"),
                    "click_share": item.get("click_share"),
                    "conversion_share": item.get("conversion_share"),
                    "data_source": "real_traffic",
                    "score": item.get("score") or item.get("search_volume") or 0,
                }
                for item in (metrics.get("top_traffic_keywords") or [])
                if isinstance(item, dict)
            ]
        },
    }


def _competitor_record_from_layer(layer: dict) -> dict:
    metrics = layer.get("metrics") or {}
    return {
        "source": layer.get("source"),
        "traffic_keywords": metrics.get("top_traffic_keywords") or [],
        "competitors": metrics.get("competitors_sample") or [],
    }


def _has_real_traffic_signal(competition_result: dict) -> bool:
    return _traffic_search_volume(competition_result) is not None


def _traffic_search_volume(competition_result: dict) -> Optional[int]:
    metrics = competition_result.get("metrics") or {}
    value = metrics.get("exact_traffic_search_volume")
    if value is None:
        for item in metrics.get("top_traffic_keywords") or []:
            value = item.get("search_volume") if isinstance(item, dict) else None
            if value is not None:
                break
    parsed = _safe_int(value, 0)
    return parsed if parsed > 0 else None


def _best_traffic_keyword(record: dict) -> dict:
    keyword = str(record.get("keyword") or "").strip().lower()
    traffic_keywords = record.get("traffic_keywords") or []
    for item in traffic_keywords:
        if not isinstance(item, dict):
            continue
        if str(item.get("keyword") or "").strip().lower() == keyword and _safe_int(item.get("search_volume"), 0) > 0:
            return item
    for item in traffic_keywords:
        if isinstance(item, dict) and _safe_int(item.get("search_volume"), 0) > 0:
            return item
    return {}


def _missing_layer(key: str, source: str, reason: str) -> dict:
    return {
        "key": key,
        "status": "missing",
        "source": source,
        "confidence": 0,
        "summary": reason,
        "metrics": {},
    }


def _merge_missing_data(existing: list, final: dict) -> list:
    items = [str(item) for item in existing if str(item).strip()]
    items.extend(final.get("data_completeness", {}).get("missing_reasons", []))
    seen = set()
    deduped = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            deduped.append(item)
    return deduped


def _merge_evidence(existing: list, layers: dict) -> list:
    items = [str(item) for item in existing if str(item).strip()]
    for layer in layers.values():
        if layer.get("status") in {"present", "estimated"} and layer.get("summary"):
            items.append(layer["summary"])
    return list(dict.fromkeys(items))


def _recommendation(final: dict) -> str:
    decision = final.get("decision")
    if decision in ("BUY", "STRONG_BUY"):
        return "可进入下一轮验证，但必须确认风险扫描和供应链证据仍有效。"
    if decision == "REJECT":
        return "当前存在阻断或关键证据不可用，不要进入采购验证。"
    return "继续观察并补齐真实竞品、供应链和风险证据，未补齐前不得作为采购决策。"


def _safe_float(value: Any, default: float) -> float:
    try:
        parsed = float(value)
        return parsed if math.isfinite(parsed) else default
    except (TypeError, ValueError):
        return default


def _safe_int(value: Any, default: int) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _safe_confidence(value: Any, default: float) -> float:
    return max(0.0, min(1.0, _safe_float(value, default)))
