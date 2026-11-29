"""Immutable, named US market reports for the candidate workflow.

Preview is stateless. Commit archives original bytes and inserts one immutable
catalog record. Reimporting identical content/scope/mapping never refreshes the
report's observation date. Missing metrics remain missing.
"""
from __future__ import annotations

import csv
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import io
import json
import os
from pathlib import Path
import re
import uuid
import zipfile
from typing import Optional

from app.core.selection_db import SelectionDB, SelectionDatabaseError
from app.services.amazon_keyword_reports import REPORT_TYPES, TOP_FIELDS, official_json_matrix, period_window, ranked_rows

SCHEMA_VERSION = "market_import.v1"
PARSER_VERSION = "market-import-v2"
NAMESPACE = "market_imports"
CONTENT_NAMESPACE = "market_import_contents"
MAX_BYTES = 10 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
MAX_ROWS = 5000
MAX_COLUMNS = 200
DEFAULT_ARCHIVE_DIR = Path(__file__).resolve().parents[3] / "data" / "market_imports"

FIELDS = {
    "keyword": ("关键词", ("keyword", "search term", "search_term", "search query", "searchquery", "niche", "关键词", "搜索词", "细分市场")),
    "search_volume": ("搜索量", ("search_volume", "search volume", "search query volume", "searchqueryvolume", "monthly searches", "customer searches", "搜索量", "月搜索量")),
    "units_sold": ("销量", ("units_sold", "units sold", "monthly sales", "purchases", "销量", "月销量")),
    "conversion_rate": ("转化率", ("conversion_rate", "conversion rate", "purchase conversion", "购买转化率", "转化率")),
    "search_frequency_rank": ("搜索频率排名", ("search_frequency_rank", "search frequency rank", "aba_rank", "aba rank", "搜索频率排名", "aba排名")),
    "top_asin_click_share": ("头部 ASIN 点击占比", ("top_asin_click_share", "top asin click share", "头部asin点击占比", "头部 asin 点击占比")),
    "asin_search_volume": ("ASIN 范围的搜索量", ("asin_search_volume", "asin search volume", "asin搜索量")),
    "asin_units_sold": ("ASIN 范围的销量", ("asin_units_sold", "asin units sold", "asin销量")),
    "asin_conversion_rate": ("ASIN 范围的转化率", ("asin_conversion_rate", "asin conversion rate", "asin转化率")),
    "period": ("统计周期", ("period", "reporting period", "统计周期", "数据周期", "周期")),
    "asin": ("ASIN", ("asin", "clickedasin", "clicked asin")),
    "title": ("商品名称", ("title", "product title", "product name", "商品名称", "产品名称", "标题")),
    "brand": ("品牌", ("brand", "品牌")),
    "price": ("售价（USD）", ("price", "price usd", "price (usd)", "售价", "价格", "美元售价")),
    "rating": ("评分", ("rating", "ratings", "stars", "评分", "星级")),
    "review_count": ("评论数", ("review_count", "review count", "reviews", "number of reviews", "评论数", "评论数量")),
    "currency": ("币种", ("currency", "price currency", "price_currency", "币种", "货币")),
    "marketplace": ("站点", ("marketplace", "market", "站点", "商城")),
    **TOP_FIELDS,
}
METRICS = {
    "search_volume": ("SEARCH_VOLUME", "searches"),
    "units_sold": ("UNITS_SOLD", "units"),
    "conversion_rate": ("CONVERSION_RATE", "ratio"),
    "search_frequency_rank": ("SEARCH_FREQUENCY_RANK", "rank"),
    "top_asin_click_share": ("TOP_ASIN_CLICK_SHARE", "ratio"),
}

ASIN_METRICS = {"asin_" + field: METRICS[field] for field in ("search_volume", "units_sold", "conversion_rate")}
TRAFFIC_FIELDS = {"keyword", "asin", *METRICS, *ASIN_METRICS, "period", "marketplace"}


class MarketImportError(ValueError):
    pass


class SheetSelectionRequired(MarketImportError):
    def __init__(self, sheets):
        super().__init__("请选择要导入的Excel工作表")
        self.sheets = sheets


def normalize_keyword(value: str) -> str:
    return " ".join(str(value or "").strip().lower().split())


