from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import importlib
import io
import json

import httpx
from openpyxl import Workbook
import pytest

from app.main import app
from app.services import market_import_service as market

import_api = importlib.import_module("app.api.v1.import")


def stamp(days=0):
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


@pytest.fixture
def store(tmp_path, monkeypatch):
    value = market.MarketImportStore(tmp_path / "selection.sqlite3", tmp_path / "originals")
    monkeypatch.setattr(market, "market_import_store", value)
    monkeypatch.setattr(import_api, "market_import_store", value)
    return value


def commit(store, content=b"keyword,search_volume,period\nbag,120,2026-10\n", **kwargs):
    kwargs.setdefault("data_mode", "observed")
    kwargs.setdefault("source_reference", "实际采集的美国站报告，保留原件")
    return store.commit(content, filename="research.csv", import_type="traffic_keywords", keyword="bag", report_date=stamp(1), **kwargs)


def test_preview_is_stateless_and_preserves_zero_unknown_and_actual_period(store):
    content = "关键词,月搜索量,转化率,统计周期\nbag,0,12%,2026-10\nother,,, \n".encode()
    preview = market.preview_market_file(content, filename="需求.csv", import_type="traffic_keywords", keyword="bag")
    assert not store.db.path.exists()
    assert not store.archive_dir.exists()
    assert preview["mapping"]["search_volume"] == "月搜索量"
    assert preview["available_fields"][0] == {"key": "keyword", "label": "关键词", "required": True}
    assert preview["preview_rows"][0]["月搜索量"] == "0"
    assert preview["available_metrics"][0]["value"] == 0
    assert preview["available_metrics"][1]["value"] == .12
    assert preview["available_metrics"][0]["period"] == "2026-10"


def test_missing_metrics_are_not_generated_or_given_a_monthly_period(store):
    result = commit(store, b"keyword,search_volume,search_frequency_rank\nbag,,3\n")["record"]
    assert [item["metric"] for item in result["available_metrics"]] == ["SEARCH_FREQUENCY_RANK"]
    assert result["available_metrics"][0]["period"] is None


def test_duplicates_keep_original_date_and_raw_bytes(store):
    content = b"keyword,search_volume\nbag,120\n"
    first = store.commit(content, filename="original.csv", import_type="traffic_keywords", keyword="BAG", report_date=stamp(20))
    duplicate = store.commit(content, filename="renamed.csv", import_type="traffic_keywords", keyword=" bag ", report_date=stamp())
    assert duplicate["reused"] is True
    assert duplicate["record"] == first["record"]
    path, filename = store.original(first["record"]["import_id"])
    assert path.read_bytes() == content
    assert filename == "original.csv"
    assert "raw_archive_path" not in first["record"]
    assert len(store.list("US", "bag")) == 1
    assert store.list("US", "other") == []


def test_reimport_can_restore_original_without_changing_observation_date(store):
    content = b"keyword,search_volume\nbag,120\n"
    first = commit(store, content)["record"]
    path, _ = store.original(first["import_id"])
    path.write_bytes(b"corrupted")
    with pytest.raises(market.MarketImportError, match="校验失败"):
        store.original(first["import_id"])
    restored = commit(store, content)
    assert restored["reused"]
    assert restored["record"]["report_date"] == first["report_date"]
    assert store.original(first["import_id"])[0].read_bytes() == content


def test_simultaneous_same_file_creates_one_immutable_record(store):
    with ThreadPoolExecutor(max_workers=2) as executor:
        records = list(executor.map(lambda _: commit(store), range(2)))
    assert sorted(item["reused"] for item in records) == [False, True]
    assert records[0]["record"] == records[1]["record"]
    assert len(store.list("US", "bag")) == 1


def test_keyword_and_parser_version_are_part_of_identity(store, monkeypatch):
    content = b"keyword,search_volume\nbag,120\nbottle,20\n"
    first = commit(store, content)["record"]
    other = store.commit(content, filename="research.csv", import_type="traffic_keywords", keyword="bottle", report_date=stamp(1))["record"]
    monkeypatch.setattr(market, "PARSER_VERSION", "test-next-parser")
    next_version = commit(store, content)["record"]
    assert len({first["import_id"], other["import_id"], next_version["import_id"]}) == 3
    assert first["raw_file_hash"] == other["raw_file_hash"] == next_version["raw_file_hash"]


