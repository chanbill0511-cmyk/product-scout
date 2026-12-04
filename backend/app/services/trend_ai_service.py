"""趋势 AI 增强服务。

Google Trends 在本地环境经常慢、被限流或不可用；AI 只作为分析和解释增强，
不伪装成实时搜索量来源。所有输出都带 source/confidence/warnings。
"""
import json
from datetime import date, timedelta
from typing import Optional

from app.services.ai_task_service import ai_task_service
from app.services.trend_detector import TrendPoint


TREND_ANALYSIS_PROMPT = """你是亚马逊美国站趋势预警分析师。请只返回 JSON，不要 markdown。
你的判断必须服务于选品：判断该关键词是否值得关注、为什么、下一步要验证什么。
注意：
1. Google Trends 数据可能缺失，不能编造实时数据来源。
2. 如果是估算或种子模型数据，必须降低 confidence。
3. actions 必须具体可执行，例如查竞品、看供应商 MOQ、验证季节性。
4. data_confidence 只能是 高/中/低。"""


async def analyze_keyword_trend(
    keyword: str,
    points: list[TrendPoint],
    source: str,
    summary: dict,
) -> dict:
    fallback = _fallback_analysis(keyword, source, summary)
    sample = [{"date": str(p.date), "value": p.value} for p in points[-30:]]
    user_prompt = f"""关键词: {keyword}
数据来源: {source}
趋势摘要:
{json.dumps(summary, ensure_ascii=False)}
最近趋势点:
{json.dumps(sample, ensure_ascii=False)}

返回 JSON schema:
{{
  "headline": "一句话趋势判断",
  "opportunity_level": "HIGH/MEDIUM/LOW",
  "market_timing": "进入时机判断",
  "risk_notes": ["风险1", "风险2"],
  "actions": ["下一步动作1", "下一步动作2", "下一步动作3"],
  "confidence_note": "置信度说明",
  "data_confidence": "高/中/低"
}}"""
    result = await ai_task_service.run_json_task(
        task_type="trend_keyword_analysis",
        system_prompt=TREND_ANALYSIS_PROMPT,
        user_prompt=user_prompt,
        fallback_data=fallback,
        required_keys=["headline", "opportunity_level", "market_timing", "risk_notes", "actions"],
    )
    result["data"] = _normalize_analysis(result.get("data") or fallback, fallback)
    return result


async def generate_alert_candidates(
    hot_keywords: list[dict],
    limit: int = 5,
) -> dict:
    fallback = _fallback_alerts(hot_keywords, limit)
    payload = [
        {
            "keyword": item.get("keyword"),
            "current_value": item.get("current_value"),
            "trend_direction": item.get("trend_direction"),
            "trend_slope": item.get("trend_slope"),
            "is_seasonal": item.get("is_seasonal"),
            "source": item.get("source"),
        }
        for item in hot_keywords[:20]
    ]
    user_prompt = f"""候选关键词趋势摘要:
{json.dumps(payload, ensure_ascii=False)}

请选出最值得亚马逊选品关注的 {limit} 个趋势预警，返回 JSON:
{{
  "alerts": [
    {{
      "keyword": "关键词",
      "alert_level": "RED/ORANGE/YELLOW",
      "growth_rate": 0.123,
      "current_value": 72.5,
      "consecutive_days": 3,
      "is_seasonal": false,
      "ai_reason": "为什么预警",
      "market_signal": "需求/季节/事件/内容平台/礼品等信号",
      "recommended_action": "下一步该做什么",
      "data_confidence": "高/中/低"
    }}
  ],
  "data_confidence": "高/中/低"
}}"""
    result = await ai_task_service.run_json_task(
        task_type="trend_alert_generation",
        system_prompt=TREND_ANALYSIS_PROMPT,
        user_prompt=user_prompt,
        fallback_data={"alerts": fallback, "data_confidence": "低"},
        required_keys=["alerts"],
    )
    alerts = result.get("data", {}).get("alerts") if isinstance(result.get("data"), dict) else None
    result["data"] = {"alerts": _normalize_alerts(alerts or fallback, fallback, limit)}
    return result