def _provenance(data_mode, source_reference):
    if data_mode not in {"observed", "estimated", "unknown"}:
        raise MarketImportError("请选择实际观察、第三方估算或来源方法未知")
    reference = str(source_reference or "").strip()
    if len(reference) > 2000:
        raise MarketImportError("来源说明最多2000字")
    if data_mode != "unknown" and not reference:
        raise MarketImportError("实际观察或估算资料需要填写来源与获取方法")
    return data_mode, reference


def _input_source_type(data_mode, column):
    # A declared source cannot override an explicitly estimated column.
    if re.search(r"estimat|forecast|predict|projected|估算|估计|预测|推算", column or "", re.I):
        return "INFERRED"
    return {"observed": "OBSERVED", "estimated": "INFERRED", "unknown": "UNKNOWN"}[data_mode]


def _scope(import_type: str, keyword: str, marketplace: str):
    if import_type not in {"traffic_keywords", "competition"}:
        raise MarketImportError("请选择需求指标或竞品资料")
    keyword = normalize_keyword(keyword)
    if not keyword or len(keyword) > 200:
        raise MarketImportError("请填写不超过200字的美国站调研关键词")
    if marketplace.upper().strip() != "US":
        raise MarketImportError("当前市场报告入口仅支持美国站")
    return keyword, "US"


def _matrix(content: bytes, filename: str, sheet_name: Optional[str]):
    if not content or len(content) > MAX_BYTES:
        raise MarketImportError("请选择非空文件，大小最多10MB")
    suffix = Path(filename).suffix.lower()
    sheets = []
    if suffix == ".csv":
        if sheet_name:
            raise MarketImportError("CSV没有工作表，请清除工作表选择")
        encodings = ("utf-16",) if content[:2] in {b"\xff\xfe", b"\xfe\xff"} else ("utf-8-sig", "gbk")
        text = None
        for encoding in encodings:
            try:
                text = content.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        if text is None or "\x00" in text:
            raise MarketImportError("无法解析CSV编码，请使用UTF-8或GBK")
        try:
            dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        matrix = []
        try:
            reader = csv.reader(io.StringIO(text), dialect)
            while True:
                source_row = reader.line_num + 1
                try:
                    row = next(reader)
                except StopIteration:
                    break
                if not any(str(value).strip() for value in row):
                    continue
                matrix.append((source_row, row))
                if len(matrix) > MAX_ROWS + 1:
                    raise MarketImportError("每次最多导入5000行数据，请拆分文件")
        except csv.Error as exc:
            raise MarketImportError("CSV格式无效") from exc
    elif suffix == ".xlsx":
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                entries = archive.infolist()
                if len(entries) > 2000 or sum(item.file_size for item in entries) > MAX_UNCOMPRESSED_BYTES:
                    raise MarketImportError("Excel解压后过大，请拆分工作簿")
            from openpyxl import load_workbook
            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True, keep_links=False)
            try:
                sheets = workbook.sheetnames
                if len(sheets) > 1 and not sheet_name:
                    raise SheetSelectionRequired(sheets)
                chosen = sheet_name or (sheets[0] if sheets else None)
                if chosen not in sheets:
                    raise MarketImportError("请选择存在的Excel工作表")
                sheet = workbook[chosen]
                if sheet.max_row > MAX_ROWS + 1 or sheet.max_column > MAX_COLUMNS:
                    raise MarketImportError("工作表最多5000行、200列；请删除多余空白格式或拆分")
                matrix = [(number, list(row)) for number, row in enumerate(sheet.iter_rows(values_only=True), 1)
                          if any(value is not None and str(value).strip() for value in row)]
                sheet_name = chosen
            finally:
                workbook.close()
        except MarketImportError:
            raise
        except Exception as exc:
            raise MarketImportError("无法读取Excel，请使用未加密的.xlsx文件") from exc
    else:
        raise MarketImportError("仅支持.csv和.xlsx；旧.xls请另存为.xlsx或CSV")
    if len(matrix) < 2:
        raise MarketImportError("文件需包含表头及至少一行资料")
    if len(matrix[0][1]) > MAX_COLUMNS:
        raise MarketImportError("文件最多200列")
    columns = [str(value or "").strip() for value in matrix[0][1]]
    if any(not column for column in columns):
        raise MarketImportError("表头不可为空，请为每一列命名")
    if len({column.lower() for column in columns}) != len(columns):
        raise MarketImportError("存在同名重复列，请先给列名消歧")
    rows = []
    source_rows = []
    for index, values in matrix[1:]:
        if len(values) > len(columns) and any(value not in (None, "") for value in values[len(columns):]):
            raise MarketImportError(f"第{index}行的列数超过表头")
        values = list(values) + [None] * max(0, len(columns) - len(values))
        rows.append({key: (str(value).strip() if value not in (None, "") else None) for key, value in zip(columns, values)})
        source_rows.append(index)
    return columns, rows, sheets, sheet_name, suffix, source_rows


