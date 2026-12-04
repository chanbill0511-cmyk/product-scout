"""统一选品决策单服务。

DecisionRun 是一次选品判断的可回放摘要：它不替代证据账本、风险包或
机会审计日志，而是把分散模块的最终结论、证据索引、缺失项和下一步动作
收束成用户能理解的一张决策单。
"""
import json
import logging
import os
import uuid
from pathlib import Path
from typing import Any, Optional, Union

from app.config import settings
from app.schemas.common import now_iso

logger = logging.getLogger(__name__)

DECISION_RUN_SCHEMA_VERSION = "decision_run.v1"
DEFAULT_DECISION_RUN_PATH = (
    Path(__file__).resolve().parents[3] / "data" / "decision_runs.jsonl"
)


class DecisionRunStore:
    def __init__(self, path: Optional[Union[Path, str]] = None):
        configured = path or os.getenv("DECISION_RUN_LOG_PATH")
        self.path = Path(configured) if configured else DEFAULT_DECISION_RUN_PATH
        self._memory: list[dict] = []

    def append(self, record: dict) -> Optional[dict]:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
            self._memory.insert(0, record)
            self._memory = self._memory[:500]
            return record
        except Exception:
            logger.exception("Failed to write decision run")
            return None

    def list_recent(
        self,
        *,
        keyword: str = "",
        entrypoint: str = "",
        decision: str = "",
        limit: int = 50,
    ) -> list[dict]:
        limit = max(1, min(300, int(limit or 50)))
        keyword_norm = _normalize_keyword(keyword)
        entrypoint_norm = _normalize_token(entrypoint)
        decision_norm = _normalize_token(decision)
        records: list[dict] = []
        for record in self._iter_recent(limit=max(500, limit * 10)):
            if keyword_norm and keyword_norm not in _normalize_keyword(record.get("keyword")):
                continue
            if entrypoint_norm and _normalize_token(record.get("entrypoint")) != entrypoint_norm:
                continue
            if decision_norm and _normalize_token(record.get("decision")) != decision_norm:
                continue
            records.append(record)
            if len(records) >= limit:
                break
        return records

    def get(self, run_id: str) -> Optional[dict]:
        run_id = str(run_id or "").strip()
        if not run_id:
            return None
        for record in self._iter_recent(limit=2000):
            if record.get("run_id") == run_id:
                return record
        return None

    def _iter_recent(self, limit: int = 500):
        yielded = 0
        seen = set()
        for record in self._memory:
            run_id = record.get("run_id")
            if run_id in seen:
                continue
            seen.add(run_id)
            yield record
            yielded += 1
            if yielded >= limit:
                return
        if not self.path.exists():
            return
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except OSError:
            logger.exception("Failed to read decision runs")
            return
        for line in reversed(lines):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                logger.warning("Skip malformed decision run line")
                continue
            run_id = record.get("run_id")
            if run_id in seen:
                continue
            seen.add(run_id)
            yield record
            yielded += 1
            if yielded >= limit:
                return


decision_run_store = DecisionRunStore()


def record_decision_run_from_radar(
    radar: dict,
    *,
    request_params: Optional[dict] = None,
    store: DecisionRunStore = decision_run_store,
) -> Optional[dict]:
    final = radar.get("final_opportunity") or {}
    summary = radar.get("summary_decision") or {}
    risk = radar.get("risk") or {}
    evidence_used = radar.get("evidence_used") or {}
    hub_summary = evidence_used.get("hub_summary") or {}
    record = build_decision_run(
        entrypoint="opportunity_radar",
        keyword=radar.get("keyword"),
        category=radar.get("category"),
        target_market=radar.get("target_market"),
        target_price=radar.get("target_price"),
        decision=summary.get("decision") or final.get("decision"),
        decision_label=summary.get("label"),
        headline=summary.get("headline") or final.get("summary"),
        opportunity_score=final.get("opportunity_score"),
        confidence=final.get("confidence"),
        risk_gate=risk.get("risk_gate"),
        risk_level=risk.get("risk_level"),
        evidence_summary=hub_summary,
        evidence_record_ids=_evidence_record_ids(evidence_used.get("records") or []),
        missing_data=radar.get("missing_data") or [],
        next_actions=radar.get("next_actions") or [],
        reason_codes=final.get("reason_codes") or [],
        request_params=request_params or {},
        module_summaries={
            "keyword_signal": _compact_keyword_signal(radar.get("keyword_signal") or {}),
            "competition": _compact_competition(radar.get("competition_evidence") or {}),
            "supply_chain": _compact_supply(radar.get("supply_chain") or {}),
            "risk": _compact_risk(risk),
            "ai": _compact_ai(radar.get("ai_recommendation") or {}),
        },
        source_payload={
            "data_source": radar.get("data_source"),
            "score_breakdown": radar.get("score_breakdown") or {},
            "product_directions": _compact_product_directions(radar.get("product_directions") or []),
        },
    )
    return store.append(record)


