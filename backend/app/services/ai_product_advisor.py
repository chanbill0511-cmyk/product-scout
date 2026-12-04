"""AI 选品建议层。

AI 只解释现有证据并生成行动计划，不覆盖硬评分、风险门禁或真实数据来源。
"""
import hashlib
import json
import logging
import os
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any, Optional, Union

from app.core.cache import cache
from app.services.evidence_service import save_evidence_record
from app.services.ai_task_service import ai_task_service
from app.schemas.common import now_iso

logger = logging.getLogger(__name__)

AI_ADVISOR_TTL = timedelta(hours=24)
AI_HISTORY_SCHEMA_VERSION = "ai_product_advisor.v1"
DEFAULT_AI_HISTORY_PATH = (
    Path(__file__).resolve().parents[3] / "data" / "ai_product_advisor_history.jsonl"
)

PRODUCT_ADVISOR_PROMPT = """你是亚马逊美国站选品运营导师。请只返回 JSON，不要 markdown。
你必须遵守:
1. 只基于输入证据判断，不得编造 Amazon 实时销量、BSR、评论数或搜索量。
2. 不得修改系统已有 opportunity_score、risk_gate、supplier quality_score。
3. 如果只有 1688 供应链数据，结论必须限定为供应链可行性建议。
4. 必须输出具体下一步动作，避免空泛表述。
5. verdict 只能是 SCALE_READY / TEST_SAMPLE / WATCH / REJECT。
6. data_confidence 只能是 高/中/低。"""

VALIDATION_PLAN_PROMPT = """你是亚马逊选品验证流程设计师。请只返回 JSON。
你要根据候选机会的证据与缺失数据，给出按优先级排序的验证计划。
要求:
1. 不得假装已有未提供的数据。
2. 每个 step 必须包含目标、操作、通过标准、失败处理。
3. 优先验证会推翻机会判断的关键假设。
4. data_confidence 只能是 高/中/低。"""

BATCH_SCREEN_PROMPT = """你是亚马逊选品初筛分析师。请只返回 JSON。
你要对多个候选关键词做批量初筛，输出推进优先级和下一步验证动作。
要求:
1. 不得编造实时市场数据。
2. 必须保留每个候选的 evidence / missing_data。
3. recommendation 只能是 PRIORITIZE / TEST / WATCH / REJECT。
4. data_confidence 只能是 高/中/低。"""


class AIAdvisorHistoryStore:
    def __init__(self, path: Optional[Union[Path, str]] = None):
        configured = path or os.getenv("AI_ADVISOR_HISTORY_PATH")
        self.path = Path(configured) if configured else DEFAULT_AI_HISTORY_PATH

    def append(self, record: dict) -> Optional[dict]:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
            return record
        except Exception:
            logger.exception("Failed to write AI advisor history")
            return None

    def list_recent(self, mode: str = "", keyword: str = "", limit: int = 50) -> list[dict]:
        limit = max(1, min(200, int(limit or 50)))
        if not self.path.exists():
            return []
        keyword_norm = (keyword or "").strip().lower()
        mode_norm = (mode or "").strip()
        records: list[dict] = []
        for line in reversed(self.path.read_text(encoding="utf-8").splitlines()):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                logger.warning("Skip malformed AI advisor history line")
                continue
            if mode_norm and record.get("mode") != mode_norm:
                continue
            if keyword_norm and keyword_norm not in str(record.get("keyword") or "").lower():
                continue
            records.append(record)
            if len(records) >= limit:
                break
        return records

    def has_cache_key(self, cache_key: str) -> bool:
        if not cache_key or not self.path.exists():
            return False
        for line in reversed(self.path.read_text(encoding="utf-8").splitlines()):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if record.get("cache_key") == cache_key:
                return True
        return False


ai_advisor_history_store = AIAdvisorHistoryStore()