def _allowed_fields(import_type, amazon_report):
    if amazon_report == "search_terms":
        return {"keyword", "period", "marketplace", "asin", "title", *TOP_FIELDS}
    return set(FIELDS) - TOP_FIELDS.keys() if import_type == "competition" else TRAFFIC_FIELDS


def _mapping(columns: list[str], import_type: str, supplied: Optional[dict], amazon_report=None) -> dict:
    allowed = _allowed_fields(import_type, amazon_report)
    result = {}
    for key in allowed:
        matches = [column for column in columns if column.lower() in FIELDS[key][1]]
        if matches:
            result[key] = matches[0]
    if supplied is not None:
        if not isinstance(supplied, dict):
            raise MarketImportError("字段映射应为标准字段到原列名的对象")
        for key, column in supplied.items():
            if key not in allowed or (column not in (None, "") and column not in columns):
                raise MarketImportError(f"无效字段映射: {key}")
            if column in (None, ""):
                result.pop(key, None)
            else:
                result[key] = column
    if import_type == "traffic_keywords" and amazon_report != "search_terms" and ASIN_METRICS.keys().isdisjoint(result):
        result.pop("asin", None)
    if len(set(result.values())) != len(result):
        raise MarketImportError("同一个原列不能映射成多个不同指标")
    return result


def _number(value, *, integer=False, ratio=False, positive=False, allow_currency=False):
    if value is None or str(value).strip().lower() in {"", "n/a", "na", "unknown", "null", "—", "-", "未知"}:
        return None
    raw = str(value).strip()
    percent = raw.endswith("%")
    if percent:
        if not ratio:
            raise ValueError("该指标不能使用百分数")
        raw = raw[:-1].strip()
    if re.match(r"^(?:USD|US\$|\$)", raw, re.I):
        if not allow_currency:
            raise ValueError("非金额指标不能包含货币单位")
        raw = re.sub(r"^(?:USD|US\$|\$)\s*", "", raw, flags=re.I)
    if "," in raw:
        if not re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", raw):
            raise ValueError("小数请使用点号，千分位需完整")
        raw = raw.replace(",", "")
    try:
        number = Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError("不是完整数值") from exc
    if percent:
        number /= 100
    if not number.is_finite() or number < 0 or number > Decimal("1000000000000"):
        raise ValueError("数值必须有限且非负")
    if positive and number == 0:
        raise ValueError("该指标必须大于0")
    if ratio and number > 1:
        raise ValueError("转化率按0–1或百分数填写")
    if integer and number != number.to_integral_value():
        raise ValueError("计数/排名须为整数")
    return int(number) if integer else float(number)


def is_us_market(value):
    return str(value or "").strip().lower() in {"us", "usa", "united states", "amazon.com", "美国", "美国站", "atvpdkikx0der"}