def record_decision_run_from_supply_chain(
    *,
    keyword: str,
    category: str,
    selling_price: float,
    request_params: Optional[dict],
    result: dict,
    store: DecisionRunStore = decision_run_store,
) -> Optional[dict]:
    final = result.get("final_opportunity") or {}
    selected = result.get("selected_supplier") or {}
    supplier_search = result.get("supplier_search") or {}
    cost = result.get("cost_breakdown") or {}
    record = build_decision_run(
        entrypoint="supply_chain_full_estimate",
        keyword=keyword,
        category=category,
        target_market="US",
        target_price=selling_price,
        decision=final.get("decision"),
        decision_label=_decision_label(final.get("decision")),
        headline=final.get("summary") or result.get("recommendation"),
        opportunity_score=final.get("opportunity_score"),
        confidence=final.get("confidence"),
        risk_gate=None,
        risk_level=None,
        evidence_summary={
            "status": "present",
            "record_count": 1,
            "real_record_count": 1 if supplier_search.get("source") in {"1688", "1688_snapshot"} else 0,
            "average_confidence": selected.get("effective_confidence") or selected.get("price_confidence") or 0,
            "tags": ["supply_chain", "cost_engine"],
        },
        evidence_record_ids=[],
        missing_data=(final.get("data_completeness") or {}).get("missing") or final.get("missing_dimensions") or [],
        next_actions=(final.get("explanation") or {}).get("next_actions") or _supply_chain_next_actions(final, selected),
        reason_codes=final.get("reason_codes") or [],
        request_params={"selling_price": selling_price, **(request_params or {})},
        module_summaries={
            "supply_chain": {
                "source": supplier_search.get("source"),
                "supplier_count": supplier_search.get("total_results") or len(supplier_search.get("suppliers") or []),
                "selected_supplier": selected.get("name"),
                "selected_price_rmb": selected.get("price_rmb"),
                "quality_score": selected.get("quality_score"),
                "effective_confidence": selected.get("effective_confidence"),
                "quality_gate": supplier_search.get("quality_gate") or {},
            },
            "profit": {
                "selling_price": cost.get("selling_price"),
                "purchase_cost": cost.get("purchase_cost"),
                "net_profit": cost.get("net_profit"),
                "profit_margin_pct": cost.get("profit_margin_pct"),
            },
        },
        source_payload={
            "cost_breakdown": cost,
            "selected_supplier": selected,
            "supplier_scoring": _compact_supplier_scoring(result.get("supplier_scoring") or []),
        },
    )
    return store.append(record)


