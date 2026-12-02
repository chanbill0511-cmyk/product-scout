"""Local import and normalization for user-supplied review samples."""

import csv
from datetime import date, datetime
from io import BytesIO, StringIO
import json
from math import isfinite
from pathlib import Path
import re
from zipfile import ZipFile

from openpyxl import load_workbook

MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_ROWS = 250
MAX_TEXT = 3000
FIELDS = {
    "text": ("text", "review", "reviewtext", "reviewcontent", "reviewbody", "content", "body", "评论", "评论正文", "评论内容", "评论原文", "评价内容"),
    "rating": ("rating", "stars", "star", "reviewrating", "评分", "星级", "评论星级", "评论评分"),
    "date": ("date", "reviewdate", "reviewtime", "日期", "评论日期", "评论时间"),
    "asin": ("asin", "childasin", "商品asin", "子asin", "子体asin", "评论asin"),
    "parent_asin": ("parentasin", "父asin", "父体asin"),
    "variant": ("variant", "variation", "style", "变体", "规格", "款式"),
    "verified": ("verified", "verifiedpurchase", "vp", "已验证购买", "是否验证购买"),
    "image": ("image", "images", "reviewimages", "图片", "评论图片", "图评"),
    "video": ("video", "videos", "reviewvideos", "视频", "评论视频"),
    "review_id": ("id", "reviewid", "评论id", "评论编号"),
}
ASIN_RE = re.compile(r"[A-Z0-9]{10}")


def redact(value):
    value = re.sub(r"https?://\S+|[\w.+-]+@[\w.-]+\.\w+|\b(?=[A-Z0-9]{10}\b)(?=[A-Z0-9]*\d)[A-Z0-9]{10}\b",
                   "[已隐藏]", value, flags=re.I)
    value = re.sub(r"(?<!\w)\+?\d[\d ().-]{6,}\d(?!\w)", "[已隐藏]", value)
    return " ".join(value.split())


def _decode(raw):
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("INVALID_REVIEW_ENCODING")


def _records(name, raw, pasted):
    if not raw:
        return ["text"], [(i, {"text": line.strip()}) for i, line in enumerate(pasted.splitlines(), 1) if line.strip()]
    suffix = Path(name).suffix.lower()
    if suffix == ".jsonl":
        rows = []
        for i, line in enumerate(_decode(raw).splitlines(), 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                row = None
            rows.append((i, row if isinstance(row, dict) else {}))
        return list(dict.fromkeys(key for _, row in rows for key in row)), rows
    if suffix == ".csv":
        sample = _decode(raw)
        try:
            dialect = csv.Sniffer().sniff(sample[:8192], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        rows = csv.reader(StringIO(sample, newline=""), dialect, strict=True)
        first = next(rows, ())
        return _tabular(first, rows)
    if suffix != ".xlsx":
        raise ValueError("REVIEW_FILE_TYPE")
    with ZipFile(BytesIO(raw)) as archive:
        if sum(item.file_size for item in archive.infolist()) > 20 * 1024 * 1024:
            raise ValueError("REVIEW_FILE_TOO_LARGE")
    wb = load_workbook(BytesIO(raw), read_only=True, data_only=True, keep_links=False)
    try:
        sheet = wb.worksheets[0]
        sheet.reset_dimensions()
        values = sheet.iter_rows(max_col=151, values_only=True)
        return _tabular(next(values, ()), values)
    finally:
        wb.close()


def _tabular(first, rows):
    headers = [str(value or "").strip() for value in first]
    if len(headers) != len(set(filter(None, headers))) + headers.count(""):
        raise ValueError("REVIEW_DUPLICATE_HEADERS")
    result = []
    for i, values in enumerate(rows, 2):
        if i > 5000:
            raise ValueError("REVIEW_ROW_LIMIT")
        if any(value not in (None, "") for value in values):
            result.append((i, {key: value for key, value in zip(headers, values) if key}))
        if len(result) > MAX_ROWS:
            raise ValueError("REVIEW_ROW_LIMIT")
    return list(filter(None, headers)), result


def _label(value):
    return re.sub(r"[\s_\-]+", "", value.casefold())


def _rating(value):
    match = re.fullmatch(r"([1-5])(?:\.0+)?(?:\s*(?:星|stars?|out of 5 stars))?", str(value or "").strip(), re.I)
    return int(match[1]) if match else None


def _date(value):
    if isinstance(value, date):
        return value.date().isoformat() if isinstance(value, datetime) else value.isoformat()
    value = str(value or "").strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%b %d, %Y", "%B %d, %Y", "%m/%d/%Y", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(value, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _flag(value, media=False):
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and isfinite(value) and value >= 0:
        return bool(value) if media or value in (0, 1) else None
    key = str(value).strip().casefold()
    if key in {"no", "false", "0", "否", "无", "未验证", "[]"}:
        return False
    if key in {"yes", "true", "1", "是", "有", "verified purchase", "已验证购买"}:
        return True
    if media and (key.startswith(("https://", "http://", '["http')) or key.isdigit()):
        return key != "0"
    return None


def parse_samples(name="", raw=b"", pasted="", mapping=None):
    if len(raw) > MAX_FILE_BYTES or len(pasted) > MAX_ROWS * (MAX_TEXT + 1):
        raise ValueError("REVIEW_FILE_TOO_LARGE")
    columns, rows = _records(name, raw, pasted)
    if len(rows) > MAX_ROWS or len(columns) > 150 or any(len(key) > 120 for key in columns):
        raise ValueError("REVIEW_ROW_LIMIT")
    normalized = {_label(key): key for key in columns}
    explicit = mapping or {}
    if any(key not in FIELDS or column not in columns for key, column in explicit.items()):
        raise ValueError("REVIEW_COLUMN_MAPPING")
    chosen = {field: explicit.get(field) or next((normalized[key] for key in names if key in normalized), None)
              for field, names in FIELDS.items()}
    samples, rejected, duplicates = [], [], 0
    if not chosen["text"] and rows:
        return {"columns": columns, "mapping": chosen, "samples": [], "rejected": [], "received": len(rows),
                "duplicates": 0, "needs_mapping": True}
    seen_ids, seen_content = set(), set()
    for number, row in rows:
        def get(field):
            return row.get(chosen[field])
        body = str(get("text") or "")
        text = redact(body)
        if len(body) > MAX_TEXT or not re.search(r"[^\W_]", text.replace("[已隐藏]", "")):
            rejected.append({"row": number, "reason": "正文超过 3000 字" if len(body) > MAX_TEXT else "缺少可分析正文"})
            continue
        upstream = str(get("review_id") or "").strip()
        rating = _rating(get("rating"))
        observed = _date(get("date"))
        source, parent = (str(get(key) or "").strip().upper() for key in ("asin", "parent_asin"))
        source = source if ASIN_RE.fullmatch(source) else None
        parent = parent if ASIN_RE.fullmatch(parent) else None
        key = (body.strip(), rating, observed, source)
        if (upstream and upstream in seen_ids) or key in seen_content:
            duplicates += 1
            continue
        if upstream:
            seen_ids.add(upstream)
        seen_content.add(key)
        samples.append({"id": f"R{len(samples) + 1}", "text": text, "rating": rating, "date": observed, "asin": source,
                        "parent_asin": parent, "variant": redact(str(get("variant") or ""))[:120] or None,
                        "verified": _flag(get("verified")), "image": _flag(get("image"), True), "video": _flag(get("video"), True)})
    return {"columns": columns, "mapping": chosen, "samples": samples, "rejected": rejected, "received": len(rows),
            "duplicates": duplicates, "needs_mapping": False}