def _analyze(rows, mapping, import_type, keyword, source_rows, data_mode):
    warnings, metrics, asin_metrics, competitors = [], [], [], {}
    matching = 0
    metric_values = {}
    for row_index, row in zip(source_rows, rows):
        get = lambda key: row.get(mapping.get(key)) if mapping.get(key) else None
        if mapping.get("marketplace") and not is_us_market(get("marketplace")):
            warnings.append(f"第{row_index}行站点不明确或不是美国站，未纳入分析")
            continue
        if mapping.get("keyword") and normalize_keyword(get("keyword")) != keyword:
            continue
        if import_type == "traffic_keywords" and not mapping.get("keyword"):
            continue
        matching += 1
        if import_type == "traffic_keywords":
            for field, (metric, unit) in {**METRICS, **ASIN_METRICS}.items():
                if field not in mapping:
                    continue
                try:
                    ratio = unit == "ratio"
                    value = _number(get(field), integer=not ratio, ratio=ratio, positive=field == "search_frequency_rank")
                except ValueError as exc:
                    warnings.append(f"第{row_index}行{FIELDS[field][0]}无效：{exc}，未当作0")
                    continue
                if value is None:
                    continue
                period = get("period")
                asin = None
                if field in ASIN_METRICS:
                    asin = str(get("asin") or "").upper()
                    if not re.fullmatch(r"[A-Z0-9]{10}", asin) or not period:
                        warnings.append(f"第{row_index}行ASIN观察缺少有效ASIN或周期")
                        continue
                key = (metric, period, asin)
                if key in metric_values and metric_values[key] != value:
                    raise MarketImportError(f"同关键词/指标/周期出现冲突值：{FIELDS[field][0]}，请在原文件消歧")
                if key in metric_values:
                    continue
                metric_values[key] = value
                source_type = _input_source_type(data_mode, mapping[field])
                observations = asin_metrics if asin else metrics
                observations.append({"metric_id": f"row-{row_index}-{field}", "metric": metric, "value": value,
                                "unit": unit, "period": period, "keyword": keyword, "source_row": row_index,
                                "source_type": source_type, "is_scoring_eligible": asin is None and source_type == "OBSERVED" and metric != "TOP_ASIN_CLICK_SHARE",
                                **({"asin": asin} if asin else {})})
        else:
            asin = str(get("asin") or "").strip().upper()
            if not re.fullmatch(r"[A-Z0-9]{10}", asin):
                warnings.append(f"第{row_index}行ASIN缺失或格式无效，未纳入竞品样本")
                continue
            currency = str(get("currency") or "USD").strip().upper()
            price_column = mapping.get("price", "")
            raw_price = str(get("price") or "")
            if currency not in {"USD", "US$", "$", "美元"} or re.search(r"\b(?:CNY|RMB|CAD|GBP|EUR|JPY)\b|[¥￥€£]", price_column + " " + raw_price, re.I):
                raise MarketImportError("美国站竞品售价必须为USD；不会自动换算其他币种")
            item = {"asin": asin, "title": get("title"), "brand": get("brand")}
            for field in ("price", "rating", "review_count"):
                try:
                    value = _number(get(field), integer=field == "review_count", positive=field in {"price", "rating"}, allow_currency=field == "price")
                    if field == "rating" and value is not None and value > 5:
                        raise ValueError("评分最多5分")
                except ValueError as exc:
                    warnings.append(f"第{row_index}行{FIELDS[field][0]}无效：{exc}，保持未知")
                    value = None
                item[field] = value
            if asin in competitors and competitors[asin] != item:
                raise MarketImportError(f"ASIN {asin}存在冲突的重复行，请在原文件消歧")
            competitors[asin] = item
    if import_type == "traffic_keywords" and not metrics and not asin_metrics:
        warnings.append("当前关键词没有可用定量指标；文件可以留档，但不能据此证明需求")
    if matching == 0:
        warnings.append("没有与当前美国站调研关键词匹配的行")
    summary = None
    if import_type == "competition":
        values = list(competitors.values())
        complete = [item for item in values if all(item[key] is not None for key in ("price", "rating", "review_count"))]
        average = lambda key: round(sum(item[key] for item in complete) / len(complete), 4) if complete else None
        partial_count = len(values) - len(complete)
        if partial_count:
            warnings.append(f"{partial_count}个竞品存在缺失指标，保留观察但不进入正式可比样本")
        input_sources = sorted({_input_source_type(data_mode, mapping.get(key)) for key in ("price", "rating", "review_count")})
        summary = {"sample_size": len(complete), "observed_product_count": len(values), "partial_sample_count": partial_count,
                   "avg_price": average("price"), "avg_rating": average("rating"),
                   "avg_review_count": average("review_count"), "price_currency": "USD", "source_type": "DERIVED",
                   "input_source_types": input_sources, "is_scoring_eligible": bool(complete) and input_sources == ["OBSERVED"],
                   "brands": sorted({item["brand"] for item in values if item.get("brand")}),
                   "observed_price_count": sum(item["price"] is not None for item in values),
                   "observed_rating_count": sum(item["rating"] is not None for item in values),
                   "observed_review_count": sum(item["review_count"] is not None for item in values)}
    if data_mode != "observed":
        warnings.append("这些数值按估算或来源方法未知保存，可用于研究，不能证明正式需求或竞争条件")
    elif any(not item["is_scoring_eligible"] for item in metrics) or (summary and "INFERRED" in summary["input_source_types"]):
        warnings.append("列名表明部分数值为估算，即使声明实际观察，这些指标也不能作为正式观察依据")
    return metrics, asin_metrics, summary, matching, warnings[:100], len(warnings)


