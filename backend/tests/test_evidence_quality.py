from copy import deepcopy
from datetime import datetime, timezone
import pytest
from pydantic import ValidationError

from app.schemas.opportunity import OpportunityDemandCreate, OpportunityQuoteCreate
from app.services.evidence_quality import demand_problem, review_opportunity
from app.services.market_opportunity_service import opportunity_storage_payload


@pytest.mark.parametrize("reference", ["Amazon US bought in past month", "亚马逊购买徽标 3K+", "Google Trends US", "Amazon BSR", "目录商品数"])
def test_manual_proxy_cannot_be_quantitative(reference):
    record = dict(request_id="a",summary="已记录页面数据",source_reference=reference,metric="UNITS_SOLD",
                  data_mode="observed",period="2026-11",value=3000,captured_at=datetime.now(timezone.utc))
    with pytest.raises(ValidationError):
        OpportunityDemandCreate(**record)
    assert demand_problem({"reference":reference, "observations":record})
    assert OpportunityDemandCreate(**{**record,"data_mode":"estimated"})


def test_old_facts_preserved_without_granting_eligibility():
    historic = dict(demand_evidence=[dict(metric="UNITS_SOLD",value=3000,summary="近月购买3000+件，成本暂按估算",
        is_demand_evidence=True)], concepts=[dict(current_version_id="v",versions=[dict(version_id="v",
        name="硅胶沥水垫",reference_snapshots=[dict(asin="B012345678",note="石材款")])])],
        sourcing_matches=[dict(match_status="confirmed",quotes=[dict(match_confirmed=True)])])
    view=deepcopy(historic)
    review_opportunity(view)
    assert {r["code"] for r in view["evidence_review"]} == {"demand","quote","match","estimate","benchmark"}
    assert not view["demand_evidence"][0]["is_demand_evidence"]
    assert not view["sourcing_matches"][0]["quotes"][0]["match_confirmed"]
    assert opportunity_storage_payload(view)==historic


def test_listing_price_is_not_a_quote():
    record = dict(request_id="q",supplier_name="Supplier",quoted_price=12,quote_currency="CNY",moq=100,
        quantity_min=100,quoted_at=datetime.now(timezone.utc),quote_reference="商品列表价",match_confirmed=True,
        quote_sales_unit={"label":"套","units_per_sale":1},reason="已核对规格",sku_id="SKU1",
        freight_terms="included",quote_source="supplier_written")
    with pytest.raises(ValidationError):
        OpportunityQuoteCreate(**record)
    assert OpportunityQuoteCreate(**{**record,"quote_reference":"合同编号 A-100"}).match_confirmed