async def build_ai_product_brief(payload: dict, mode: str = "supply_chain") -> dict:
    """生成 P0/P1 AI 选品建议卡。

    mode=supply_chain: 只基于 1688 供应链证据。
    mode=full_chain: 结合利润、统一机会评分和供应链结果。
    """
    normalized = _compact_product_payload(payload, mode)
    cache_key = _cache_key("ai_product_brief", normalized)
    cached = await cache.get(cache_key)
    if cached:
        cached["cache_hit"] = True
        await _record_product_brief_history(normalized, cached, cache_key)
        return cached

    fallback = _fallback_product_brief(normalized, mode)
    result = await ai_task_service.run_json_task(
        task_type=f"product_advisor_{mode}",
        system_prompt=PRODUCT_ADVISOR_PROMPT,
        user_prompt=_product_brief_prompt(normalized, mode),
        fallback_data=fallback,
        required_keys=["headline", "verdict", "why", "next_actions"],
    )
    data = _normalize_product_brief(result.get("data") or fallback, fallback)
    wrapped = {
        "mode": mode,
        "source": result.get("source"),
        "model": result.get("model"),
        "confidence": result.get("confidence", 0.35),
        "warnings": result.get("warnings", []),
        "cache_hit": False,
        "cache_key": cache_key,
        "data": data,
    }
    await cache.set(cache_key, wrapped, AI_ADVISOR_TTL)
    await _record_product_brief_history(normalized, wrapped, cache_key)
    return wrapped


async def build_niche_validation_plan(detail: dict) -> dict:
    """生成 P2 机会发现验证计划。"""
    normalized = _compact_niche_detail(detail)
    cache_key = _cache_key("ai_niche_validation", normalized)
    cached = await cache.get(cache_key)
    if cached:
        cached["cache_hit"] = True
        return cached

    fallback = _fallback_validation_plan(normalized)
    result = await ai_task_service.run_json_task(
        task_type="niche_validation_plan",
        system_prompt=VALIDATION_PLAN_PROMPT,
        user_prompt=_validation_prompt(normalized),
        fallback_data=fallback,
        required_keys=["headline", "priority", "steps"],
    )
    data = _normalize_validation_plan(result.get("data") or fallback, fallback)
    wrapped = {
        "source": result.get("source"),
        "model": result.get("model"),
        "confidence": result.get("confidence", 0.35),
        "warnings": result.get("warnings", []),
        "cache_hit": False,
        "data": data,
    }
    await cache.set(cache_key, wrapped, AI_ADVISOR_TTL)
    return wrapped


async def batch_screen_candidates(candidates: list[dict], context: Optional[dict] = None) -> dict:
    """生成 P3 批量初筛结果。"""
    normalized = {
        "context": context or {},
        "candidates": [_compact_candidate(c) for c in candidates[:30] if isinstance(c, dict)],
    }
    cache_key = _cache_key("ai_batch_screen", normalized)
    cached = await cache.get(cache_key)
    if cached:
        cached["cache_hit"] = True
        return cached

    fallback = _fallback_batch_screen(normalized)
    result = await ai_task_service.run_json_task(
        task_type="batch_opportunity_screen",
        system_prompt=BATCH_SCREEN_PROMPT,
        user_prompt=_batch_prompt(normalized),
        fallback_data=fallback,
        required_keys=["summary", "items"],
    )
    data = _normalize_batch_screen(result.get("data") or fallback, fallback)
    wrapped = {
        "source": result.get("source"),
        "model": result.get("model"),
        "confidence": result.get("confidence", 0.35),
        "warnings": result.get("warnings", []),
        "cache_hit": False,
        "data": data,
    }
    await cache.set(cache_key, wrapped, AI_ADVISOR_TTL)
    return wrapped


def _compact_product_payload(payload: dict, mode: str) -> dict:
    supplier_search = payload.get("supplier_search") or payload
    suppliers = supplier_search.get("results") or supplier_search.get("suppliers") or []
    selected = payload.get("selected_supplier") or {}
    scored = payload.get("supplier_scoring") or []
    cost = payload.get("cost_breakdown") or {}
    final = payload.get("final_opportunity") or {}
    return {
        "mode": mode,
        "keyword": payload.get("keyword") or supplier_search.get("keyword"),
        "category": payload.get("category"),
        "supplier_search": {
            "total_results": supplier_search.get("total_results"),
            "avg_price_rmb": supplier_search.get("avg_price_rmb"),
            "avg_moq": supplier_search.get("avg_moq"),
            "quality_gate": supplier_search.get("quality_gate"),
            "data_quality": supplier_search.get("data_quality"),
            "crawl_status": supplier_search.get("crawl_status"),
            "snapshot_diff": supplier_search.get("snapshot_diff") or payload.get("snapshot_diff"),
            "top_suppliers": [_compact_supplier(s) for s in suppliers[:8]],
        },
        "selected_supplier": selected,
        "supplier_scoring": scored[:8],
        "cost_breakdown": cost,
        "final_opportunity": final,
    }