def test_explicit_mapping_is_required_for_ambiguous_aliases(store):
    content = b"keyword,search_volume,monthly searches\nbag,120,240\n"
    preview = market.preview_market_file(content, filename="input.csv", import_type="traffic_keywords", keyword="bag")
    assert "search_volume" in preview["mapping_conflicts"]
    with pytest.raises(market.MarketImportError, match="明确选择"):
        commit(store, content)
    selected = commit(store, content, column_mapping={"keyword": "keyword", "search_volume": "monthly searches"})["record"]
    assert selected["available_metrics"][0]["value"] == 240


@pytest.mark.parametrize("content,mapping", [
    (b"keyword,keyword\nbag,bag\n", None),
    (b"keyword,search_volume\nbag,120\n", {"search_volume": "missing column"}),
    (b"keyword,search_volume\nbag,120\n", {"keyword": "keyword", "search_volume": "keyword"}),
])
def test_duplicate_headers_and_invalid_mappings_fail_explicitly(content, mapping):
    with pytest.raises(market.MarketImportError):
        market.preview_market_file(content, filename="input.csv", import_type="traffic_keywords", keyword="bag", column_mapping=mapping)


def test_competition_uses_one_complete_comparable_set_and_keeps_zero_reviews(store):
    content = b"asin,title,price,rating,review_count,currency\nB0TEST0001,One,10,4,0,USD\nB0TEST0002,Two,20,5,4,USD\nB0TEST0003,Three,,,,USD\n"
    result = store.commit(content, filename="competitors.csv", import_type="competition", keyword="bag", report_date=stamp(1))["record"]
    summary = result["competition_summary"]
    assert summary["sample_size"] == 2
    assert summary["observed_product_count"] == 3
    assert summary["partial_sample_count"] == 1
    assert summary["avg_price"] == 15
    assert summary["avg_rating"] == 4.5
    assert summary["avg_review_count"] == 2
    assert summary["price_currency"] == "USD"


def test_disjoint_partial_observations_do_not_make_three_complete_competitors():
    content = b"asin,price,rating,review_count\nB0TEST0001,10,,\nB0TEST0002,,4,\nB0TEST0003,,,0\n"
    summary = market.preview_market_file(content, filename="input.csv", import_type="competition", keyword="bag")["competition_summary"]
    assert summary["observed_product_count"] == 3
    assert summary["sample_size"] == 0
    assert summary["avg_price"] is None
    assert summary["avg_rating"] is None
    assert summary["avg_review_count"] is None


@pytest.mark.parametrize("content,kind", [
    (b"keyword,search_volume,period\nbag,120,2026-10\nbag,0,2026-10\n", "traffic_keywords"),
    (b"asin,price,currency\nB0TEST0001,10,CNY\n", "competition"),
    (b"asin,price\nB0TEST0001,10\nB0TEST0001,20\n", "competition"),
])
def test_conflicting_rows_or_non_usd_prices_cannot_be_silently_selected(content, kind):
    with pytest.raises(market.MarketImportError):
        market.preview_market_file(content, filename="input.csv", import_type=kind, keyword="bag")


def test_wrong_market_does_not_supply_a_larger_metric():
    content = b"keyword,search_volume,marketplace\nbag,99999,UK\nbag,0,US\n"
    preview = market.preview_market_file(content, filename="input.csv", import_type="traffic_keywords", keyword="bag")
    assert preview["available_metrics"][0]["value"] == 0
    assert preview["matching_row_count"] == 1
    assert preview["warnings"]


def test_currency_units_cannot_be_converted_to_demand_observations():
    content = b"keyword,search_volume,conversion_rate,search_frequency_rank\nbag,$100,$0.1,$2\n"
    preview = market.preview_market_file(content, filename="input.csv", import_type="traffic_keywords", keyword="bag")
    assert preview["available_metrics"] == []
    assert sum("货币单位" in warning for warning in preview["warnings"]) == 3


def test_physical_source_rows_survive_blank_rows_in_csv_and_xlsx():
    preview = market.preview_market_file(b"keyword,search_volume\n\nbag,0\n", filename="input.csv", import_type="traffic_keywords", keyword="bag")
    assert preview["available_metrics"][0]["source_row"] == 3
    assert preview["available_metrics"][0]["metric_id"] == "row-3-search_volume"
    workbook = Workbook()
    workbook.active.append(["keyword", "search_volume"])
    workbook.active.append([None, None])
    workbook.active.append(["bag", 0])
    data = io.BytesIO()
    workbook.save(data)
    preview = market.preview_market_file(data.getvalue(), filename="input.xlsx", import_type="traffic_keywords", keyword="bag")
    assert preview["available_metrics"][0]["source_row"] == 3