def preview_market_file(content: bytes, *, filename: str, import_type: str, keyword: str,
                        marketplace: str = "US", sheet_name: Optional[str] = None, column_mapping: Optional[dict] = None,
                        data_mode: str = "unknown", source_reference: Optional[str] = None, amazon_report=None) -> dict:
    keyword, marketplace = _scope(import_type, keyword, marketplace)
    if amazon_report and (amazon_report not in REPORT_TYPES or import_type != "traffic_keywords" or data_mode != "observed"):
        raise MarketImportError("官方关键词报表需选择受支持的来源和实际观察口径")
    data_mode, source_reference = _provenance(data_mode, source_reference)
    required = {"keyword"} if import_type == "traffic_keywords" else {"asin"}
    if amazon_report:
        required.add("period")
        if amazon_report != "search_terms":
            required.add("search_volume")
    allowed = _allowed_fields(import_type, amazon_report)
    fields = [{"key": key, "label": label, "required": key in required} for key, (label, _) in FIELDS.items() if key in allowed]
    try:
        if Path(filename).suffix.lower() == ".json" and amazon_report in {"search_query_performance", "search_terms"}:
            if not content or len(content) > MAX_BYTES or sheet_name or column_mapping:
                raise MarketImportError("请直接上传不超过 10MB 的原始 JSON，无需选择工作表或重映射字段")
            columns, rows, sheets, chosen, suffix, source_rows = official_json_matrix(content, amazon_report, keyword)
        else:
            columns, rows, sheets, chosen, suffix, source_rows = _matrix(content, filename, sheet_name)
    except SheetSelectionRequired as exc:
        return {"columns": [], "sheets": exc.sheets, "sheet_name": None, "sheet_selection_required": True,
                "mapping": {}, "available_fields": fields, "preview_rows": [], "preview_source_rows": [],
                "row_count": 0, "matching_row_count": 0, "warnings": [str(exc)], "warning_count": 1,
                "missing_fields": ["sheet_name"], "mapping_conflicts": {}, "available_metrics": [], "asin_metrics": [],
                "competition_summary": None, "marketplace": marketplace, "keyword": keyword,
                "import_type": import_type, "file_format": "xlsx", "data_mode": data_mode, "source_reference": source_reference}
    mapping = _mapping(columns, import_type, column_mapping, amazon_report)
    if amazon_report and str(mapping.get("keyword", "")).lower() in {"niche", "细分市场"}:
        raise MarketImportError("请映射实际搜索词列；细分市场名称没有同词搜索量口径")
    missing = required - set(mapping)
    metrics, asin_metrics, summary, matching, warnings, warning_count = _analyze(rows, mapping, import_type, keyword, source_rows, data_mode)
    top_products = []
    if amazon_report == "search_terms":
        warnings = [text for text in warnings if "可用定量指标" not in text]
        top_products, details = ranked_rows(rows, source_rows, mapping, keyword, data_mode)
        warnings.extend(details[:50])
        warning_count = len(warnings)
    elif amazon_report and not any(row["metric"] == "SEARCH_VOLUME" and row["source_type"] == "OBSERVED" and period_window(row["period"]) for row in metrics):
        warnings.append("未取得有明确周期的同词搜索量。请使用 YYYY-MM 或起止日期；频率排名不进入趋势。")
        warning_count += 1
    conflicts = {}
    for key in mapping:
        matches = [column for column in columns if column.lower() in FIELDS[key][1]]
        if len(matches) > 1 and (column_mapping is None or key not in column_mapping):
            conflicts[key] = matches
            warnings.append(f"{FIELDS[key][0]}对应多个原列，请明确选择一个")
    if missing:
        warnings.insert(0, "请映射必要字段：" + "、".join(FIELDS[key][0] for key in sorted(missing)))
    return {"columns": columns, "sheets": sheets, "sheet_name": chosen, "mapping": mapping,
            "available_fields": fields, "sheet_selection_required": False,
            "preview_rows": [{key: value[:500] if isinstance(value, str) else value for key, value in row.items()} for row in rows[:20]],
            "preview_source_rows": source_rows[:20],
            "row_count": len(rows), "matching_row_count": matching, "warnings": warnings,
            "warning_count": warning_count + bool(missing) + len(conflicts), "missing_fields": sorted(missing), "mapping_conflicts": conflicts,
            "available_metrics": metrics, "asin_metrics": asin_metrics, "competition_summary": summary, "marketplace": marketplace,
            "keyword": keyword, "import_type": import_type, "file_format": suffix[1:],
            "data_mode": data_mode, "source_reference": source_reference,
            **({"amazon_report": amazon_report, "keyword_top_products": top_products} if amazon_report else {})}