def _compact_supplier(supplier: dict) -> dict:
    return {
        "name": supplier.get("name"),
        "price_rmb": supplier.get("price_rmb"),
        "price_range_rmb": supplier.get("price_range_rmb"),
        "moq": supplier.get("moq"),
        "monthly_sales": supplier.get("monthly_sales"),
        "rating": supplier.get("rating"),
        "years": supplier.get("years"),
        "location": supplier.get("location"),
        "is_factory": supplier.get("is_factory"),
        "is_verified": supplier.get("is_verified"),
        "is_gold_supplier": supplier.get("is_gold_supplier"),
        "description": supplier.get("description"),
    }


def _compact_niche_detail(detail: dict) -> dict:
    return {
        "keyword": detail.get("keyword"),
        "category": detail.get("category"),
        "niche_level": detail.get("niche_level"),
        "scores": detail.get("scores"),
        "analysis": detail.get("analysis"),
        "evidence": detail.get("evidence") or [],
        "missing_data": detail.get("missing_data") or [],
        "final_opportunity": detail.get("final_opportunity"),
        "evidence_layers": detail.get("evidence_layers"),
        "trends": {
            "source": (detail.get("trends") or {}).get("source"),
            "trend_direction": (detail.get("trends") or {}).get("trend_direction"),
            "analysis": (detail.get("trends") or {}).get("analysis"),
        },
    }


def _compact_candidate(candidate: dict) -> dict:
    return {
        "keyword": candidate.get("keyword"),
        "category": candidate.get("category"),
        "opportunity_score": candidate.get("opportunity_score"),
        "confidence": candidate.get("confidence"),
        "search_volume": candidate.get("search_volume"),
        "avg_price": candidate.get("avg_price"),
        "competition": candidate.get("competition"),
        "margin": candidate.get("margin"),
        "growth": candidate.get("growth"),
        "niche_level": candidate.get("niche_level"),
        "evidence": candidate.get("evidence") or [],
        "missing_data": candidate.get("missing_data") or [],
        "final_opportunity": candidate.get("final_opportunity"),
    }


def _product_brief_prompt(payload: dict, mode: str) -> str:
    scope = "供应链可行性" if mode == "supply_chain" else "全链路选品"
    return f"""分析范围: {scope}
输入证据:
{json.dumps(payload, ensure_ascii=False)}

返回 JSON:
{{
  "headline": "一句话判断",
  "verdict": "TEST_SAMPLE",
  "confidence_note": "置信度说明",
  "why": ["理由1", "理由2", "理由3"],
  "supplier_strategy": {{
    "recommended_suppliers": ["供应商A"],
    "questions_to_ask": ["询价问题"],
    "negotiation_points": ["谈判点"]
  }},
  "product_strategy": {{
    "positioning": "定位建议",
    "differentiation": ["差异化方向"],
    "pricing_advice": "定价建议"
  }},
  "risks": ["风险"],
  "next_actions": ["动作"],
  "missing_data": ["缺失数据"],
  "data_warnings": ["数据注意事项"],
  "data_confidence": "中"
}}"""


def _validation_prompt(payload: dict) -> str:
    return f"""候选机会:
{json.dumps(payload, ensure_ascii=False)}

返回 JSON:
{{
  "headline": "验证计划一句话",
  "priority": "先验证什么",
  "steps": [
    {{
      "name": "步骤名",
      "goal": "验证目标",
      "how_to_do": "具体操作",
      "pass_criteria": "通过标准",
      "fail_action": "失败后处理"
    }}
  ],
  "stop_conditions": ["停止条件"],
  "data_confidence": "中"
}}"""


