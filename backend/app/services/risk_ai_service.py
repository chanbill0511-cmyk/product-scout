"""风险扫描 AI 分析层。

AI 只解释和补充风险清单，不修改硬评分、阻断条件或真实检索结果。
"""
from app.services.ai_task_service import ai_task_service


RISK_AI_PROMPT = """你是亚马逊美国站/EU/JP/UK/CA 产品合规与平台风险分析师。请只返回 JSON。
必须遵守：
1. 不得宣称完成法律意见或正式合规认证。
2. 不得覆盖系统已有风险分、risk_gate 或专利检索结果。
3. 输出必须聚焦下一步验证动作、潜在合规点、平台政策风险和资料缺口。
4. 如果真实专利/商标/认证数据缺失，必须明确说明。"""


async def analyze_risk_with_ai(product: dict, report: dict, category_context: dict) -> dict:
    fallback = _fallback_analysis(product, report, category_context)
    result = await ai_task_service.run_json_task(
        task_type="risk_scan_analysis",
        system_prompt=RISK_AI_PROMPT,
        user_prompt=_build_prompt(product, report, category_context),
        fallback_data=fallback,
        required_keys=["headline", "risk_notes", "compliance_focus", "platform_notes", "next_actions"],
    )
    data = _normalize_ai_data(result.get("data") or fallback, fallback)
    return {
        "source": result.get("source"),
        "model": result.get("model"),
        "confidence": result.get("confidence", 0.35),
        "warnings": result.get("warnings", []),
        "data": data,
    }


def _build_prompt(product: dict, report: dict, category_context: dict) -> str:
    return f"""产品:
title: {product.get('title')}
description: {product.get('description')}
target_market: {product.get('target_market')}
category_input: {category_context.get('input_category')}
amazon_category_path: {' > '.join(category_context.get('amazon_category_path', []))}
risk_category: {category_context.get('risk_category')}

系统风险扫描结果:
risk_score: {report.get('risk_score')}
risk_level: {report.get('risk_level')}
risk_gate: {report.get('risk_gate')}
patent_search_performed: {report.get('patent_search_performed')}
compliance_status: {report.get('compliance_status')}
warning_flags: {report.get('warning_flags')}
missing_certs: {report.get('missing_certs')}
action_items: {report.get('action_items')}
design_patent: {report.get('design_patent')}

返回 JSON:
{{
  "headline": "一句话结论",
  "risk_notes": ["关键风险点"],
  "compliance_focus": ["合规关注项"],
  "platform_notes": ["亚马逊平台政策注意事项"],
  "next_actions": ["下一步验证动作"],
  "confidence_warning": "置信度说明"
}}"""


def _fallback_analysis(product: dict, report: dict, category_context: dict) -> dict:
    path = " > ".join(category_context.get("amazon_category_path", [])) or "General Merchandise"
    warning = "AI 未配置，当前为规则生成的风险解释"
    if not report.get("patent_search_performed"):
        warning = "真实专利检索未完成，当前结论不能作为法律放行依据"
    return {
        "headline": f"{product.get('title', '该产品')} 已按 {path} 映射到 {category_context.get('risk_category', 'general')} 风险品类",
        "risk_notes": [
            f"系统风险等级为 {report.get('risk_level')}，risk_gate={report.get('risk_gate')}",
            warning,
        ],
        "compliance_focus": [
            f"重点核对 {path} 对应市场 {product.get('target_market', 'US')} 的强制认证、标签和责任险要求",
        ],
        "platform_notes": [
            "检查 Amazon 类目准入、变体政策、禁限售词和消费者安全投诉风险",
        ],
        "next_actions": [
            "完成正式 FTO 专利检索",
            "核对目标站点类目准入和认证文件",
            "保存供应商测试报告、材质证明和标签样稿",
        ],
        "confidence_warning": warning,
    }


def _normalize_ai_data(data: dict, fallback: dict) -> dict:
    return {
        "headline": str(data.get("headline") or fallback["headline"]),
        "risk_notes": _as_list(data.get("risk_notes")) or fallback["risk_notes"],
        "compliance_focus": _as_list(data.get("compliance_focus")) or fallback["compliance_focus"],
        "platform_notes": _as_list(data.get("platform_notes")) or fallback["platform_notes"],
        "next_actions": _as_list(data.get("next_actions")) or fallback["next_actions"],
        "confidence_warning": str(data.get("confidence_warning") or fallback["confidence_warning"]),
    }


def _as_list(value) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []
