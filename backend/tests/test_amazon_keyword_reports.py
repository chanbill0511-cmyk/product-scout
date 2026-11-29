import json

import pytest

from app.services.amazon_keyword_reports import SP_REPORTS, keyword_report_evidence
from app.services.market_import_service import MarketImportError, MarketImportStore, preview_market_file

KEYWORD = "bathroom counter organizer set"
A, B = "B012345678", "B012345679"


def official_document(kind, start, end, data, market="ATVPDKIKX0DER"):
    name, collection = SP_REPORTS[kind]
    return json.dumps({
        "reportSpecification": {"reportType": name, "reportOptions": {"reportPeriod": "MONTH"},
                                "marketplaceIds": [market], "dataStartTime": start, "dataEndTime": end},
        collection: data,
    }).encode()


def test_keyword_report_archives_query_counts_without_summing_asins_or_filling_a_gap(tmp_path):
    store = MarketImportStore(tmp_path / "selection.sqlite3", tmp_path / "files")
    files = []
    for start, end, volume in [("2025-01-01", "2025-01-31", 0), ("2025-03-01", "2025-03-31", 120)]:
        rows = [{"asin": asin, "startDate": start, "endDate": end,
                 "searchQueryData": {"searchQuery": keyword, "searchQueryVolume": value}}
                for asin, keyword, value in [(A, KEYWORD, volume), (B, KEYWORD.upper(), volume), (B, "bathroom", 9000)]]
        kind = "search_query_performance"
        raw = official_document(kind, start, end, rows)
        result = store.commit(raw, filename="sqp.json", keyword=KEYWORD, import_type="traffic_keywords",
                              report_date=end + "T00:00:00Z", data_mode="observed",
                              source_reference="JSON 报告样本", amazon_report=kind)
        import_id = result["record"]["import_id"]
        path, filename = store.original(import_id)
        assert path.read_bytes() == raw and filename == "sqp.json"
        files.append(import_id)

    series = keyword_report_evidence(store.list("US", KEYWORD))["trend_series"]
    assert len(series) == 1 and series[0]["grain"] == "MONTH"
    points = series[0]["points"]
    assert [x["value"] for x in points] == [0, 120]
    assert points[1]["gap_before"] and points[1]["sources"][0]["import_id"] == files[1]
    assert store.list("US", "bathroom") == []


def test_search_terms_preserves_rank_grain_department_and_ignores_foreign_rows(tmp_path):
    store = MarketImportStore(tmp_path / "selection.sqlite3", tmp_path / "files")
    text = ("Search Term,period,marketplace,#1 Clicked ASIN,#1 Click Share,#1 Conversion Share,"
            "#2 Clicked ASIN,#2 Click Share\n"
            f"{KEYWORD},2025-01,US,{B},18%,0%,{A},10%\n"
            f"{KEYWORD},2025-01,CA,{A},99%,2%,{B},0%\n")
    kwargs = dict(import_type="traffic_keywords", keyword=KEYWORD, report_date="2025-02-01T00:00:00Z",
                  data_mode="observed", source_reference="美国站 Seller Central", amazon_report="search_terms")
    store.commit(text.encode(), filename="terms.csv", **kwargs)
    results = keyword_report_evidence(store.list("US", KEYWORD))
    products = results["top_periods"][0]["products"]
    assert [(product["rank"], product["asin"], product["click_share"]) for product in products] == [(1, B, .18), (2, A, .10)]
    assert products[0]["conversion_share"] == 0 and products[1]["conversion_share"] is None
    assert results["trend_series"] == []
    store.commit(text.replace("18%", "19%").encode(), filename="conflicting.csv", **kwargs)
    conflict = keyword_report_evidence(store.list("US", KEYWORD))["top_periods"][0]
    assert conflict["conflict"] and not conflict["products"]


def test_report_scope_invalid_and_unverified_generic_files_do_not_populate_official_panels(tmp_path):
    kind = "search_terms"
    with pytest.raises(MarketImportError, match="美国站"):
        preview_market_file(official_document(kind, "2025-01-01", "2025-01-31", [], "A2EUQ1WTGCTBG2"),
                            filename="foreign.json", import_type="traffic_keywords", keyword=KEYWORD,
                            data_mode="observed", source_reference="报表样本", amazon_report=kind)
    store = MarketImportStore(tmp_path / "selection.sqlite3", tmp_path / "files")
    store.commit(f"keyword,period,search_volume\n{KEYWORD},2025-01,400\n".encode(), filename="prior.csv",
                 import_type="traffic_keywords", keyword=KEYWORD, report_date="2025-02-01T00:00:00Z",
                 data_mode="observed", source_reference="源头不明")
    assert keyword_report_evidence(store.list("US", KEYWORD)) == {"trend_series": [], "top_periods": []}
