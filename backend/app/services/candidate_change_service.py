"""Pure, scope-bound candidate facts and conservative comparisons.

No persistence, clocks, network, assessment recalculation or trend inference.
A fact identifier binds the archived content; basis keys describe comparability.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date
from decimal import Decimal, InvalidOperation
import hashlib
import json
import math
import re

from app.services.candidate_decision_brief import build_decision_brief


DIGEST_SCHEMA = "candidate_evidence.v1"
CHANGES_SCHEMA = "candidate_changes.v1"
LIMITATIONS = [
    "仅比较当前选品范围内已归档的证据；零值和未知值分别保留。",
    "报告值、人工记录与计划测算均保留来源；变化不代表趋势、因果或未来销量。",
    "竞品汇总缺少固定样本身份，不能据此认定市场价格或竞争程度发生变化。",
]
UNITS = {"SEARCH_VOLUME": "searches", "SEARCH_FREQUENCY_RANK": "rank",
         "UNITS_SOLD": "units", "CONVERSION_RATE": "ratio"}
LABELS = {"SEARCH_VOLUME": "报告搜索量", "SEARCH_FREQUENCY_RANK": "搜索频率排名",
          "UNITS_SOLD": "报告销量", "CONVERSION_RATE": "报告转化率"}


def _hash(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()[:24]


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = Decimal(str(value))
        result = float(parsed) if parsed.is_finite() else None
        return result if result is not None and math.isfinite(result) else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def _ref(kind, identity, label):
    return [{"kind": kind, "id": identity, "label": label}] if isinstance(identity, str) and identity else []


def _source(raw):
    return raw if raw in {"OBSERVED", "DERIVED", "INFERRED", "UNKNOWN"} else "UNKNOWN"


def _scope(project):
    # Lazy import keeps this pure module safe for the store/router import graph.
    from app.services.candidate_project_service import project_evidence_scope
    return project_evidence_scope(project)


def _fact(domain, field, label, value, unit, source, eligible, captured_at, period, basis, refs):
    source = _source(source)
    result = {
        "domain": domain, "field": field, "label": label, "value": value, "unit": unit,
        "source_type": source, "is_scoring_eligible": eligible is True and source in {"OBSERVED", "DERIVED"} and value is not None,
        "captured_at": captured_at or None, "period": period or None,
        "basis_key": "basis_" + _hash(basis), "evidence_refs": refs,
    }
    return {"fact_id": "fact_" + _hash(result), **result}


def _normalized(value):
    return " ".join(str(value or "").casefold().split())


def _concept_facts(project, scope):
    current = project.get("concept_economics") or {}
    origin = project.get("opportunity_origin") or {}
    if current.get("state") != "current" or origin.get("candidate_scope") != scope:
        return []
    facts = []
    basis = {"scope": scope, "version": current.get("version_id")}
    scenario = current.get("scenario") or {}
    for key, label, unit in (("purchase_limit_usd", "10% 目标利润率采购上限", "USD/sales_unit"),
                             ("quote_over_limit", "已核对的报价超过采购上限", "flag")):
        value = scenario.get(key)
        if value is not None:
            facts.append(_fact("research", "plan.comparable_quote_over_limit" if key == "quote_over_limit" else "plan.purchase_ceiling",
                               label, int(value) if key == "quote_over_limit" else value, unit, "INFERRED", False,
                               scenario.get("observed_at"), None, basis,
                               _ref("profit_scenario", origin.get("conversion_id"), "当前利润与首单预算")))

    def research_ref(identity, label):
        return [{**ref, "opportunity_id": origin["opportunity_id"]} for ref in _ref("opportunity_research", identity, label)]

    for row in (current.get("prices") or [])[:8]:
        if row.get("price_min_usd") is None:
            continue
        asin = row["asin"]
        facts.append(_fact("research", f"research.peer_price.{asin}",
                           f"{asin} {'历史' if row.get('state') == 'historical' else '观察'}报价下限（不含运费）",
                           row["price_min_usd"], "USD/listing", "OBSERVED", False, row.get("observed_at"), None,
                           {**basis, "asin": asin}, research_ref(row.get("snapshot_id"), "竞争报价出处")))
    prices = current.get("prices") or []
    if prices:
        unavailable = sum(row.get("state") in {"unavailable", "unqueried", "no_price"} for row in prices)
        if unavailable:
            facts.append(_fact("research", "research.peer_price_unavailable", "未取得报价的可比竞品", unavailable,
                               "listings", "DERIVED", False, current.get("captured_at"), None, basis,
                               _ref("concept_economics", origin.get("conversion_id"), "当前方案报价对照")))
    fee = current.get("fee_reference")
    if fee:
        refs = research_ref(fee.get("snapshot_id"), "参考费用原始估算")
        facts.append(_fact("research", "research.fee_reference", "参考 ASIN 的平台费用估算", fee["amount_usd"],
                           "USD/sales_unit", "INFERRED", False, fee.get("observed_at"), None, basis, refs))
        facts.append(_fact("research", "research.fee_reference_historical", "参考费用已过期", int(fee["historical"]),
                           "flag", "DERIVED", False, fee.get("observed_at"), None, basis, refs))
    for cue in ((origin.get("concept_snapshot") or {}).get("topic_evidence") or [])[:10]:
        topic = cue.get("topic") or {}
        if topic.get("sentiment") != "negative" or topic.get("entity_type") != "asin" or not topic.get("topic_id") or not topic.get("topic"):
            continue
        facts.append(_fact("research", f"research.review.{topic['topic_id']}", f"{topic.get('entity_id', '')} 评价研究线索",
                           topic["topic"][:150], "topic", "OBSERVED", False, None, None,
                           {**basis, "asin": topic.get("entity_id")}, research_ref(cue.get("snapshot_id"), "评价主题出处")))
    return facts


def _digest(project, scope, snapshot=None):
    assessment = (snapshot or project).get("system_assessment") or {}
    gate = assessment.get("evidence_gate") or {}
    sections = (snapshot or project).get("sections") or {}
    market = sections.get("market") or {}
    facts = []
    snapshot_id = (snapshot or {}).get("snapshot_id")
    if not snapshot_id:
        snapshot_id = next((s.get("snapshot_id") for s in reversed(project.get("decision_snapshots") or [])
                            if (s.get("system_assessment") or {}).get("assessment_id") == assessment.get("assessment_id")), None)
    if not snapshot_id and snapshot is None:
        # A read may re-evaluate time-sensitive gates without writing a new snapshot.
        # Cite only the exact archived cost, never borrow an old evaluation outcome.
        current_cost = sections.get("cost") or {}
        snapshot_id = next((s.get("snapshot_id") for s in reversed(project.get("decision_snapshots") or [])
                            if current_cost and current_cost.get("scope") == scope
                            and ((s.get("system_assessment") or {}).get("evaluation_context") or {}).get("candidate_scope") == scope
                            and (s.get("sections") or {}).get("cost") == current_cost), None)
    snapshot_refs = _ref("assessment_snapshot", snapshot_id, "测算与评估快照")

    bindings = [x for x in market.get("market_import_bindings") or [] if x.get("scope") == scope]
    traffic = next((x for x in bindings if x.get("binding_id") == gate.get("active_traffic_binding_id")), None)
    demand = next((x for x in market.get("demand_bundles") or []
                   if x.get("scope") == scope and x.get("bundle_id") == gate.get("active_demand_bundle_id")), None)
    if traffic or demand:
        selected = traffic or demand
        metric = selected.get("metric") if traffic else selected.get("observations")
        metric = metric or {}
        name = metric.get("metric")
        if name in UNITS:
            source = metric.get("source_type") if traffic else selected.get("source_type")
            eligible = metric.get("is_scoring_eligible") if traffic else selected.get("is_scoring_eligible")
            refs = (_ref("market_binding", selected.get("binding_id"), "导入资料绑定")
                    + _ref("market_import", selected.get("import_id"), selected.get("display_name") or "报告原件")) if traffic else _ref("demand_bundle", selected.get("bundle_id"), "需求核验记录")
            basis = {"scope": scope, "metric": name, "unit": metric.get("unit") or UNITS[name],
                     "source_type": _source(source), "data_mode": selected.get("data_mode"),
                     "method": _normalized(selected.get("source_reference") if traffic else selected.get("reference")),
                     "platform": selected.get("platform") if traffic else selected.get("source"),
                     "parser_version": selected.get("parser_version")}
            facts.append(_fact("market", "demand." + name, LABELS[name], _number(metric.get("value")),
                               metric.get("unit") or UNITS[name], source, eligible, selected.get("captured_at"),
                               selected.get("period") if traffic else metric.get("period"), basis, refs))
    elif gate.get("active_opportunity_snapshot_id"):
        official_id = gate["active_opportunity_snapshot_id"]
        official = next((x for x in (project.get("amazon_official") or {}).get("opportunity_explorer_snapshots") or []
                         if x.get("snapshot_id") == official_id and x.get("marketplace") == scope.get("marketplace")
                         and x.get("candidate_scope") == scope), None)
        if official:
            demand_check = (gate.get("checks") or {}).get("amazon_demand") or {}
            official_eligible = demand_check.get("status") == "passed" and demand_check.get("snapshot_id") == official_id
            for key, name in (("search_volume", "SEARCH_VOLUME"), ("units_sold", "UNITS_SOLD"), ("conversion_rate", "CONVERSION_RATE")):
                if key not in (official.get("metrics") or {}):
                    continue
                facts.append(_fact("market", "demand." + name, LABELS[name], _number(official["metrics"][key]),
                                   UNITS[name], "DERIVED", official_eligible, official.get("captured_at"), None,
                                   {"scope": scope, "source": official.get("source_type"), "niche_id": official.get("niche_id"),
                                    "metric": key, "parser_version": official.get("parser_version")},
                                   _ref("amazon_official_snapshot", official_id, "官方导出资料快照")))

    competition = next((x for x in bindings if x.get("binding_id") == gate.get("active_competition_binding_id")), None)
    if competition:
        report = competition.get("competition_summary") or {}
        refs = _ref("market_binding", competition.get("binding_id"), "竞品资料绑定") + _ref("market_import", competition.get("import_id"), competition.get("display_name") or "竞品报告原件")
        for key, label, unit in (("avg_price", "竞品样本平均售价", (report.get("price_currency") or "UNKNOWN") + "/listing"),
                                 ("avg_review_count", "竞品样本平均评论数", "reviews"),
                                 ("sample_size", "竞品样本数", "listings")):
            if key in report:
                facts.append(_fact("market", "competition." + key, label, _number(report[key]), unit,
                                   report.get("source_type"), report.get("is_scoring_eligible"), competition.get("captured_at"),
                                   competition.get("period"),
                                   {"scope": scope, "unit": unit, "method": competition.get("source_reference"),
                                    "input_source_types": report.get("input_source_types"), "cohort": "unproven"}, refs))

    # Use the latest recorded quotation; never search backwards for a more favourable price.
    from app.services.candidate_project_service import _is_identified_quote
    quote = next((x for x in reversed((sections.get("supply_chain") or {}).get("supplier_confirmations") or [])
                  if x.get("scope") == scope and x.get("quote_id") and _is_identified_quote(x)), None)
    if quote:
        refs = _ref("supplier_quote", quote["quote_id"], "供应商报价确认")
        for key, label, unit in (("quoted_price", "供应商报价", quote["quote_currency"] + "/sales_unit"),
                                 ("moq", "供应商起订量", "units")):
            facts.append(_fact("supply", "quote." + key, label, _number(quote.get(key)), unit, "OBSERVED", True,
                               quote.get("quoted_at"), None,
                               {"scope": scope, "supplier": _normalized(quote.get("supplier_name")),
                                "offer_id": quote.get("offer_id"), "unit": unit, "variant": quote.get("variant"),
                                "sales_unit": quote.get("quote_sales_unit"),
                                "price_moq": _number(quote.get("moq")) if key == "quoted_price" else None}, refs))

    cost = sections.get("cost") or {}
    if cost.get("scope") == scope and cost.get("scenarios") and snapshot_refs:
        # All outputs depend on future-price/cost assumptions, even with verified input fees.
        basis = {"scope": scope, "currency": "USD", "sales_unit": (scope.get("source_identity") or {}).get("sales_unit"),
                 "calculation_version": cost.get("calculation_version")}
        for scenario, prefix in (("base", "基准"), ("pessimistic", "悲观")):
            for key, label, unit in (("net_profit_per_unit", "单销售单位计划利润", "USD/sales_unit"),
                                     ("profit_margin_pct", "计划利润率", "percent")):
                values = (cost.get("scenarios") or {}).get(scenario) or {}
                if key in values:
                    facts.append(_fact("plan", "cost." + scenario + "." + key, prefix + label, _number(values[key]), unit,
                                       "INFERRED", False, cost.get("calculated_at"), None, basis, snapshot_refs))
        for key, label, unit in (("capital_required", "首单计划资金", "USD"), ("budget", "首单预算", "USD"),
                                 ("budget_shortfall", "首单资金缺口", "USD"), ("requested_order_units", "首单计划数量", "units")):
            values = cost.get("first_order") or {}
            if key in values:
                facts.append(_fact("plan", "cash." + key, label, _number(values[key]), unit, "INFERRED", False,
                                   cost.get("calculated_at"), None, basis, snapshot_refs))

    review = next((x for x in reversed((sections.get("risk") or {}).get("manual_reviews") or [])
                   if x.get("scope") == scope and x.get("review_id")), None)
    if review:
        for key, label in (("patent", "专利人工复核"), ("trademark", "商标人工复核"),
                           ("compliance", "合规人工复核"), ("platform", "平台限制人工复核")):
            check = (review.get("checks") or {}).get(key) or {}
            if check:
                value = check.get("result") if check.get("result") in {"CLEARED", "BLOCKED", "NEEDS_REVIEW"} else None
                facts.append(_fact("risk", "risk." + key, label, value, "review_result", "INFERRED", False,
                                   review.get("reviewed_at"), None, {"scope": scope, "check": key},
                                   _ref("risk_review", review["review_id"], label + "依据")))
    return {
        "schema": DIGEST_SCHEMA, "project_id": project.get("project_id"), "revision": project.get("revision"),
        "assessment_id": assessment.get("assessment_id"), "scope": deepcopy(scope), "facts": facts,
        "readiness_gaps": deepcopy(assessment.get("readiness_gaps") or gate.get("readiness_gaps") or []),
        "limitations": list(LIMITATIONS) + ["事实的来源资格不代表全部门禁通过；以冻结评估中的缺口为准。", "利润和资金为计划测算；人工风险结论为待持续核验的判断，不是认证结论。"],
    }


def build_evidence_digest(project):
    """Return a whitelist of the current active evidence without refreshing it."""
    scope = _scope(project)
    digest = _digest(project, scope)
    digest["facts"].extend(_concept_facts(project, scope))
    digest["decision_brief"] = build_decision_brief(digest)
    return deepcopy(digest)


def _period_kind(value):
    """Only explicit calendar months or equal-length ISO date ranges are comparable."""
    value = str(value or "").strip()
    match = re.fullmatch(r"(\d{4})-(\d{2})", value)
    if match:
        try:
            date(int(match[1]), int(match[2]), 1)
            return ("month",)
        except ValueError:
            return None
    match = re.fullmatch(r"(\d{4}-\d{2}-\d{2})\s*(?:/|~|至|to)\s*(\d{4}-\d{2}-\d{2})", value)
    if match:
        try:
            span = (date.fromisoformat(match[2]) - date.fromisoformat(match[1])).days
            return ("days", span + 1) if span >= 0 else None
        except ValueError:
            return None
    return None


def _signature(fact):
    # A newer capture of identical values alone is not a change in market conditions.
    return {key: fact.get(key) for key in ("field", "value", "unit", "source_type", "is_scoring_eligible", "basis_key", "period")}


def _classify(before, after):
    if before is None or after is None or before["value"] is None or after["value"] is None:
        return "not_comparable", None, ["VALUE_MISSING"], ["新增、移除或未知值不能计算变化幅度；零值仍作为已记录值。"]
    if before["unit"] != after["unit"] or before["basis_key"] != after["basis_key"]:
        return "not_comparable", None, ["BASIS_CHANGED"], ["来源方法、规格、供应商、起订数量条件、单位或计算口径不同，不能直接比较。"]
    domain = after["domain"]
    if domain == "plan":
        status, code, message = "plan_change", "PLAN_ONLY", "计划输入或测算结果发生变化，不代表已经实现的利润或资金支出。"
    elif domain == "risk" or not before["is_scoring_eligible"] or not after["is_scoring_eligible"]:
        return "research_change", None, ["RESEARCH_ONLY"], ["人工判断或未通过证据资格的资料变化，只作为后续核验线索。"]
    elif after["field"].startswith("competition."):
        return "not_comparable", None, ["COHORT_UNPROVEN"], ["前后竞品样本身份未固定，汇总值变化不能解释为市场变化。"]
    elif domain == "market":
        if _period_kind(before["period"]) is None or _period_kind(before["period"]) != _period_kind(after["period"]):
            return "not_comparable", None, ["PERIOD_UNPROVEN"], ["报告周期不明确或长度口径不同，无法比较变化幅度。"]
        status, code, message = "observed_change", "REPORT_VALUES_ONLY", "同口径报告值有变化；不同周期仍可能受季节性影响，未推断趋势或因果。"
    else:
        status, code, message = "observed_change", "RECORDED_QUOTE_ONLY", "同规格、同供应商记录报价有变化；需按报价日期重新确认有效性。"
    a, b = _number(before["value"]), _number(after["value"])
    delta = float(Decimal(str(b)) - Decimal(str(a))) if a is not None and b is not None else None
    return status, delta, [code], [message]


def build_candidate_changes(project):
    current = build_evidence_digest(project)
    current_map = {f["field"]: f for f in current["facts"] if f["domain"] != "research"}
    current_signature = {k: _signature(v) for k, v in current_map.items()}
    baseline = None
    before_map = {}
    for snapshot in reversed(project.get("decision_snapshots") or []):
        assessment = snapshot.get("system_assessment") or {}
        historical_scope = (assessment.get("evaluation_context") or {}).get("candidate_scope")
        if historical_scope != current["scope"] or assessment.get("assessment_id") == current["assessment_id"]:
            continue
        previous = _digest(project, historical_scope, snapshot)
        candidate_map = {f["field"]: f for f in previous["facts"]}
        if {k: _signature(v) for k, v in candidate_map.items()} != current_signature:
            baseline, before_map = snapshot, candidate_map
            break
    items = []
    if baseline:
        for field in sorted(set(before_map) | set(current_map)):
            before, after = before_map.get(field), current_map.get(field)
            if before is not None and after is not None and _signature(before) == _signature(after):
                continue
            fact = after or before
            status, delta, codes, reasons = _classify(before, after)
            items.append({
                "change_id": "change_" + _hash({"before": before, "after": after}),
                "domain": fact["domain"], "field": field, "label": fact["label"], "before": before, "after": after,
                "status": status, "delta": delta, "reason_codes": codes, "reason_messages": reasons,
            })
    return {
        "schema": CHANGES_SCHEMA, "project_id": project.get("project_id"), "revision": project.get("revision"),
        "scope": current["scope"], "before_snapshot_id": (baseline or {}).get("snapshot_id"),
        "after_assessment_id": current["assessment_id"], "items": items,
        "decision_brief": current["decision_brief"],
        "brief_facts": [fact for fact in current["facts"] if fact["fact_id"] in {
            identity for section in ("support", "concerns", "inquiry_draft")
            for note in current["decision_brief"][section] for identity in note["cited_fact_ids"]}],
        "limitations": list(LIMITATIONS) + ([] if baseline else ["尚无同一选品范围内不同内容的历史基线。"]),
    }