def _batch_prompt(payload: dict) -> str:
    return f"""批量候选:
{json.dumps(payload, ensure_ascii=False)}

返回 JSON:
{{
  "summary": "批量初筛摘要",
  "items": [
    {{
      "keyword": "关键词",
      "recommendation": "TEST",
      "priority_rank": 1,
      "reason": "推荐理由",
      "next_action": "下一步动作",
      "missing_data": ["缺失数据"]
    }}
  ],
  "data_confidence": "中"
}}"""


def _fallback_product_brief(payload: dict, mode: str) -> dict:
    supplier_search = payload.get("supplier_search") or {}
    selected = payload.get("selected_supplier") or {}
    cost = payload.get("cost_breakdown") or {}
    final = payload.get("final_opportunity") or {}
    suppliers = supplier_search.get("top_suppliers") or []
    warnings = (supplier_search.get("quality_gate") or {}).get("warnings") or []
    profit = _safe_float(cost.get("profit_margin_pct"), None)
    selected_name = selected.get("name")
    verdict = "REJECT" if not suppliers or final.get("decision") == "REJECT" else "WATCH"
    if selected_name and profit is not None and profit >= 20 and not warnings:
        verdict = "TEST_SAMPLE"
    if final.get("decision") == "STRONG_BUY" and profit is not None and profit >= 30:
        verdict = "SCALE_READY"
    scope = "供应链" if mode == "supply_chain" else "全链路"
    return {
        "headline": f"{payload.get('keyword') or '该产品'} 当前建议为 {verdict}，这是基于{scope}证据的规则解释。",
        "verdict": verdict,
        "confidence_note": "AI 未配置或未返回有效 JSON，当前为规则生成建议。",
        "why": [
            f"采集供应商数量 {supplier_search.get('total_results') or len(suppliers)}",
            f"选中供应商: {selected_name or '暂无'}",
            f"利润率: {profit if profit is not None else '缺失'}",
        ],
        "supplier_strategy": {
            "recommended_suppliers": [s.get("name") for s in suppliers[:3] if s.get("name")],
            "questions_to_ask": ["确认样品费、打样周期、MOQ、阶梯价有效期", "索要材质/检测/认证文件", "确认是否支持 Logo、包装和质检"],
            "negotiation_points": ["用小批量试单争取接近下一阶梯报价", "要求样品确认后锁定首单价格"],
        },
        "product_strategy": {
            "positioning": "先做小样本验证，不建议仅凭供应链数据直接放量。",
            "differentiation": ["材质/结构差异化", "包装和场景图重做", "避开供应商通用图同质化"],
            "pricing_advice": "用利润计算器复核售价、运费和广告费后再决定试单量。",
        },
        "risks": warnings or ["缺少 Amazon 真实竞品、需求和风险扫描证据"],
        "next_actions": ["联系 Top 3 供应商索样", "导入 Amazon 竞品 CSV", "执行风险扫描", "复核空运/海运利润"],
        "missing_data": ["Amazon 真实竞品数据", "风险扫描结果", "样品实测成本"],
        "data_warnings": ["该建议不替代正式市场调研和合规判断"],
        "data_confidence": "中" if suppliers else "低",
    }


