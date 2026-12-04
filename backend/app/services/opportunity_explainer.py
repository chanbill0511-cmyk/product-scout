"""机会评分解释层。

只消费 final_opportunity 已有字段，不重新评分、不重新判定。
目标是把算法输出整理成前端和用户可直接理解的解释结构。
"""

from __future__ import annotations

from typing import Any


DECISION_HEADLINES = {
    "STRONG_BUY": "证据较完整，当前机会值得优先推进",
    "BUY": "机会具备进入价值，但仍需完成关键验证",
    "WATCH": "当前只能观望，先补齐证据再决策",
    "REJECT": "当前不建议进入，存在硬性阻断或商业不可行因素",
}


def explain_opportunity(result: dict[str, Any]) -> dict:
    """把 final_opportunity 转成可展示解释。"""
    decision = result.get("decision") or "WATCH"
    blocking_reasons = _blocking_reasons(result)
    missing_data = _missing_data(result)
    confidence_warning = _confidence_warning(result)
    primary_reasons = _primary_reasons(result, blocking_reasons)
    next_actions = _next_actions(result, missing_data, blocking_reasons, confidence_warning)

    return {
        "headline": DECISION_HEADLINES.get(decision, DECISION_HEADLINES["WATCH"]),
        "primary_reasons": primary_reasons,
        "blocking_reasons": blocking_reasons,
        "missing_data": missing_data,
        "next_actions": next_actions,
        "confidence_warning": confidence_warning,
    }


def _primary_reasons(result: dict[str, Any], blocking_reasons: list[str]) -> list[str]:
    blocked = set(blocking_reasons)
    reasons = []
    for reason in result.get("reason_codes", []) or []:
        if reason in blocked:
            continue
        if "缺失" in reason or "数据缺失" in reason:
            continue
        reasons.append(str(reason))
    if not reasons and result.get("summary"):
        reasons.append(str(result["summary"]))
    return _unique(reasons)[:5]


def _blocking_reasons(result: dict[str, Any]) -> list[str]:
    reasons = [str(r) for r in result.get("blocking_risks", []) or []]
    for reason in result.get("reason_codes", []) or []:
        text = str(reason)
        if "无可用供应商" in text or "硬性拦截" in text or "BLOCKED" in text:
            reasons.append(text)
    if result.get("decision") == "REJECT" and result.get("summary"):
        reasons.append(str(result["summary"]))
    return _unique(reasons)


def _missing_data(result: dict[str, Any]) -> list[dict]:
    evidence = result.get("input_evidence") or result.get("input_sources") or {}
    missing_labels = set(result.get("data_completeness", {}).get("missing", []) or [])
    items = []
    for key, item in evidence.items():
        if not isinstance(item, dict):
            continue
        status = item.get("status")
        label = item.get("label") or key
        reason = item.get("missing_reason")
        if status in ("missing", "unknown") or label in missing_labels or reason:
            items.append({
                "key": key,
                "label": label,
                "reason": reason or f"{label}缺失",
                "source": item.get("source") or "unknown",
                "status": status or "missing",
            })
    return items


def _confidence_warning(result: dict[str, Any]) -> str | None:
    evidence_confidence = _safe_float(result.get("evidence_confidence"))
    confidence = _safe_float(result.get("confidence"))
    input_quality = result.get("input_quality")
    supply_status = result.get("supply_chain_status")
    missing_reasons = " ".join(result.get("data_completeness", {}).get("missing_reasons", []) or [])

    if "SP-API" in missing_reasons:
        return "Amazon 需求或竞争证据缺失，SP-API 授权完成前只能做低置信筛选。"
    if evidence_confidence is not None and evidence_confidence < 0.5:
        return f"证据可信度仅 {evidence_confidence:.0%}，当前结论只能用于筛选，不能直接作为选品决策。"
    if confidence is not None and confidence < 0.6:
        return f"评分置信度仅 {confidence:.0%}，需要补齐关键数据后复核。"
    if input_quality in ("INSUFFICIENT", "PARTIAL_NO_SUPPLY_CHAIN"):
        return "评分输入不完整，结论已被降级处理。"
    if supply_status == "unknown":
        return "缺少供应链证据，无法判断采购可行性。"
    return None


def _next_actions(
    result: dict[str, Any],
    missing_data: list[dict],
    blocking_reasons: list[str],
    confidence_warning: str | None,
) -> list[str]:
    actions = []
    missing_text = " ".join(item.get("reason", "") for item in missing_data)
    missing_labels = {item.get("label") for item in missing_data}
    supply_status = result.get("supply_chain_status")

    if "SP-API" in missing_text:
        actions.append("完成 SP-API 授权后重新拉取 Amazon 需求、竞品和排名数据。")
    if "需求强度" in missing_labels:
        actions.append("补充关键词搜索量、BSR、近 30 天评论增长等需求信号。")
    if "竞争强度" in missing_labels:
        actions.append("导入或采集 SERP Top 竞品，计算品牌集中度、评论壁垒和 Amazon 自营占比。")
    if "风险扫描" in missing_labels:
        actions.append("运行风险扫描，确认专利、商标、合规认证和平台政策风险。")
    if supply_status in ("unknown", "unavailable") or any("供应商" in r for r in blocking_reasons):
        actions.append("完成 1688 供应商搜索和报价验证，至少保留 3 个可比较候选。")
    if any("供应链价格" in r or "可信度" in r for r in result.get("reason_codes", []) or []):
        actions.append("向候选供应商询价并确认 MOQ、样品、交期和价格区间。")
    if blocking_reasons:
        actions.append("先处理阻断原因，再重新运行机会评分。")
    if confidence_warning:
        actions.append("用更新鲜、更可信的数据源替换缓存、mock 或低覆盖字段。")

    if not actions and result.get("decision") in ("BUY", "STRONG_BUY"):
        actions.append("进入小批量验证：样品、Listing 关键词、首批成本和广告测算同步确认。")
    if not actions:
        actions.append("补齐缺失证据后重新评估。")

    return _unique(actions)[:6]


def _safe_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _unique(items: list[str]) -> list[str]:
    seen = set()
    result = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result