def record_decision_run_from_risk(
    *,
    product_payload: dict,
    risk_payload: dict,
    entrypoint: str = "risk_scan",
    store: DecisionRunStore = decision_run_store,
) -> Optional[dict]:
    decision = _risk_decision(risk_payload)
    record = build_decision_run(
        entrypoint=entrypoint,
        keyword=product_payload.get("title") or product_payload.get("keyword"),
        category=product_payload.get("category"),
        target_market=product_payload.get("target_market"),
        target_price=product_payload.get("price"),
        decision=decision,
        decision_label=_decision_label(decision),
        headline=risk_payload.get("summary"),
        opportunity_score=None,
        confidence=risk_payload.get("confidence"),
        risk_gate=risk_payload.get("risk_gate"),
        risk_level=risk_payload.get("risk_level"),
        evidence_summary={
            "status": "present",
            "record_count": len(risk_payload.get("patent_matches") or []),
            "real_record_count": len(risk_payload.get("patent_matches") or []) if risk_payload.get("patent_search_performed") else 0,
            "average_confidence": risk_payload.get("confidence") or 0,
            "tags": ["risk", "patent", "compliance"],
        },
        evidence_record_ids=[],
        missing_data=_risk_missing_data(risk_payload),
        next_actions=risk_payload.get("action_items") or [],
        reason_codes=risk_payload.get("warning_flags") or [],
        request_params=product_payload,
        module_summaries={
            "risk": _compact_risk(risk_payload),
            "design_patent": _compact_design_patent(risk_payload.get("design_patent") or {}),
        },
        source_payload={
            "risk_score": risk_payload.get("risk_score"),
            "dimensions": risk_payload.get("dimensions") or {},
            "patent_matches": (risk_payload.get("patent_matches") or [])[:10],
            "risk_package_id": (risk_payload.get("risk_package") or {}).get("package_id"),
        },
    )
    return store.append(record)


def record_decision_run_from_ai_brief(
    *,
    payload: dict,
    ai_result: dict,
    mode: str,
    store: DecisionRunStore = decision_run_store,
) -> Optional[dict]:
    data = ai_result.get("data") or {}
    final = payload.get("final_opportunity") or {}
    decision = data.get("verdict") or final.get("decision")
    record = build_decision_run(
        entrypoint=f"ai_brief_{mode}",
        keyword=payload.get("keyword") or (payload.get("supplier_search") or {}).get("keyword"),
        category=payload.get("category"),
        target_market="US",
        target_price=(payload.get("cost_breakdown") or {}).get("selling_price"),
        decision=decision,
        decision_label=_decision_label(decision),
        headline=data.get("headline"),
        opportunity_score=final.get("opportunity_score"),
        confidence=ai_result.get("confidence"),
        risk_gate=final.get("risk_gate"),
        risk_level=None,
        evidence_summary={
            "status": "present",
            "record_count": 1,
            "real_record_count": 0 if ai_result.get("source") != "ai" else 0,
            "average_confidence": ai_result.get("confidence") or 0,
            "tags": ["ai_advisor", mode],
        },
        evidence_record_ids=[],
        missing_data=(final.get("data_completeness") or {}).get("missing") or [],
        next_actions=data.get("next_actions") or [],
        reason_codes=data.get("why") or ai_result.get("warnings") or [],
        request_params={"mode": mode, "cache_key": ai_result.get("cache_key")},
        module_summaries={
            "ai": {
                "source": ai_result.get("source"),
                "model": ai_result.get("model"),
                "cache_hit": ai_result.get("cache_hit"),
                "verdict": data.get("verdict"),
                "data_confidence": data.get("data_confidence"),
            },
        },
        source_payload={"ai_data": data},
    )
    return store.append(record)


def build_decision_run(
    *,
    entrypoint: str,
    keyword: Any,
    category: Any = "",
    target_market: Any = "",
    target_price: Any = None,
    decision: Any = "",
    decision_label: Any = "",
    headline: Any = "",
    opportunity_score: Any = None,
    confidence: Any = None,
    risk_gate: Any = None,
    risk_level: Any = None,
    evidence_summary: Optional[dict] = None,
    evidence_record_ids: Optional[list[str]] = None,
    missing_data: Optional[list[Any]] = None,
    next_actions: Optional[list[Any]] = None,
    reason_codes: Optional[list[Any]] = None,
    request_params: Optional[dict] = None,
    module_summaries: Optional[dict] = None,
    source_payload: Optional[dict] = None,
) -> dict:
    return {
        "schema_version": DECISION_RUN_SCHEMA_VERSION,
        "run_id": str(uuid.uuid4()),
        "created_at": now_iso(),
        "algorithm_version": settings.APP_VERSION,
        "entrypoint": str(entrypoint or "unknown"),
        "keyword": _normalize_keyword(keyword),
        "category": str(category or "general"),
        "target_market": str(target_market or "US").upper(),
        "target_price": _safe_float(target_price, None),
        "decision": str(decision or "NEEDS_DATA"),
        "decision_label": str(decision_label or _decision_label(decision)),
        "headline": str(headline or ""),
        "opportunity_score": _safe_float(opportunity_score, None),
        "confidence": _bounded_confidence(confidence),
        "risk_gate": str(risk_gate or ""),
        "risk_level": str(risk_level or ""),
        "evidence_summary": evidence_summary or {},
        "evidence_record_ids": [str(x) for x in (evidence_record_ids or []) if str(x).strip()],
        "missing_data": _compact_list(missing_data),
        "next_actions": _compact_list(next_actions),
        "reason_codes": _compact_list(reason_codes),
        "request": request_params or {},
        "module_summaries": module_summaries or {},
        "source_payload": source_payload or {},
    }


