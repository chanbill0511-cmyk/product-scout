from datetime import date, timedelta
from types import SimpleNamespace
import pytest
from app.services.keyword_outlook import outlook, evidence_matrix


def test_13_completed_weeks_and_matching_year_with_real_zero():
    current=date(2026,12,6)
    rows=[SimpleNamespace(date=current-timedelta(weeks=i),value=100 if i==0 else 30 if i<=13 else 20 if i<=26 else 15) for i in range(105)]
    result=outlook(rows,today=current)
    assert result["change"]==50 and result["yoy"]==100 and len(result["points"])==104
    assert result["current"]["end"]=="2026-12-05" and len(result["months"])==12
    rows[1].value=0
    assert outlook(rows,today=current)["current"]["weeks"]==13
    assert outlook(rows[2:],today=current)["change"] is None
    for r in rows[14:27]:
        r.value=0
    assert outlook(rows,today=current)["change"] is None


@pytest.mark.asyncio
async def test_matrix_preserves_observed_zero_and_does_not_borrow_from_root(monkeypatch):
    from app.services import keyword_opportunity_service as service, market_import_service
    async def load(term,**kw):
        assert kw==dict(platform="amazon",marketplace="US")
        if term=="dog bowls":
            return dict(traffic_keywords=[dict(keyword=term,search_volume=0,cpc=0)],
                traffic_evidence_id="record1",traffic_captured_at="2026-12-01T00:00:00Z")
    monkeypatch.setattr(service,"load_competitor_evidence",load)
    monkeypatch.setattr(market_import_service.market_import_store,"list",lambda *_:[])
    data=await evidence_matrix("dog bowls",["travel dog bowls"],5)
    first, second=data["items"]
    assert first["search_volume"]==0 and first["cpc"]==0 and second["search_volume"] is None
    assert first["field_evidence"]["search_volume"]["captured_at"] and not data["ranked"]
    assert all(r["opportunity_score"] is None and r["rank"] is None for r in data["items"])


@pytest.mark.asyncio
async def test_rank_only_complete_same_period_groups(monkeypatch):
    from app.services import keyword_opportunity_service as service, market_import_service, amazon_keyword_reports, opportunity_radar_service as radar
    async def load(term,**kw):
        return dict(traffic_keywords=[dict(keyword=term,cpc=1.2)],competitors=[{}],
                    traffic_evidence_id="t",competition_evidence_id="c",traffic_captured_at="2026-11-01",competition_captured_at="2026-11-01")
    monkeypatch.setattr(service,"load_competitor_evidence",load)
    monkeypatch.setattr(market_import_service.market_import_store,"list",lambda _,key:key)
    monkeypatch.setattr(radar,"build_market_capacity_card",lambda *_:{})
    monkeypatch.setattr(radar,"_competition_intensity_from_report",lambda *_:25)
    def extracted(term):
        return {"trend_series":[dict(source="SQP" if term!="other" else "POE", grain="MONTH",points=[
            dict(start=f"2026-0{i}-01",end=f"2026-0{i}-28",value=i*200,conflict=False,gap_before=False,
                 sources=[dict(report_date="2026-11-01")]) for i in range(1,4)])]}
    monkeypatch.setattr(amazon_keyword_reports,"keyword_report_evidence",extracted)
    good=await evidence_matrix("dog bowls",["travel dog bowls"],5)
    assert good["ranked"] and {r["rank"] for r in good["items"]}=={1,2}
    bad=await evidence_matrix("dog bowls",["other"],5)
    assert not bad["ranked"] and all(r["rank"] is None for r in bad["items"])


def test_no_synthetic_google_fallback_and_keep_previous_on_error(tmp_path,monkeypatch):
    from app.services import keyword_outlook as module, integration_runtime_service as policy
    from app.integrations.google_trends import trends_fetcher
    from app.core.selection_db import SelectionDB
    monkeypatch.setattr(module,"SelectionDB",lambda:SelectionDB(tmp_path/"outlook.db"))
    monkeypatch.setattr(policy,"external_calls_disabled",lambda:False)
    today=module.datetime.now(module.PACIFIC).date()
    week=today-timedelta(days=(today.weekday()+1)%7)
    rows=[SimpleNamespace(date=week-timedelta(weeks=i),value=12) for i in range(105)]
    monkeypatch.setattr(trends_fetcher,"fetch",lambda *a,**k:rows)
    saved=module.google_history("spice rack",refresh=True)
    monkeypatch.setattr(trends_fetcher,"fetch",lambda *a,**k:None)
    failed=module.google_history("spice rack",refresh=True)
    assert failed["state"]=="unavailable" and failed["snapshot"]==saved["snapshot"]
    assert module.google_history("other",refresh=True)["snapshot"] is None
