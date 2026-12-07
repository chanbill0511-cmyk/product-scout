"""US keyword evidence and weekly seasonality. Never substitute simulated observations."""
from datetime import date, datetime, timezone, timedelta
from hashlib import sha256
from statistics import mean
from math import isfinite
from zoneinfo import ZoneInfo

from app.core.selection_db import SelectionDB

NS = "google_weekly_outlook"
PACIFIC = ZoneInfo("America/Los_Angeles")


def outlook(points, today=None):
    today = today or datetime.now(PACIFIC).date()
    end = today - timedelta(days=(today.weekday()+1)%7 + 7)
    series = {}
    for point in points:
        day = point.date
        if day.weekday() != 6 or day > end:
            continue
        if day in series or not isfinite(point.value) or not 0 <= point.value <= 100:
            raise ValueError("Invalid weekly observation")
        series[day] = point.value
    def window(offset, count):
        dates = [end - timedelta(weeks=i) for i in range(offset+count-1,offset-1,-1)]
        values = [series[d] for d in dates if d in series]
        return dict(start=dates[0].isoformat(),end=(dates[-1]+timedelta(days=6)).isoformat(),
                    weeks=len(values),average=round(mean(values),4) if len(values)==count else None)
    def growth(new, base):
        return round((new/base-1)*100,1) if new is not None and base else None
    current, prior, year = window(0,13),window(13,13),window(52,13)
    months = []
    for month in range(1,13):
        group = [v for d,v in series.items() if d.month == month and (end-d).days < 728]
        months.append(dict(month=month,weeks=len(group),average=round(mean(group),1) if len(group)>=8 else None))
    return dict(current=current,previous=prior,last_year=year,
                change=growth(current["average"],prior["average"]),
                yoy=growth(current["average"],year["average"]),
                months=months,points=[dict(date=k.isoformat(),value=v) for k,v in sorted(series.items())])


def google_history(keyword, *, refresh=False):
    from app.services.integration_runtime_service import external_calls_disabled
    key = sha256(("US:"+keyword).encode()).hexdigest()
    db = SelectionDB()
    with db.read() as tx:
        saved = tx.get(NS,key)
    current = saved.payload if saved else None
    if refresh:
        if external_calls_disabled():
            return {"state":"disabled","snapshot":current}
        from app.integrations.google_trends import trends_fetcher
        points = trends_fetcher.fetch(keyword,730,timeout=32,weekly=True)
        if not points:
            return {"state":"unavailable","snapshot":current}
        try:
            summary = outlook(points)
        except ValueError:
            return {"state":"invalid","snapshot":current}
        if not summary["points"] or summary["current"]["average"] is None:
            return {"state":"incomplete","snapshot":current}
        now = datetime.now(timezone.utc).isoformat()
        current = dict(**summary,keyword=keyword,marketplace="US",source="Google Trends",
                       captured_at=now,days=730,is_demand_evidence=False)
        with db.write() as tx:
            latest = tx.get(NS,key)
            if not latest:
                tx.insert(NS,key,current,created_at=now)
            elif latest.payload["captured_at"] < now:
                tx.replace(NS,key,current,expected_revision=latest.revision,updated_at=now)
            else:
                current=latest.payload
    return {"state":"fresh" if refresh else "saved" if current else "missing","snapshot":current}


async def evidence_matrix(keyword, related, limit):
    from app.services.amazon_keyword_reports import keyword_report_evidence
    from app.services.market_import_service import market_import_store, normalize_keyword
    from app.services.keyword_opportunity_service import load_competitor_evidence,_trend_signal,_score_keyword
    from app.services.opportunity_radar_service import (_best_matching_traffic_keyword,_observed_search_volume,
        _competition_intensity_from_report,build_market_capacity_card)
    from fastapi.concurrency import run_in_threadpool
    terms = list(dict.fromkeys(normalize_keyword(k) for k in [keyword,*related] if isinstance(k,str) and 2<=len(k.strip())<=200))[:limit]
    items = []
    for term in terms:
        reports = await run_in_threadpool(market_import_store.list,"US",term)
        series = keyword_report_evidence(reports)["trend_series"]
        ev = await load_competitor_evidence(term,platform="amazon",marketplace="US") or {}
        fields = {k:dict(value=None,source=None,captured_at=None) for k in ("search_volume","competition_index","cpc","trend")}
        def set_field(k,v,src,at):
            if v is not None and at and src:
                fields[k]=dict(value=v,source=src,captured_at=at)
        if ev.get("traffic_evidence_id"):
            exact = _best_matching_traffic_keyword(term,ev.get("traffic_keywords") or []) or {}
            at=ev.get("traffic_captured_at")
            set_field("search_volume",_observed_search_volume(exact),"导入流量记录",at)
            price=exact.get("cpc")
            if type(price) in (float,int) and isfinite(price) and price>=0:
                set_field("cpc",price,"导入流量记录",at)
        if ev.get("competition_evidence_id") and ev.get("competitors"):
            intensity=_competition_intensity_from_report(ev.get("report") or {},build_market_capacity_card(ev,term))
            set_field("competition_index",intensity,"竞品报告推算",ev.get("competition_captured_at"))
        basis=None
        if series:
            s=series[0]
            last=s["points"][-1]
            source=s["source"]
            at=last["sources"][0]["report_date"]
            fields["search_volume"]=dict(value=last["value"],source=source,captured_at=at,conflict=last["conflict"])
            points=s["points"][-3:]
            if len(points)==3 and not any(p["conflict"] for p in points) and not any(p["gap_before"] for p in points[1:]):
                signal=_trend_signal(points)
                set_field("trend",signal["score"],source+" · 连续三期推算",at)
                basis=(source,s["grain"],last["start"],last["end"])
        missing=[k for k,f in fields.items() if f["value"] is None]
        row=dict(keyword=term,source="root" if term==terms[0] else "related",rank=None,opportunity_score=None,
                 priority=None,score_breakdown={},field_evidence=fields,missing=missing,basis=basis,
                 **{k:fields[k]["value"] for k in ("search_volume","competition_index","cpc")})
        if not missing and basis:
            # Competition intensity already uses a 0–100 scale, including scores below one.
            score=_score_keyword(row,terms[0],signal,{"status":"missing","score":None},percent_scale=True)
            row.update(score)
        items.append(row)
    ranked = len(items)>1 and all(row["opportunity_score"] is not None and row["basis"]==items[0]["basis"] for row in items)
    if ranked:
        items.sort(key=lambda row:row["opportunity_score"],reverse=True)
        for rank,row in enumerate(items,1):
            row["rank"]=rank
    return dict(root_keyword=keyword,items=items,ranked=ranked,
        summary="同来源、同周期的完整指标已排序。" if ranked else "仅展示可追溯数据。指标不齐或周期不可比时不排名。",
        data_source="mixed" if any(len(i["missing"])<4 for i in items) else "missing")
