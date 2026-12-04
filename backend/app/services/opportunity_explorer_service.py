"""Amazon Product Opportunity Explorer 官方报告解析与版本化。

报告列名会随站点、语言和导出版本变化，因此解析器采用显式别名映射：
只保存报告真实存在的数据，未知字段保持缺失，不用零值或模拟数据补齐。
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import shutil
import statistics
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


PARSER_VERSION = "oe-export-v1"
SOURCE_TYPE = "AMAZON_OPPORTUNITY_EXPLORER_EXPORT"
SOURCE_MODE = "USER_OFFICIAL_EXPORT"
DEFAULT_ARCHIVE_DIR = Path(__file__).resolve().parents[3] / "data" / "opportunity_explorer"
MAX_NORMALIZED_ROWS = 2000


COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "marketplace": ("marketplace", "market place", "站点", "商城", "市场"),
    "niche_id": ("niche id", "niche_id", "细分市场id", "细分市场 id", "机会id", "机会 id"),
    "niche_name": ("niche", "niche name", "niche_name", "细分市场", "机会名称", "细分市场名称"),
    "report_date": ("report date", "report_date", "snapshot date", "数据日期", "报告日期", "快照日期"),
    "asin": ("asin", "reference asin", "top asin", "参考 asin", "商品 asin", "竞品 asin"),
    "browse_node_id": (
        "browse node", "browse node id", "browse_node_id", "browse node id(s)",
        "类目节点", "类目节点 id", "浏览节点", "浏览节点 id",
    ),
    "search_term": ("search term", "search_term", "keyword", "关键词", "搜索词", "热门搜索词"),
    "search_volume": (
        "search volume", "search_volume", "customer searches", "搜索量", "搜索次数", "客户搜索量",
    ),
    "search_volume_growth": (
        "search volume growth", "search_volume_growth", "growth", "搜索量增长", "增长率", "搜索增长率",
    ),
    "conversion_rate": (
        "conversion rate", "conversion_rate", "purchase conversion", "转化率", "购买转化率",
    ),
    "units_sold": ("units sold", "units_sold", "purchases", "销量", "购买量", "售出件数"),
    "average_price": ("average price", "avg price", "average_price", "均价", "平均价格", "平均售价"),
    "product_count": ("product count", "products", "product_count", "产品数量", "商品数量"),
    "brand_count": ("brand count", "brands", "brand_count", "品牌数量"),
    "seller_count": ("seller count", "sellers", "seller_count", "卖家数量"),
    "saturation": (
        "saturation", "niche saturation", "competition", "竞争饱和度", "饱和度", "竞争强度",
    ),
    "unmet_demand": (
        "unmet demand", "unmet_demand", "customer need", "需求缺口", "未满足需求", "未满足的需求",
    ),
    "seasonality": ("seasonality", "seasonal trend", "季节性", "季节趋势"),
    "review_topic": ("review topic", "review_topic", "评价主题", "评论主题", "评论痛点"),
    "return_topic": ("return topic", "return_topic", "退货主题", "退货原因"),
    "ai_summary": (
        "ai summary", "ai insight", "opportunity insight", "amazon ai", "ai摘要", "ai 洞察", "机会洞察",
    ),
}

NUMERIC_FIELDS = {
    "search_volume",
    "search_volume_growth",
    "conversion_rate",
    "units_sold",
    "average_price",
    "product_count",
    "brand_count",
    "seller_count",
    "saturation",
}


class OpportunityExplorerError(ValueError):
    pass


def parse_opportunity_explorer_report(
    content: bytes,
    *,
    filename: str,
    project_id: str,
    marketplace: str = "",
    seller_account_alias: str = "default",
    report_date: str = "",
    niche_id: str = "",
    niche_name: str = "",
    archive_dir: Optional[Path] = None,
    column_mapping: Optional[dict[str, str]] = None,
) -> dict:
    if not content:
        raise OpportunityExplorerError("报告文件为空")
    suffix = Path(filename or "").suffix.lower()
    if suffix not in {".csv", ".xlsx"}:
        raise OpportunityExplorerError("仅支持 Amazon 官方导出的 CSV 或 XLSX 文件")

    digest = hashlib.sha256(content).hexdigest()
    rows, columns, sheet_name = _read_rows(content, suffix)
    if not rows:
        raise OpportunityExplorerError("报告中没有可解析的数据行")

    mapping = _resolve_columns(columns)
    for canonical, source_column in (column_mapping or {}).items():
        if canonical in COLUMN_ALIASES and source_column in columns:
            mapping[canonical] = source_column
    recognized = sorted(mapping)
    if not recognized:
        raise OpportunityExplorerError("未识别到 Opportunity Explorer 字段，请检查是否为官方导出报告")

    normalized_rows: list[dict] = []
    for raw in rows[:MAX_NORMALIZED_ROWS]:
        item = {}
        for canonical, source_column in mapping.items():
            value = raw.get(source_column)
            if canonical in NUMERIC_FIELDS:
                parsed = _parse_number(value)
                if parsed is not None:
                    item[canonical] = parsed
            else:
                cleaned = _clean_text(value)
                if cleaned:
                    item[canonical] = cleaned
        if item:
            normalized_rows.append(item)

    if not normalized_rows:
        raise OpportunityExplorerError("字段已识别，但没有可用数据")

    resolved_marketplace = (
        _clean_text(marketplace)
        or _first_value(normalized_rows, "marketplace")
        or "UNKNOWN"
    ).upper()
    resolved_report_date = (
        _clean_text(report_date)
        or _first_value(normalized_rows, "report_date")
        or datetime.now(timezone.utc).date().isoformat()
    )
    resolved_niche_id = _clean_text(niche_id) or _first_value(normalized_rows, "niche_id")
    resolved_niche_name = _clean_text(niche_name) or _first_value(normalized_rows, "niche_name")
    metrics = _aggregate_metrics(normalized_rows)
    score = score_amazon_opportunity(metrics, normalized_rows)
    warnings = []
    if len(rows) > MAX_NORMALIZED_ROWS:
        warnings.append(f"标准化预览仅保存前 {MAX_NORMALIZED_ROWS} 行；原始报告已完整归档")
    for required_group, label in (
        ({"search_volume", "units_sold", "conversion_rate"}, "需求指标"),
        ({"saturation", "product_count", "brand_count", "seller_count"}, "竞争指标"),
        ({"unmet_demand", "review_topic", "return_topic"}, "需求缺口/痛点"),
    ):
        if not required_group.intersection(recognized):
            warnings.append(f"报告未包含{label}")

    archive_root = Path(archive_dir or DEFAULT_ARCHIVE_DIR) / _safe_segment(project_id)
    archive_root.mkdir(parents=True, exist_ok=True)
    archive_path = archive_root / f"{digest}{suffix}"
    if not archive_path.exists():
        temporary = archive_path.with_name(f".{archive_path.name}.{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("xb") as output:
                output.write(content)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, archive_path)
        finally:
            temporary.unlink(missing_ok=True)

    imported_at = _now_iso()
    return_topics = _unique_values(normalized_rows, "return_topic", 20)
    snapshot = {
        "snapshot_id": str(uuid.uuid4()),
        "source_type": SOURCE_TYPE,
        "source_mode": SOURCE_MODE,
        "source_name": "Amazon Product Opportunity Explorer",
        "marketplace": resolved_marketplace,
        "seller_account_alias": _clean_text(seller_account_alias) or "default",
        "niche_id": resolved_niche_id,
        "niche_name": resolved_niche_name,
        "report_date": resolved_report_date,
        "imported_at": imported_at,
        "captured_at": resolved_report_date,
        "filename": Path(filename).name,
        "raw_file_hash": f"sha256:{digest}",
        "raw_archive_path": str(archive_path),
        "parser_version": PARSER_VERSION,
        "sheet_name": sheet_name,
        "columns": columns,
        "column_mapping": mapping,
        "recognized_fields": recognized,
        "row_count": len(rows),
        "normalized_row_count": len(normalized_rows),
        "rows": normalized_rows,
        "metrics": metrics,
        "top_search_terms": _top_values(normalized_rows, "search_term", "search_volume", 20),
        "related_asins": _unique_values(normalized_rows, "asin", 50),
        "browse_node_ids": _unique_values(normalized_rows, "browse_node_id", 20),
        "unmet_demand": _unique_values(normalized_rows, "unmet_demand", 20),
        "review_topics": _unique_values(normalized_rows, "review_topic", 20),
        "return_topics": return_topics,
        "return_risk": {
            "status": "review_required" if return_topics else "not_reported",
            "topic_count": len(return_topics),
            "topics": return_topics,
            "score_effect": 0,
            "note": "退货主题不计入机会分；存在时必须形成设计、包装或验货闭环",
        },
        "seasonality": _unique_values(normalized_rows, "seasonality", 24),
        "amazon_ai_summaries": _unique_values(normalized_rows, "ai_summary", 10),
        "score": score,
        "warnings": warnings,
        "is_scoring_eligible": True,
        "immutable": True,
    }
    return snapshot


def preview_opportunity_explorer_report(content: bytes, *, filename: str) -> dict:
    suffix = Path(filename or "").suffix.lower()
    if suffix not in {".csv", ".xlsx"}:
        raise OpportunityExplorerError("仅支持 Amazon 官方导出的 CSV 或 XLSX 文件")
    rows, columns, sheet_name = _read_rows(content, suffix)
    if not rows:
        raise OpportunityExplorerError("报告中没有可解析的数据行")
    mapping = _resolve_columns(columns)
    return {
        "filename": Path(filename).name,
        "sheet_name": sheet_name,
        "columns": columns,
        "row_count": len(rows),
        "detected_mapping": mapping,
        "unmapped_columns": [column for column in columns if column not in mapping.values()],
        "available_fields": [
            {"key": key, "aliases": list(aliases)}
            for key, aliases in COLUMN_ALIASES.items()
        ],
        "sample_rows": rows[:5],
        "ready": bool(
            {"search_volume", "units_sold", "conversion_rate"}.intersection(mapping)
            and (
                {"unmet_demand", "saturation", "product_count", "brand_count", "seller_count"}.intersection(mapping)
            )
        ),
        "warnings": [
            message
            for condition, message in (
                (
                    not {"search_volume", "units_sold", "conversion_rate"}.intersection(mapping),
                    "未识别需求指标，请手动映射搜索量、销量或转化率",
                ),
                (
                    not {"unmet_demand", "saturation", "product_count", "brand_count", "seller_count"}.intersection(mapping),
                    "未识别需求缺口或竞争指标，请手动映射",
                ),
            )
            if condition
        ],
    }


def score_amazon_opportunity(metrics: dict, rows: list[dict]) -> dict:
    components: dict[str, dict] = {}

    demand_value = _metric_first(metrics, "search_volume", "units_sold", "conversion_rate")
    if demand_value is not None:
        demand = _bounded_log_score(demand_value) if metrics.get("search_volume") is not None else _bounded_pct_score(demand_value)
        components["demand_strength"] = {"score": demand, "weight": 30, "evidence": "official_export"}

    gap_values = _unique_values(rows, "unmet_demand", 50)
    conversion = metrics.get("conversion_rate")
    if gap_values:
        gap_score = min(100, 55 + len(gap_values) * 5)
        components["demand_gap"] = {"score": gap_score, "weight": 25, "evidence": "unmet_demand"}
    elif conversion is not None:
        components["demand_gap"] = {
            "score": round(max(0, 100 - _bounded_pct_score(conversion))),
            "weight": 25,
            "evidence": "conversion_gap",
        }

    saturation = metrics.get("saturation")
    competition_count = _metric_first(metrics, "product_count", "brand_count", "seller_count")
    if saturation is not None:
        components["competition_accessibility"] = {
            "score": round(max(0, 100 - _bounded_pct_score(saturation))),
            "weight": 20,
            "evidence": "saturation",
        }
    elif competition_count is not None:
        components["competition_accessibility"] = {
            "score": round(max(0, 100 - _bounded_log_score(competition_count))),
            "weight": 20,
            "evidence": "competition_count",
        }

    # 退货风险不能因为主题多而增加机会分；这里只使用评价改良主题。
    pain_count = len(_unique_values(rows, "review_topic", 50))
    if pain_count:
        components["review_improvement"] = {
            "score": min(100, 45 + pain_count * 6),
            "weight": 15,
            "evidence": "review_return_topics",
        }

    growth = metrics.get("search_volume_growth")
    seasonality_values = _unique_values(rows, "seasonality", 50)
    if growth is not None or seasonality_values:
        growth_score = 50 if growth is None else min(100, max(0, 50 + _pct_fraction(growth) * 100))
        components["trend_stability"] = {
            "score": round(growth_score),
            "weight": 10,
            "evidence": "growth_and_seasonality",
        }

    available_weight = sum(item["weight"] for item in components.values())
    total = (
        round(sum(item["score"] * item["weight"] for item in components.values()) / available_weight)
        if available_weight
        else None
    )
    return {
        "total": total,
        "components": components,
        "coverage": round(available_weight / 100, 2),
        "scoring_version": "amazon-opportunity-v1",
        "note": "仅对报告实际包含的官方字段重归一化计算；Amazon AI 文本不参与数值评分",
    }


def is_snapshot_fresh(snapshot: dict, max_age_days: int = 180) -> bool:
    value = snapshot.get("report_date") or snapshot.get("captured_at") or snapshot.get("imported_at")
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - parsed).days <= max_age_days
    except (TypeError, ValueError):
        return False


def _read_rows(content: bytes, suffix: str) -> tuple[list[dict], list[str], Optional[str]]:
    if suffix == ".csv":
        text = _decode_csv(content)
        reader = csv.DictReader(io.StringIO(text))
        columns = [str(item or "").strip() for item in (reader.fieldnames or []) if str(item or "").strip()]
        return [dict(row) for row in reader], columns, None

    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise OpportunityExplorerError("XLSX 解析组件未安装，请先安装 openpyxl 或导出为 CSV") from exc
    workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    sheet = workbook.active
    iterator = sheet.iter_rows(values_only=True)
    try:
        header = next(iterator)
    except StopIteration:
        return [], [], sheet.title
    columns = [str(value or "").strip() for value in header]
    rows = []
    for values in iterator:
        row = {columns[index]: value for index, value in enumerate(values) if index < len(columns) and columns[index]}
        if any(value not in (None, "") for value in row.values()):
            rows.append(row)
    workbook.close()
    return rows, [item for item in columns if item], sheet.title


def _decode_csv(content: bytes) -> str:
    for encoding in ("utf-8-sig", "gb18030", "utf-16"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise OpportunityExplorerError("无法解析报告编码，请使用 UTF-8、GB18030 或 UTF-16")


def _resolve_columns(columns: list[str]) -> dict[str, str]:
    normalized = {_normalize_header(column): column for column in columns}
    mapping = {}
    for canonical, aliases in COLUMN_ALIASES.items():
        for alias in aliases:
            source = normalized.get(_normalize_header(alias))
            if source:
                mapping[canonical] = source
                break
    return mapping


def _normalize_header(value: Any) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", str(value or "").strip().lower())


def _parse_number(value: Any) -> Optional[float]:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = str(value).strip().replace(",", "").replace("$", "").replace("¥", "").replace("￥", "")
    multiplier = 1.0
    if text.lower().endswith("k"):
        multiplier, text = 1000.0, text[:-1]
    elif text.lower().endswith("m"):
        multiplier, text = 1_000_000.0, text[:-1]
    is_pct = text.endswith("%")
    text = text.rstrip("%").strip()
    try:
        number = float(text) * multiplier
        return number / 100 if is_pct else number
    except ValueError:
        return None


def _aggregate_metrics(rows: list[dict]) -> dict:
    metrics = {}
    for field in NUMERIC_FIELDS:
        values = [float(row[field]) for row in rows if isinstance(row.get(field), (int, float))]
        if not values:
            continue
        if field in {"search_volume", "units_sold"}:
            metrics[field] = round(sum(values), 4)
        else:
            metrics[field] = round(statistics.fmean(values), 4)
    return metrics


def _top_values(rows: list[dict], value_field: str, weight_field: str, limit: int) -> list[dict]:
    values: dict[str, float] = {}
    for row in rows:
        label = _clean_text(row.get(value_field))
        if not label:
            continue
        weight = row.get(weight_field)
        values[label] = max(values.get(label, 0), float(weight) if isinstance(weight, (int, float)) else 0)
    return [
        {"value": label, "weight": weight}
        for label, weight in sorted(values.items(), key=lambda item: item[1], reverse=True)[:limit]
    ]


def _unique_values(rows: list[dict], field: str, limit: int) -> list[str]:
    seen = []
    for row in rows:
        value = _clean_text(row.get(field))
        if value and value not in seen:
            seen.append(value)
        if len(seen) >= limit:
            break
    return seen


def _first_value(rows: list[dict], field: str) -> str:
    for row in rows:
        value = _clean_text(row.get(field))
        if value:
            return value
    return ""


def _metric_first(metrics: dict, *fields: str) -> Optional[float]:
    for field in fields:
        value = metrics.get(field)
        if isinstance(value, (int, float)):
            return float(value)
    return None


def _bounded_log_score(value: float) -> float:
    return round(max(0, min(100, math.log10(max(1, float(value))) / 6 * 100)))


def _pct_fraction(value: float) -> float:
    return float(value) if abs(float(value)) <= 1 else float(value) / 100


def _bounded_pct_score(value: float) -> float:
    return max(0, min(100, _pct_fraction(value) * 100))


def _clean_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _safe_segment(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", value or "unbound")[:100]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