def compact_decision_run(record: dict) -> dict:
    return {
        "run_id": record.get("run_id"),
        "created_at": record.get("created_at"),
        "entrypoint": record.get("entrypoint"),
        "keyword": record.get("keyword"),
        "category": record.get("category"),
        "target_market": record.get("target_market"),
        "target_price": record.get("target_price"),
        "decision": record.get("decision"),
        "decision_label": record.get("decision_label"),
        "headline": record.get("headline"),
        "opportunity_score": record.get("opportunity_score"),
        "confidence": record.get("confidence"),
        "risk_gate": record.get("risk_gate"),
        "risk_level": record.get("risk_level"),
        "evidence_summary": record.get("evidence_summary") or {},
        "missing_data": record.get("missing_data") or [],
        "next_actions": (record.get("next_actions") or [])[:5],
        "reason_codes": (record.get("reason_codes") or [])[:8],
    }


def summarize_decision_runs(records: list[dict]) -> dict:
    if not records:
        return {
            "status": "missing",
            "total": 0,
            "decision_counts": {},
            "latest_at": None,
        }
    counts: dict[str, int] = {}
    for record in records:
        decision = str(record.get("decision") or "UNKNOWN")
        counts[decision] = counts.get(decision, 0) + 1
    return {
        "status": "present",
        "total": len(records),
        "decision_counts": counts,
        "latest_at": records[0].get("created_at"),
    }


def _compact_keyword_signal(signal: dict) -> dict:
    return {
        "source": signal.get("source"),
        "search_volume": signal.get("search_volume"),
        "competition_index": signal.get("competition_index"),
        "demand_strength": signal.get("demand_strength"),
        "top_keyword": signal.get("top_keyword"),
        "top_keyword_score": signal.get("top_keyword_score"),
    }


def _compact_competition(competition: dict) -> dict:
    return {
        "status": competition.get("status"),
        "source": competition.get("source"),
        "competition_intensity": competition.get("competition_intensity"),
        "review_barrier": competition.get("review_barrier"),
        "low_review_ratio": competition.get("low_review_ratio"),
        "top3_review_share": competition.get("top3_review_share"),
        "brand_hhi": competition.get("brand_hhi"),
        "summary": competition.get("summary"),
    }


def _compact_supply(supply: dict) -> dict:
    selected = supply.get("selected_supplier") or {}
    return {
        "status": supply.get("status"),
        "source": supply.get("source"),
        "quality_score": supply.get("quality_score") or selected.get("quality_score"),
        "selected_supplier": selected.get("name"),
        "price_rmb": selected.get("price_rmb"),
    }


def _compact_risk(risk: dict) -> dict:
    return {
        "risk_score": risk.get("risk_score"),
        "risk_level": risk.get("risk_level"),
        "risk_gate": risk.get("risk_gate"),
        "is_blocked": risk.get("is_blocked"),
        "summary": risk.get("summary"),
        "patent_search_performed": risk.get("patent_search_performed"),
    }


def _compact_design_patent(design: dict) -> dict:
    if not design:
        return {}
    return {
        "design_risk_score": design.get("design_risk_score"),
        "risk_level": design.get("risk_level"),
        "legal_status": design.get("legal_status"),
        "confidence": design.get("confidence"),
        "search_executed": design.get("search_executed"),
        "matches_count": len(design.get("matches") or []),
    }


def _compact_ai(ai: dict) -> dict:
    data = ai.get("data") or {}
    return {
        "source": ai.get("source"),
        "headline": data.get("headline"),
        "verdict": data.get("verdict"),
        "next_actions": (data.get("next_actions") or [])[:5],
    }