def test_xlsx_blank_first_sheet_is_selectable_and_uncached_formula_stays_unknown(store):
    workbook = Workbook()
    workbook.active.title = "Blank"
    sheet = workbook.create_sheet("Research")
    sheet.append(["Term", "Count", "Rank"])
    sheet.append(["bag", "=1+1", 3])
    content = io.BytesIO()
    workbook.save(content)
    preview = market.preview_market_file(content.getvalue(), filename="research.xlsx", import_type="traffic_keywords", keyword="bag")
    assert preview["sheet_selection_required"] is True
    assert preview["sheets"] == ["Blank", "Research"]
    assert preview["sheet_name"] is None
    assert not store.db.path.exists()
    result = store.commit(content.getvalue(), filename="research.xlsx", import_type="traffic_keywords", keyword="bag",
                          report_date=stamp(1), sheet_name="Research", column_mapping={"keyword": "Term", "search_volume": "Count", "search_frequency_rank": "Rank"})["record"]
    assert result["sheet_name"] == "Research"
    assert len(result["available_metrics"]) == 1
    assert result["available_metrics"][0]["metric"] == "SEARCH_FREQUENCY_RANK"
    assert store.original(result["import_id"])[0].read_bytes() == content.getvalue()


def test_file_row_and_expansion_limits_fail_before_catalog_write(store, monkeypatch):
    monkeypatch.setattr(market, "MAX_ROWS", 1)
    with pytest.raises(market.MarketImportError, match="5000行"):
        commit(store, b"keyword,search_volume\nbag,1\nbag,2\n")
    assert not store.db.path.exists()
    workbook = Workbook()
    workbook.active.append(["keyword", "search_volume"])
    workbook.active.append(["bag", 1])
    content = io.BytesIO()
    workbook.save(content)
    monkeypatch.setattr(market, "MAX_UNCOMPRESSED_BYTES", 100)
    with pytest.raises(market.MarketImportError, match="解压"):
        market.preview_market_file(content.getvalue(), filename="input.xlsx", import_type="traffic_keywords", keyword="bag")


def test_atomic_archive_failure_does_not_publish_catalog_or_partial_original(store, monkeypatch):
    def fail_replace(*_args):
        raise OSError("injected archive failure")
    monkeypatch.setattr(market.os, "replace", fail_replace)
    with pytest.raises(OSError):
        commit(store)
    assert not store.db.path.exists()
    assert list(store.archive_dir.iterdir()) == []


def test_unknown_local_date_or_future_observation_is_not_accepted(store):
    for date in ("2026-11-01", stamp(-1)):
        with pytest.raises(market.MarketImportError):
            store.commit(b"keyword,search_volume\nbag,1\n", filename="input.csv", import_type="traffic_keywords", keyword="bag", report_date=date)


async def test_http_preview_commit_named_list_and_original_download(store):
    content = b"keyword,search_volume,period\nbag,0,2026-10\n"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        fields = {"keyword": "bag", "marketplace": "US", "import_type": "traffic_keywords", "data_mode": "observed", "source_reference": "实际采集报告原件"}
        preview = await client.post("/api/v1/import/market/preview", data=fields, files={"file": ("human-name.csv", content)})
        assert preview.status_code == 200, preview.text
        assert not store.db.path.exists()
        fields.update(report_date=stamp(1), column_mapping=json.dumps(preview.json()["data"]["mapping"]))
        created = await client.post("/api/v1/import/market", data=fields, files={"file": ("human-name.csv", content)})
        assert created.status_code == 200, created.text
        record = created.json()["data"]["record"]
        listing = (await client.get("/api/v1/import/market", params={"keyword": "bag", "marketplace": "US"})).json()["data"]
        assert listing["records"][0]["display_name"] == "human-name.csv"
        downloaded = await client.get(record["raw_download_url"])
        assert downloaded.status_code == 200
        assert downloaded.content == content
        assert "attachment" in downloaded.headers["content-disposition"]


@pytest.mark.parametrize("mode,expected_type,eligible", [
    ("unknown", "UNKNOWN", False), ("estimated", "INFERRED", False), ("observed", "OBSERVED", True),
])
def test_source_method_is_explicit_and_preserved_in_report(store, mode, expected_type, eligible):
    record = commit(store, data_mode=mode)["record"]
    assert record["data_mode"] == mode
    metric = record["available_metrics"][0]
    assert metric["source_type"] == expected_type
    assert metric["is_scoring_eligible"] is eligible
    assert record["source_declaration"] == "USER_DECLARED_NOT_INDEPENDENTLY_VERIFIED"


