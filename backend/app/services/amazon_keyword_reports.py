"""Normalize and read archived US Amazon keyword reports without live calls."""

from calendar import monthrange
from datetime import date, timedelta
import json
import re

REPORT_TYPES = {
    "poe": "Product Opportunity Explorer",
    "search_query_performance": "Search Query Performance",
    "search_terms": "Amazon Search Terms",
}
SP_REPORTS = {
    "search_query_performance": (
        "GET_BRAND_ANALYTICS_SEARCH_QUERY_PERFORMANCE_REPORT", "dataByAsin"),
    "search_terms": ("GET_BRAND_ANALYTICS_SEARCH_TERMS_REPORT", "dataByDepartmentAndSearchTerm"),
}
TOP_FIELDS = {
    "click_rank": ("点击份额名次", ("clicksharerank", "click share rank", "click_rank", "点击份额名次")),
    "click_share": ("点击份额", ("clickshare", "click share", "click_share", "点击份额", "点击占比")),
    "conversion_share": ("转化份额", ("conversionshare", "conversion share", "conversion_share", "转化份额", "转化占比")),
    "department": ("报告类目", ("departmentname", "department name", "department", "报告类目", "商品分类")),
}
for rank in range(1, 4):
    for field, label in (("asin", "clicked asin"), ("click_share", "click share"), ("conversion_share", "conversion share"), ("title", "product title")):
        TOP_FIELDS[f"top_{rank}_{field}"] = (f"#{rank} {label.title()}", (f"#{rank} {label}", f"{label} #{rank}", f"{label} {rank}"))


def period_window(value):
    if not isinstance(value, str):
        return None
    try:
        if re.fullmatch(r"\d{4}-\d{2}", value):
            start = date.fromisoformat(value + "-01")
            return start, start.replace(day=monthrange(start.year, start.month)[1]), "MONTH"
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            day = date.fromisoformat(value)
            return day, day, "DAY"
        parts = re.fullmatch(r"(\d{4}-\d{2}-\d{2})\s*(?:~|–|—|/|至|to|\s-\s)\s*(\d{4}-\d{2}-\d{2})", value)
        if not parts:
            return None
        start, end = (date.fromisoformat(part) for part in parts.groups())
        length = (end - start).days + 1
        if length == 7 and start.weekday() == 6:
            return start, end, "WEEK"
        if start.day == 1 and end.day == monthrange(end.year, end.month)[1]:
            months = (end.year - start.year) * 12 + end.month - start.month + 1
            if months == 1:
                return start, end, "MONTH"
            if months == 3 and start.month in {1, 4, 7, 10}:
                return start, end, "QUARTER"
    except ValueError:
        pass
    return None


def official_json_matrix(content, kind, keyword):
    from app.services.market_import_service import MAX_ROWS, MarketImportError, normalize_keyword
    try:
        report = json.loads(content.decode("utf-8-sig"))
        spec = report["reportSpecification"]
        report_type, collection = SP_REPORTS[kind]
        data = report[collection]
        if spec["reportType"] != report_type or spec["marketplaceIds"] != ["ATVPDKIKX0DER"] or not isinstance(data, list):
            raise ValueError
        start, end = spec["dataStartTime"][:10], spec["dataEndTime"][:10]
        expected = spec["reportOptions"]["reportPeriod"]
        period = start if start == end else f"{start} / {end}"
        window = period_window(period)
        if not window or window[2] != expected:
            raise ValueError
    except (KeyError, IndexError, TypeError, ValueError, AttributeError) as exc:
        raise MarketImportError("报表类型、美国站或官方周期不符，请上传对应的原始 JSON 报表。") from exc
    if kind == "search_query_performance":
        fields = ("keyword", "period", "search_volume")
    else:
        fields = ("keyword", "period", "department", "asin", "click_rank", "click_share", "conversion_share")
    rows, indices = [], []
    for index, raw in enumerate(data, 1):
        if not isinstance(raw, dict):
            continue
        if kind == "search_query_performance":
            query = raw.get("searchQueryData")
            if not isinstance(query, dict) or normalize_keyword(query.get("searchQuery")) != keyword:
                continue
            if raw.get("startDate") != start or raw.get("endDate") != end:
                continue
            values = (query["searchQuery"], period, query.get("searchQueryVolume"))
        else:
            if normalize_keyword(raw.get("searchTerm")) != keyword:
                continue
            values = (raw["searchTerm"], period, raw.get("departmentName"), raw.get("clickedAsin"),
                      raw.get("clickShareRank"), raw.get("clickShare"), raw.get("conversionShare"))
        rows.append(dict(zip(fields, values)))
        indices.append(index)
        if len(rows) > MAX_ROWS:
            raise MarketImportError("与当前关键词匹配的数据超过 5000 行，请缩小报告范围。")
    return list(fields), rows, [], None, ".json", indices


