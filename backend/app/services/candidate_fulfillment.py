"""Local records only. No vendor, payment, or listing writes."""
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

Units = Annotated[int, Field(strict=True, gt=0, le=100_000_000)]
Identity = Annotated[str, Field(min_length=1, max_length=120)]


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reference: Identity


class Sample(Evidence):
    step: Literal["SAMPLE"]
    result: Literal["passed", "failed"]


class Order(Evidence):
    step: Literal["ORDER"]
    parent_id: Identity
    quantity: Units
    approval_reference: Identity


class Receipt(Evidence):
    step: Literal["PURCHASE"]
    parent_id: Identity
    quantity: Units
    rejected: int = Field(strict=True, ge=0, le=100_000_000)


class Launch(Evidence):
    step: Literal["LAUNCH"]
    parent_id: Identity
    quantity: Units
    seller_sku: Identity
    listing_asin: str = Field(pattern=r"^[A-Z0-9]{10}$")


STEP = TypeAdapter(Annotated[Union[Sample, Order, Receipt, Launch], Field(discriminator="step")])
PARENT = {"ORDER": "SAMPLE", "PURCHASE": "ORDER", "LAUNCH": "PURCHASE"}


def _order_basis(project, quantity):
    from app.services.candidate_project_service import find_project_quote, quote_qualification_issues
    cost = project["sections"]["cost"]
    assessment = project["system_assessment"]
    checks = assessment["evidence_gate"]["checks"]
    if (assessment["decision"] != "SAMPLE" or assessment["hard_blockers"]
            or checks.get("formal_cost", {}).get("status") != "passed"
            or (project.get("user_decision") or {}).get("decision") in {"REJECT", "WATCH"}):
        raise ValueError("当前需求、报价、成本、风险或人工决定未通过，请先在候选概览核对")
    plan = cost.get("first_order") or {}
    if plan.get("requested_order_units") != quantity or plan.get("budget_status") != "within_budget":
        raise ValueError("数量必须与预算内的已核对首单测算一致，请按实际数量重新测算")
    quote = find_project_quote(project, cost.get("quote_id"))
    inputs = cost["inputs_snapshot"]
    if not quote or quote_qualification_issues(quote, inputs["product_cost"], inputs["moq"],
                                               inputs.get("fx_context"), order_units=quantity):
        raise ValueError("需提供有效的同规格、同数量档报价及汇率")
    total = (Decimal(str(quote["quoted_price"])) * quantity).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
    return dict(quote_id=quote["quote_id"], supplier=quote["supplier_name"], currency=quote["quote_currency"],
                unit_price=quote["quoted_price"], goods_total=float(total), capital_usd=plan["capital_required"],
                cost_calculated_at=cost["calculated_at"], assessment_id=assessment["assessment_id"])


def validate_step(project, record):
    """Called under the candidate write lock, after request replay and revision checks."""
    data, kind = record["data"], record["type"]
    if "step" not in data:
        return  # Existing free-form history is never a verified parent.
    try:
        event = STEP.validate_python(data)
    except ValidationError as exc:
        raise ValueError("请核对执行类型、单据、数量、验收结果及上架标识") from exc
    if event.step != kind or not record["request_id"] or not record["notes"].strip():
        raise ValueError("执行步骤须与记录类型一致，并填写核对说明及请求编号")
    if not record["scope"].get("source_identity"):
        raise ValueError("请先绑定货源、规格和销售单位")
    if datetime.fromisoformat(record["occurred_at"]) > datetime.fromisoformat(record["created_at"]):
        raise ValueError("执行时间不能晚于登记时间")
    rows = [r for r in project["execution_records"] if r.get("fulfillment")]
    if any(r["type"] == kind and r["fulfillment"]["reference"].casefold() == event.reference.casefold() for r in rows):
        raise ValueError("此类单据编号已登记，请核对已有记录")
    facts = event.model_dump()
    if kind == "SAMPLE":
        return facts
    parent = next((r for r in rows if r["record_id"] == event.parent_id), None)
    if not parent or parent["type"] != PARENT[kind] or parent["scope"] != record["scope"]:
        raise ValueError("上一步单据不属于当前候选、货源或规格")
    if datetime.fromisoformat(record["occurred_at"]) < datetime.fromisoformat(parent["occurred_at"]):
        raise ValueError("本步发生时间不能早于上一步")
    prior = parent["fulfillment"]
    if kind == "ORDER":
        if any(r["type"] == "ORDER" and r["fulfillment"]["approval_reference"].casefold()
               == event.approval_reference.casefold() for r in rows):
            raise ValueError("同一审批凭据不能重复登记采购")
        if prior["result"] != "passed":
            raise ValueError("样品未通过验收")
        facts.update(_order_basis(project, event.quantity))
        return facts
    allocated = sum(r["fulfillment"]["quantity"] for r in rows
                    if r["fulfillment"].get("parent_id") == event.parent_id)
    if allocated + event.quantity > prior["quantity"] - prior.get("rejected", 0):
        raise ValueError("累计数量超过上一步可用数量")
    if kind == "PURCHASE":
        if event.rejected > event.quantity:
            raise ValueError("拒收数量不能超过到货数量")
        facts["accepted"] = event.quantity - event.rejected
    else:
        order = next(r["fulfillment"] for r in rows if r["record_id"] == prior["parent_id"])
        current = _order_basis(project, order["quantity"])
        if current["quote_id"] != order["quote_id"] or current["unit_price"] != order["unit_price"]:
            raise ValueError("当前利润测算与采购引用的报价不一致")
        facts["order_id"] = prior["parent_id"]
    return facts