def _compact_product_directions(items: list[dict]) -> list[dict]:
    return [
        {
            "name": item.get("name"),
            "keyword": item.get("keyword"),
            "recommendation": item.get("recommendation"),
            "profit_margin_pct": item.get("profit_margin_pct"),
        }
        for item in items[:10]
        if isinstance(item, dict)
    ]


def _compact_supplier_scoring(items: list[dict]) -> list[dict]:
    return [
        {
            "name": item.get("name"),
            "price_rmb": item.get("price_rmb"),
            "quality_score": item.get("quality_score"),
            "price_confidence": item.get("price_confidence"),
            "excluded_reason": item.get("excluded_reason"),
            "risk_flags": item.get("risk_flags") or [],
        }
        for item in items[:20]
        if isinstance(item, dict)
    ]


def _evidence_record_ids(records: list[dict]) -> list[str]:
    ids = []
    for record in records:
        if isinstance(record, dict) and record.get("record_id"):
            ids.append(str(record["record_id"]))
    return ids


def _risk_decision(payload: dict) -> str:
    gate = str(payload.get("risk_gate") or "").upper()
    level = str(payload.get("risk_level") or "").upper()
    if payload.get("is_blocked") or gate == "BLOCKED" or level == "BLOCKED":
        return "REJECT"
    if gate in {"NEEDS_REVIEW", "HIGH_RISK"} or level == "HIGH":
        return "NEEDS_REVIEW"
    if not payload.get("patent_search_performed"):
        return "NEEDS_REVIEW"
    return "PASS"


def _risk_missing_data(payload: dict) -> list[str]:
    missing = []
    if not payload.get("patent_search_performed"):
        missing.append("正式专利检索")
    design = payload.get("design_patent") or {}
    if design and not design.get("search_executed"):
        missing.append("外观专利真实检索")
    for cert in payload.get("missing_certs") or []:
        missing.append(f"认证: {cert}")
    return missing


def _supply_chain_next_actions(final: dict, selected: dict) -> list[str]:
    actions = []
    if not selected.get("name"):
        actions.append("补充可用供应商并获取真实报价")
    if (selected.get("effective_confidence") or selected.get("price_confidence") or 0) < 0.75:
        actions.append("获取样品报价、MOQ、运费和资质证明，提高供应链可信度")
    if final.get("decision") in {"WATCH", "NEEDS_DATA", ""}:
        actions.append("补充 Amazon 需求、竞争和风险数据后重新评分")
    return actions or ["保存供应商证据并进入样品验证"]


def _decision_label(decision: Any) -> str:
    mapping = {
        "STRONG_BUY": "强推荐",
        "BUY": "可推进",
        "WATCH": "观察/补证据",
        "REJECT": "不建议",
        "NEEDS_REVIEW": "需复核",
        "PASS": "通过",
        "SCALE_READY": "可放量验证",
        "TEST_SAMPLE": "先测样",
        "NEEDS_DATA": "待补数据",
        "INSUFFICIENT_DATA": "待补数据",
        "VALIDATE": "继续验证",
        "SAMPLE": "可以打样",
        "BLOCKED": "已阻断",
        "LAUNCHED": "已上架",
    }
    return mapping.get(str(decision or "").upper(), str(decision or "待补数据"))


def _compact_list(values: Optional[list[Any]]) -> list[str]:
    result = []
    for value in values or []:
        if isinstance(value, dict):
            text = value.get("label") or value.get("reason") or value.get("summary") or value.get("key")
        else:
            text = value
        text = str(text or "").strip()
        if text and text not in result:
            result.append(text)
    return result[:30]


def _normalize_keyword(value: Any) -> str:
    return " ".join(str(value or "").strip().lower().split())


def _normalize_token(value: Any) -> str:
    return str(value or "").strip().lower()


def _safe_float(value: Any, default: Optional[float] = 0.0) -> Optional[float]:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return default
    if f != f:
        return default
    return round(f, 4)


def _bounded_confidence(value: Any) -> float:
    f = _safe_float(value, 0.0)
    if f is None:
        return 0.0
    return round(max(0.0, min(1.0, f)), 3)