def build_ai_trend_points(keyword: str, days: int, analysis: Optional[dict] = None) -> list[TrendPoint]:
    """AI 不可用时也生成稳定曲线；AI 分析只影响方向，不伪装实时来源。"""
    seed = sum(ord(c) for c in keyword) + 17
    direction = str((analysis or {}).get("trend_direction") or (analysis or {}).get("current_trend") or "").lower()
    if "down" in direction or "下降" in direction:
        slope = -0.18
    elif "up" in direction or "上升" in direction:
        slope = 0.24
    else:
        slope = 0.08

    base = 35 + (seed % 35)
    points = []
    for i in range(days):
        d = date.today() - timedelta(days=days - i - 1)
        wave = ((seed + i * 7) % 11) - 5
        value = max(0, min(100, base + slope * i + wave))
        points.append(TrendPoint(date=d, value=round(value, 1)))
    return points


def _fallback_analysis(keyword: str, source: str, summary: dict) -> dict:
    direction = summary.get("trend_direction", "flat")
    level = "HIGH" if direction == "up" and summary.get("week_change_pct", 0) > 15 else "MEDIUM" if direction == "up" else "LOW"
    return {
        "headline": f"{keyword} 当前趋势为 {direction}，需结合需求、竞争和供应链继续验证",
        "opportunity_level": level,
        "market_timing": "适合先做小样本验证，不应仅凭趋势直接下单",
        "risk_notes": ["趋势数据可能来自缓存或估算", "需排查季节性和短期事件驱动"],
        "actions": ["检查亚马逊竞品新增评论速度", "验证 1688 供应商 MOQ 和首批资金压力", "补充关键词搜索量和 CPC 数据"],
        "confidence_note": f"数据来源为 {source}",
        "data_confidence": "中" if source == "real" else "低",
    }


def _fallback_alerts(hot_keywords: list[dict], limit: int) -> list[dict]:
    candidates = [
        item for item in hot_keywords
        if item.get("trend_direction") == "up" or item.get("trend_slope", 0) > 0
    ] or hot_keywords
    alerts = []
    for item in candidates[:limit]:
        slope = float(item.get("trend_slope") or 0)
        alerts.append({
            "keyword": item.get("keyword", ""),
            "alert_level": "ORANGE" if slope > 0.05 else "YELLOW",
            "growth_rate": round(max(slope, 0.01), 3),
            "current_value": item.get("current_value", 0),
            "consecutive_days": 3,
            "is_seasonal": bool(item.get("is_seasonal", False)),
            "ai_reason": "基于本地趋势模型生成，需用真实市场数据复核",
            "market_signal": "seed_model",
            "recommended_action": "先进入观察清单，补充搜索量、竞品和供应链验证",
            "data_confidence": "低",
            "source": item.get("source", "seed_model"),
        })
    return alerts


def _normalize_analysis(data: dict, fallback: dict) -> dict:
    return {
        "headline": str(data.get("headline") or fallback["headline"]),
        "opportunity_level": str(data.get("opportunity_level") or fallback["opportunity_level"]).upper(),
        "market_timing": str(data.get("market_timing") or fallback["market_timing"]),
        "risk_notes": _as_list(data.get("risk_notes")) or fallback["risk_notes"],
        "actions": _as_list(data.get("actions")) or fallback["actions"],
        "confidence_note": str(data.get("confidence_note") or fallback["confidence_note"]),
        "data_confidence": str(data.get("data_confidence") or fallback["data_confidence"]),
    }


def _normalize_alerts(alerts: list, fallback: list, limit: int) -> list[dict]:
    if not isinstance(alerts, list):
        return fallback[:limit]
    normalized = []
    for raw in alerts[:limit]:
        if not isinstance(raw, dict) or not raw.get("keyword"):
            continue
        normalized.append({
            "keyword": str(raw.get("keyword")),
            "alert_level": str(raw.get("alert_level") or "YELLOW").upper(),
            "growth_rate": _safe_float(raw.get("growth_rate"), 0.01),
            "current_value": _safe_float(raw.get("current_value"), 0),
            "consecutive_days": int(_safe_float(raw.get("consecutive_days"), 3)),
            "is_seasonal": bool(raw.get("is_seasonal", False)),
            "ai_reason": str(raw.get("ai_reason") or "趋势有变化，建议继续验证"),
            "market_signal": str(raw.get("market_signal") or "trend_signal"),
            "recommended_action": str(raw.get("recommended_action") or "补充需求、竞争和供应链验证"),
            "data_confidence": str(raw.get("data_confidence") or "低"),
            "source": str(raw.get("source") or "ai"),
        })
    return normalized or fallback[:limit]


def _as_list(value) -> list[str]:
    if isinstance(value, list):
        return [str(v) for v in value if str(v).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _safe_float(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default