def test_unknown_is_default_and_observed_or_estimated_requires_source_method(store):
    preview = market.preview_market_file(b"keyword,search_volume\nbag,20\n", filename="a.csv",
                                        import_type="traffic_keywords", keyword="bag")
    assert preview["data_mode"] == "unknown"
    assert preview["available_metrics"][0]["source_type"] == "UNKNOWN"
    for mode in ("observed", "estimated", "made-up"):
        with pytest.raises(market.MarketImportError):
            commit(store, data_mode=mode, source_reference="")


@pytest.mark.parametrize("header", ["Estimated Search Volume", "预测销量", "Forecast units", "推算销量"])
def test_estimated_columns_cannot_be_promoted_by_observed_declaration(store, header):
    content = f"keyword,{header}\nbag,100\n".encode()
    record = commit(store, content, column_mapping={"keyword": "keyword", "search_volume": header})["record"]
    assert record["data_mode"] == "observed"
    assert record["available_metrics"][0]["source_type"] == "INFERRED"
    assert not record["available_metrics"][0]["is_scoring_eligible"]
    assert any("列名" in warning for warning in record["warnings"])


def test_derived_competition_summary_inherits_input_method(store):
    content = b"asin,Estimated Price,rating,review_count\nB0TEST0001,20,4.5,30\n"
    record = store.commit(content, filename="a.csv", import_type="competition", keyword="bag", report_date=stamp(1),
                          data_mode="observed", source_reference="页面记录", column_mapping={"price": "Estimated Price"})["record"]
    summary = record["competition_summary"]
    assert summary["source_type"] == "DERIVED"
    assert summary["input_source_types"] == ["INFERRED", "OBSERVED"]
    assert not summary["is_scoring_eligible"]
    assert summary["avg_price"] == 20


def test_declaration_versions_are_immutable_and_do_not_refresh_same_content_date(store, monkeypatch):
    content = b"keyword,search_volume\nbag,120\n"
    args = dict(filename="a.csv", import_type="traffic_keywords", keyword="bag")
    original = store.commit(content, report_date=stamp(20), **args)["record"]
    observed = store.commit(content, report_date=stamp(1), data_mode="observed", source_reference="实测记录", **args)["record"]
    changed_reference = store.commit(content, report_date=stamp(), data_mode="observed", source_reference="更详细实测记录", **args)["record"]
    monkeypatch.setattr(market, "PARSER_VERSION", "next-version")
    reparsed = store.commit(content, report_date=stamp(), data_mode="observed", source_reference="更详细实测记录", **args)["record"]
    records = [original, observed, changed_reference, reparsed]
    assert len({record["import_id"] for record in records}) == 4
    assert len({record["content_id"] for record in records}) == 1
    assert {record["report_date"] for record in records} == {original["report_date"]}
    assert store.get(original["import_id"])["data_mode"] == "unknown"
    assert store.get(original["import_id"])["available_metrics"][0]["source_type"] == "UNKNOWN"


def test_concurrent_different_declarations_share_one_content_date(store):
    def insert(mode):
        return store.commit(b"keyword,search_volume\nbag,120\n", filename="a.csv", import_type="traffic_keywords",
                            keyword="bag", report_date=stamp(20 if mode == "unknown" else 1), data_mode=mode,
                            source_reference="说明")["record"]
    with ThreadPoolExecutor(max_workers=2) as executor:
        records = list(executor.map(insert, ("unknown", "observed")))
    assert records[0]["import_id"] != records[1]["import_id"]
    assert records[0]["report_date"] == records[1]["report_date"]
    with store.db.read() as tx:
        assert len(tx.list(market.CONTENT_NAMESPACE)) == 1


def test_catalog_payload_identity_corruption_fails_closed(store):
    record = commit(store)["record"]
    with store.db.write() as tx:
        document = tx.get(market.NAMESPACE, record["import_id"])
        bad = dict(document.payload, import_id="mi_not_the_row_id")
        tx.replace(market.NAMESPACE, document.id, bad, expected_revision=document.revision, updated_at=stamp())
    with pytest.raises(market.SelectionDatabaseError):
        store.get(record["import_id"])
    with pytest.raises(market.SelectionDatabaseError):
        store.original(record["import_id"])
