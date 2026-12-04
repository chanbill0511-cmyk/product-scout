"""Explain the candidate's recorded evidence and conditions without a model call."""

QUESTIONS = {
    "amazon_demand": "哪个美国站细分市场和报告周期能够核实需求？",
    "amazon_gap_or_competition": "哪些直接竞品与方案规格和件数一致，有什么明确的市场缺口？",
    "supplier_match": "供应商能否按当前销售单位提供完整规格、样品和书面报价？",
    "supplier_freshness": "报价及该数量档是否仍有效？",
    "formal_cost": "哪些费用、汇率或报价条件仍需确认？",
    "pessimistic_profit": "售价降低或成本上升时，能否通过改规格、控成本或调数量保持正利润？",
    "cash_pressure": "达到有效起订和样品要求后，首单资金是否在预算内？",
    "return_risk_review": "怎样在样品上复核已知退货主题对应的问题？",
    "risk_review": "当前方案还有哪些平台、知识产权或合规事项未复核？",
}


def build_decision_brief(digest):
    support, concerns, inquiry = [], [], []
    gaps = digest.get("readiness_gaps") or []
    demand_needs_review = any(gap.get("key") == "amazon_demand" and gap.get("status") != "passed" for gap in gaps)

    def explain(destination, text, fact):
        destination.append({"text": text, "cited_fact_ids": [fact["fact_id"]]})

    seen = set()
    inquiry_topics = {}
    for fact in digest.get("facts") or []:
        field, value = fact["field"], fact.get("value")
        if field in seen or value is None:
            continue
        seen.add(field)
        if (field in {"demand.SEARCH_VOLUME", "demand.UNITS_SOLD", "demand.CONVERSION_RATE"}
                and fact["is_scoring_eligible"] and value > 0 and not demand_needs_review):
            explain(support, "当前范围已有可核对的需求观察。", fact)
        elif field == "plan.comparable_quote_over_limit":
            destination, text = (concerns, "已核对的报价超过当前测算的采购上限。") if value else (support, "已核对的报价落在当前测算的采购上限内。")
            explain(destination, text, fact)
        elif field == "cost.pessimistic.profit_margin_pct" and value <= 0:
            explain(concerns, "悲观情景未得到正利润，需要复算或调整方案。", fact)
        elif field == "cash.budget_shortfall" and value > 0:
            explain(concerns, "当前首单情景有资金缺口。", fact)
        elif field == "quote.moq":
            explain(inquiry, "请确认每销售单位的报价、有效起订量、阶梯数量及报价有效期。", fact)
        elif field.startswith("research.review."):
            topic = " ".join(str(value).casefold().split())
            if topic not in inquiry_topics:
                explain(inquiry, f"针对「{value}」，请说明当前规格和可提供的样品验证方式。", fact)
                inquiry_topics[topic] = inquiry[-1]
            elif len(inquiry_topics[topic]["cited_fact_ids"]) < 4:
                inquiry_topics[topic]["cited_fact_ids"].append(fact["fact_id"])
        elif field == "research.fee_reference_historical" and value == 1:
            explain(concerns, "参考费用已过有效期，复算前请更新。", fact)
        elif field == "research.peer_price_unavailable" and value > 0:
            explain(concerns, "部分已核对竞品没有可用报价，价格对照覆盖有限。", fact)

    questions = []
    for gap in gaps:
        if gap.get("status") == "passed":
            continue
        key = gap.get("key")
        label = gap.get("label")
        if key in QUESTIONS or label:
            questions.append(QUESTIONS.get(key) or f"需要怎样核对「{label}」？")
    return {"support": support[:3], "concerns": concerns[:4], "questions": list(dict.fromkeys(questions))[:5],
            "inquiry_draft": inquiry[:4]}


def decision_review_reasons(previous, current):
    if previous.get("scope") != current.get("scope"):
        return [{"key": "evidence_scope", "status": "changed", "label": "选品范围变更，请重新复核证据摘要"}]
    reasons = []
    old_gaps = {gap["key"]: gap["status"] for gap in previous.get("readiness_gaps") or []}
    for gap in current.get("readiness_gaps") or []:
        if gap["status"] != "passed" and old_gaps.get(gap["key"]) != gap["status"]:
            reasons.append({"key": gap["key"], "status": gap["status"], "label": f"新增需核对项：{gap['label']}"})

    def conditions(digest):
        values = {fact["field"]: fact.get("value") for fact in digest.get("facts") or []}
        margin = values.get("cost.pessimistic.profit_margin_pct")
        shortfall = values.get("cash.budget_shortfall")
        return {"pessimistic_margin": margin <= 0 if margin is not None else None,
                "budget_shortfall": shortfall > 0 if shortfall is not None else None,
                "over_limit": values.get("plan.comparable_quote_over_limit"),
                "reference_fee_stale": values.get("research.fee_reference_historical")}

    old, new = conditions(previous), conditions(current)
    labels = {"pessimistic_margin": "悲观情景是否盈利的判断变了", "budget_shortfall": "首单资金是否有缺口的判断变了",
              "over_limit": "报价是否超过采购上限的判断变了", "reference_fee_stale": "参考费用有效期状态变了"}
    for key, label in labels.items():
        if old[key] is not None and new[key] != old[key]:
            reasons.append({"key": key, "status": "changed", "label": label})
    return reasons[:4]