def _fallback_validation_plan(payload: dict) -> dict:
    missing = payload.get("missing_data") or []
    return {
        "headline": f"{payload.get('keyword') or '该机会'} 应先补齐会推翻判断的关键证据。",
        "priority": "先验证真实竞争和供应链可用性，再验证风险和利润。",
        "steps": [
            {
                "name": "竞品真实数据",
                "goal": "确认竞争强度和评论门槛",
                "how_to_do": "导入 Amazon 搜索页 Top 10 竞品 CSV，检查价格、评论、品牌集中度。",
                "pass_criteria": "低评论可进入窗口存在，非 Amazon/大牌垄断。",
                "fail_action": "若头部评论和品牌壁垒过高，降级为 WATCH 或放弃。",
            },
            {
                "name": "供应链验证",
                "goal": "确认能以合理 MOQ 和可信价格采购",
                "how_to_do": "用供应链模块采集 1688，联系 Top 3 供应商询样。",
                "pass_criteria": "至少 3 个供应商可报价，MOQ 和首批资金可接受。",
                "fail_action": "若只有异常低价或高 MOQ，停止推进。",
            },
            {
                "name": "风险扫描",
                "goal": "排除专利、商标、合规和平台禁限售风险",
                "how_to_do": "进入风险扫描，按 Amazon 多级品类选择目标市场。",
                "pass_criteria": "无 BLOCKED 风险，合规资料可由供应商提供。",
                "fail_action": "命中阻断风险时直接 REJECT。",
            },
        ],
        "stop_conditions": missing[:3] or ["利润率低于 10%", "无可用供应商", "风险扫描 BLOCKED"],
        "data_confidence": "低",
    }


def _fallback_batch_screen(payload: dict) -> dict:
    items = sorted(
        payload.get("candidates") or [],
        key=lambda x: (_safe_float(x.get("opportunity_score"), 0), _safe_float(x.get("confidence"), 0)),
        reverse=True,
    )
    results = []
    for index, item in enumerate(items[:30], start=1):
        score = _safe_float(item.get("opportunity_score"), 0)
        recommendation = "PRIORITIZE" if score >= 75 else "TEST" if score >= 60 else "WATCH" if score >= 40 else "REJECT"
        results.append({
            "keyword": item.get("keyword"),
            "recommendation": recommendation,
            "priority_rank": index,
            "reason": f"机会分 {score}，证据可信度 {item.get('confidence')}",
            "next_action": "补供应链、竞品和风险证据" if recommendation != "REJECT" else "暂不推进",
            "missing_data": item.get("missing_data") or [],
        })
    return {
        "summary": f"共筛选 {len(results)} 个候选，建议优先推进 {sum(1 for r in results if r['recommendation'] in {'PRIORITIZE', 'TEST'})} 个。",
        "items": results,
        "data_confidence": "低",
    }


def _normalize_product_brief(data: dict, fallback: dict) -> dict:
    verdict = str(data.get("verdict") or fallback["verdict"]).upper()
    if verdict not in {"SCALE_READY", "TEST_SAMPLE", "WATCH", "REJECT"}:
        verdict = fallback["verdict"]
    return {
        "headline": str(data.get("headline") or fallback["headline"]),
        "verdict": verdict,
        "confidence_note": str(data.get("confidence_note") or fallback["confidence_note"]),
        "why": _as_list(data.get("why")) or fallback["why"],
        "supplier_strategy": _dict_or(data.get("supplier_strategy"), fallback["supplier_strategy"]),
        "product_strategy": _dict_or(data.get("product_strategy"), fallback["product_strategy"]),
        "risks": _as_list(data.get("risks")) or fallback["risks"],
        "next_actions": _as_list(data.get("next_actions")) or fallback["next_actions"],
        "missing_data": _as_list(data.get("missing_data")) or fallback["missing_data"],
        "data_warnings": _as_list(data.get("data_warnings")) or fallback["data_warnings"],
        "data_confidence": str(data.get("data_confidence") or fallback["data_confidence"]),
    }


def _normalize_validation_plan(data: dict, fallback: dict) -> dict:
    steps = data.get("steps") if isinstance(data.get("steps"), list) else []
    normalized_steps = [s for s in steps if isinstance(s, dict)][:8]
    return {
        "headline": str(data.get("headline") or fallback["headline"]),
        "priority": str(data.get("priority") or fallback["priority"]),
        "steps": normalized_steps or fallback["steps"],
        "stop_conditions": _as_list(data.get("stop_conditions")) or fallback["stop_conditions"],
        "data_confidence": str(data.get("data_confidence") or fallback["data_confidence"]),
    }