class MarketImportStore:
    def __init__(self, path=None, archive_dir=None):
        self.db = SelectionDB(path)
        self.archive_dir = Path(archive_dir or os.getenv("MARKET_IMPORT_ARCHIVE_DIR") or DEFAULT_ARCHIVE_DIR)

    def _public(self, payload, expected_id=None):
        if (payload.get("schema_version") != SCHEMA_VERSION or not isinstance(payload.get("import_id"), str)
                or (expected_id is not None and payload.get("import_id") != expected_id)
                or not isinstance(payload.get("available_metrics"), list) or not isinstance(payload.get("column_mapping"), dict)):
            raise SelectionDatabaseError("市场报告目录记录结构无效")
        record = {key: value for key, value in payload.items() if key != "raw_archive_path"}
        record["raw_download_url"] = f"/api/v1/import/market/{record['import_id']}/raw"
        return record

    def get(self, import_id):
        with self.db.read() as tx:
            document = tx.get(NAMESPACE, import_id)
            return self._public(document.payload, document.id) if document else None

    def list(self, marketplace, keyword):
        keyword = normalize_keyword(keyword)
        with self.db.read() as tx:
            return [self._public(document.payload, document.id) for document in tx.list(NAMESPACE)
                    if document.payload.get("marketplace") == marketplace and document.payload.get("keyword") == keyword]

    def commit(self, content: bytes, *, filename: str, import_type: str, keyword: str, report_date: str,
               marketplace="US", sheet_name=None, column_mapping=None, display_name=None,
               data_mode="unknown", source_reference=None, amazon_report=None):
        preview = preview_market_file(content, filename=filename, import_type=import_type, keyword=keyword,
                                      marketplace=marketplace, sheet_name=sheet_name, column_mapping=column_mapping,
                                      data_mode=data_mode, source_reference=source_reference, amazon_report=amazon_report)
        if preview["missing_fields"] or not preview["matching_row_count"]:
            raise MarketImportError("必要字段或当前范围的资料缺失，请先完成字段映射")
        if preview["mapping_conflicts"]:
            raise MarketImportError("存在多个可匹配原列，请预览并明确选择字段映射")
        try:
            captured = datetime.fromisoformat(str(report_date).replace("Z", "+00:00"))
            if captured.tzinfo is None:
                raise ValueError()
            captured = captured.astimezone(timezone.utc)
        except (ValueError, TypeError) as exc:
            raise MarketImportError("数据截止日期须为含时区的ISO时间") from exc
        if captured > datetime.now(timezone.utc):
            raise MarketImportError("数据截止日期不能晚于现在")
        raw_hash = hashlib.sha256(content).hexdigest()
        content_identity = {"hash": raw_hash, "marketplace": preview["marketplace"],
                    "keyword": preview["keyword"], "import_type": import_type, "sheet_name": preview["sheet_name"], "mapping": preview["mapping"]}
        content_id = "mc_" + hashlib.sha256(json.dumps(content_identity, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        identity = {**content_identity, "parser_version": PARSER_VERSION,
                    "data_mode": preview["data_mode"], "source_reference": preview["source_reference"]}
        if amazon_report:
            identity["amazon_report"] = amazon_report
        import_id = "mi_" + hashlib.sha256(json.dumps(identity, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        suffix = "." + preview["file_format"]
        self.archive_dir.mkdir(parents=True, exist_ok=True)
        destination = self.archive_dir / (raw_hash + suffix)
        intact = (destination.is_file() and not destination.is_symlink() and destination.stat().st_size <= MAX_BYTES
                  and hashlib.sha256(destination.read_bytes()).hexdigest() == raw_hash)
        if not intact:
            temporary = destination.with_name("." + destination.name + "." + uuid.uuid4().hex + ".tmp")
            try:
                descriptor = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                with os.fdopen(descriptor, "wb") as stream:
                    stream.write(content)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, destination)
            finally:
                temporary.unlink(missing_ok=True)
        now = datetime.now(timezone.utc).isoformat()
        record = {"schema_version": SCHEMA_VERSION, "parser_version": PARSER_VERSION, "import_id": import_id,
                  "content_id": content_id, "data_mode": preview["data_mode"], "source_reference": preview["source_reference"],
                  "source_declaration": "USER_DECLARED_NOT_INDEPENDENTLY_VERIFIED",
                  "display_name": str(display_name or Path(filename).name).strip()[:200], "filename": Path(filename).name,
                  "platform": "amazon", "marketplace": "US", "keyword": preview["keyword"],
                  "report_date": captured.isoformat(), "captured_at": captured.isoformat(), "imported_at": now,
                  "raw_file_hash": "sha256:" + raw_hash, "raw_archive_path": str(destination),
                  "import_type": import_type, "file_format": preview["file_format"], "sheet_name": preview["sheet_name"],
                  "column_mapping": preview["mapping"], "row_count": preview["row_count"],
                  "matching_row_count": preview["matching_row_count"], "warnings": preview["warnings"],
                  "warning_count": preview["warning_count"],
                  "available_metrics": preview["available_metrics"], "asin_metrics": preview["asin_metrics"], "competition_summary": preview["competition_summary"],
                  "date_source": "USER_CONFIRMED_DATA_CUTOFF"}
        if amazon_report:
            record.update(amazon_report=amazon_report, keyword_top_products=preview["keyword_top_products"])
        with self.db.write() as tx:
            existing = tx.get(NAMESPACE, import_id)
            if existing:
                return {"reused": True, "record": self._public(existing.payload, existing.id), "message": "已存在相同文件、范围和来源声明，保留原记录及数据日期"}
            content_record = tx.get(CONTENT_NAMESPACE, content_id)
            if content_record:
                anchor = content_record.payload
                if anchor.get("content_identity") != content_identity or not isinstance(anchor.get("report_date"), str):
                    raise SelectionDatabaseError("市场报告内容日期索引无效")
                record["report_date"] = record["captured_at"] = anchor["report_date"]
            else:
                tx.insert(CONTENT_NAMESPACE, content_id, {"content_identity": content_identity,
                          "report_date": record["report_date"]}, created_at=now)
            tx.insert(NAMESPACE, import_id, record, created_at=now)
        return {"reused": False, "record": self._public(record), "message": "报告原件和来源已归档，请在候选中复核后使用"}

    def original(self, import_id):
        with self.db.read() as tx:
            document = tx.get(NAMESPACE, import_id)
        if not document:
            return None
        record = document.payload
        self._public(record, document.id)
        raw_hash = str(record.get("raw_file_hash") or "").removeprefix("sha256:")
        suffix = record.get("file_format")
        if not re.fullmatch(r"[a-f0-9]{64}", raw_hash) or suffix not in {"csv", "xlsx", "json"}:
            raise SelectionDatabaseError("市场报告原件引用无效")
        from app.core.archive_paths import ArchivePathError, resolve_archive_path
        try:
            path = resolve_archive_path(record.get("raw_archive_path") or self.archive_dir / (raw_hash + "." + suffix),
                                        allowed_roots=[self.archive_dir])
        except ArchivePathError as exc:
            raise MarketImportError("报告原件缺失或恢复校验失败，可重新上传同一文件恢复原件；不会刷新原记录日期") from exc
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != raw_hash:
            raise MarketImportError("报告原件校验失败，请恢复原始文件")
        return path, record["filename"]


market_import_store = MarketImportStore()


def get_market_import(import_id: str):
    return market_import_store.get(import_id)


def list_market_imports(marketplace: str, keyword: str):
    return market_import_store.list(marketplace.strip().upper(), keyword)