def ranked_rows(rows, source_rows, mapping, keyword, data_mode):
    from app.services.market_import_service import _input_source_type, _number, is_us_market, normalize_keyword
    warnings, result = [], []
    for row, index in zip(rows, source_rows):
        def get(key):
            return row.get(mapping.get(key))

        if normalize_keyword(get("keyword")) != keyword or (mapping.get("marketplace") and not is_us_market(get("marketplace"))):
            continue
        period = get("period")
        if not period_window(period):
            warnings.append(f"第 {index} 行缺少可识别的排名周期")
            continue
        ranked = [(str(get("click_rank") or ""), get("asin"), "click_share", "conversion_share", "title")]
        ranked.extend((str(rank), get(f"top_{rank}_asin"), f"top_{rank}_click_share", f"top_{rank}_conversion_share", f"top_{rank}_title") for rank in range(1, 4))
        for raw_rank, raw_asin, click, conversion, title in ranked:
            asin = str(raw_asin or "").strip().upper()
            if not asin and not get(click):
                continue
            try:
                rank = _number(raw_rank, integer=True, positive=True)
                click_share = _number(get(click), ratio=True)
                conversion_share = _number(get(conversion), ratio=True)
            except ValueError:
                rank, click_share, conversion_share = None, None, None
            if not rank or rank > 100 or click_share is None or not re.fullmatch(r"[A-Z0-9]{10}", asin) or _input_source_type(data_mode, mapping.get(click)) != "OBSERVED":
                warnings.append(f"第 {index} 行缺少可核对的 ASIN、点击份额或名次")
                continue
            if _input_source_type(data_mode, mapping.get(conversion)) != "OBSERVED":
                conversion_share = None
            result.append({"asin": asin, "rank": rank, "click_share": click_share,
                           "conversion_share": conversion_share, "title": str(get(title) or "")[:500] or None,
                           "department": str(get("department") or "").strip()[:150] or None,
                           "period": period, "source_row": index})
    return result, warnings


def keyword_report_evidence(reports):
    """Keep distinct reporting bases, and suppress conflicting values rather than average them."""
    series, ranked = {}, {}
    for report in reports:
        kind = report.get("amazon_report")
        if report.get("data_mode") != "observed" or kind not in REPORT_TYPES:
            continue
        cutoff = date.fromisoformat(report["report_date"][:10])
        source = {"import_id": report["import_id"], "display_name": report["display_name"],
                  "report_date": report["report_date"], "source_reference": report["source_reference"]}
        if kind in {"poe", "search_query_performance"}:
            for metric in report["available_metrics"]:
                period = metric.get("period")
                window = period_window(period)
                if metric.get("metric") != "SEARCH_VOLUME" or metric.get("source_type") != "OBSERVED" or not window or window[1] > cutoff:
                    continue
                start, end, grain = window
                slot = series.setdefault((kind, grain), {}).setdefault((start, end), [])
                slot.append({**source, "value": metric["value"], "source_row": metric["source_row"]})
        elif kind == "search_terms":
            for row in report.get("keyword_top_products") or []:
                window = period_window(row["period"])
                if not window or window[1] > cutoff:
                    continue
                key = (row.get("department") or "", *window)
                ranked.setdefault(key, []).append({**row, **source})

    trends = []
    for (kind, grain), windows in sorted(series.items()):
        points = []
        previous_end = None
        for (start, end), items in sorted(windows.items())[-12:]:
            values = {item["value"] for item in items}
            points.append({"start": start.isoformat(), "end": end.isoformat(),
                           "value": next(iter(values)) if len(values) == 1 else None,
                           "conflict": len(values) > 1, "gap_before": bool(previous_end and start > previous_end + timedelta(days=1)),
                           "sources": items[:6]})
            previous_end = end
        trends.append({"source": REPORT_TYPES[kind], "grain": grain, "points": points})
    trends.sort(key=lambda item: item["points"][-1]["end"], reverse=True)

    top_periods = []
    for (department, grain) in sorted({(key[0], key[3]) for key in ranked}):
        matching = [key for key in ranked if key[0] == department and key[3] == grain]
        latest = max(matching, key=lambda key: key[2])
        rows = ranked[latest]
        by_rank = {}
        conflict = False
        for row in rows:
            existing = by_rank.get(row["rank"])
            if existing and any(existing[key] != row[key] for key in ("asin", "click_share", "conversion_share")):
                conflict = True
            by_rank.setdefault(row["rank"], row)
        if len({row["asin"] for row in by_rank.values()}) != len(by_rank):
            conflict = True
        top_periods.append({"department": department or None, "start": latest[1].isoformat(), "end": latest[2].isoformat(),
                            "grain": grain, "conflict": conflict,
                            "products": [] if conflict else [by_rank[rank] for rank in sorted(by_rank)[:10]]})
    top_periods.sort(key=lambda item: (item["department"] == "Amazon.com", item["end"]), reverse=True)
    return {"trend_series": trends, "top_periods": top_periods}