def _normalize_batch_screen(data: dict, fallback: dict) -> dict:
    items = data.get("items") if isinstance(data.get("items"), list) else []
    normalized = []
    for item in items[:30]:
        if not isinstance(item, dict):
            continue
        recommendation = str(item.get("recommendation") or "WATCH").upper()
        if recommendation not in {"PRIORITIZE", "TEST", "WATCH", "REJECT"}:
            recommendation = "WATCH"
        normalized.append({
            "keyword": item.get("keyword"),
            "recommendation": recommendation,
            "priority_rank": int(_safe_float(item.get("priority_rank"), len(normalized) + 1)),
            "reason": str(item.get("reason") or ""),
            "next_action": str(item.get("next_action") or ""),
            "missing_data": _as_list(item.get("missing_data")),
        })
    return {
        "summary": str(data.get("summary") or fallback["summary"]),
        "items": normalized or fallback["items"],
        "data_confidence": str(data.get("data_confidence") or fallback["data_confidence"]),
    }


def _cache_key(prefix: str, payload: dict) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()
    return f"{prefix}:{digest}"


async def _record_product_brief_history(normalized_input: dict, result: dict, cache_key: str):
    if ai_advisor_history_store.has_cache_key(cache_key):
        return
    data = result.get("data") or {}
    supplier_search = normalized_input.get("supplier_search") or {}
    selected = normalized_input.get("selected_supplier") or {}
    final = normalized_input.get("final_opportunity") or {}
    cost = normalized_input.get("cost_breakdown") or {}
    record = {
        "schema_version": AI_HISTORY_SCHEMA_VERSION,
        "record_id": str(uuid.uuid4()),
        "created_at": now_iso(),
        "mode": result.get("mode") or normalized_input.get("mode"),
        "keyword": normalized_input.get("keyword"),
        "category": normalized_input.get("category"),
        "cache_key": cache_key,
        "cache_hit": bool(result.get("cache_hit")),
        "source": result.get("source"),
        "model": result.get("model"),
        "confidence": result.get("confidence"),
        "warnings": result.get("warnings", []),
        "headline": data.get("headline"),
        "verdict": data.get("verdict"),
        "data_confidence": data.get("data_confidence"),
        "summary": {
            "supplier_total": supplier_search.get("total_results"),
            "quality_score": ((supplier_search.get("data_quality") or {}).get("score")),
            "selected_supplier": selected.get("name"),
            "profit_margin_pct": cost.get("profit_margin_pct"),
            "opportunity_decision": final.get("decision"),
            "opportunity_score": final.get("opportunity_score"),
        },
        "result": result,
        "input_snapshot": normalized_input,
    }
    ai_advisor_history_store.append(record)
    await _write_ai_advisor_evidence(record)


async def _write_ai_advisor_evidence(record: dict) -> None:
    try:
        keyword = record.get("keyword")
        if not keyword:
            return
        source = record.get("source") or "ai_advisor"
        source_type = "mock" if source in {"mock", "fallback"} else "ai"
        summary = record.get("summary") or {}
        await save_evidence_record(
            entity_type="keyword",
            entity_id=keyword,
            source="ai_product_advisor",
            source_type=source_type,
            confidence=record.get("confidence", 0.35),
            tags=["ai_advisor", str(record.get("mode") or "product_brief")],
            raw_payload={
                "record": record,
            },
            normalized_payload={
                "evidence_type": "ai_advisor",
                "keyword": keyword,
                "mode": record.get("mode"),
                "headline": record.get("headline"),
                "verdict": record.get("verdict"),
                "data_confidence": record.get("data_confidence"),
                "cache_hit": record.get("cache_hit"),
                "supplier_total": summary.get("supplier_total"),
                "selected_supplier": summary.get("selected_supplier"),
                "profit_margin_pct": summary.get("profit_margin_pct"),
                "opportunity_decision": summary.get("opportunity_decision"),
                "opportunity_score": summary.get("opportunity_score"),
                "summary": f"AI 建议 {record.get('verdict') or '—'}：{record.get('headline') or '无标题'}",
            },
        )
    except Exception:
        logger.exception("Failed to write AI advisor evidence")


def _safe_float(value: Any, default: Any = 0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_list(value) -> list[str]:
    if isinstance(value, list):
        return [str(v) for v in value if str(v).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _dict_or(value, fallback: dict) -> dict:
    return value if isinstance(value, dict) else fallback
