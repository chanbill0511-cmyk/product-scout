"""Read Amazon's report metadata and stream only useful keyword observations."""
from __future__ import annotations

import csv
from datetime import date
import gzip
import io
import math
import re
import unicodedata

import ijson
from ijson.common import ObjectBuilder

from app.services.amazon_keyword_reports import period_window

SEARCH_TERMS = "search_terms"
POE = "poe"
SP_TYPE = "GET_BRAND_ANALYTICS_SEARCH_TERMS_REPORT"
US = "ATVPDKIKX0DER"
MAX_FACTS = 5000
ASIN = re.compile(r"[A-Z0-9]{10}\Z")
DATE = re.compile(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}")
HEADERS = {
    "term": ("搜索词", "search term", "searchterm"),
    "rank": ("搜索频率排名", "search frequency rank", "searchfrequencyrank"),
    "updated": ("报告日期", "reporting date", "report date"),
    "market": ("商城", "站点", "marketplace"),
    "volume": ("搜索量(过去 360 天)", "search volume (past 360 days)", "search volume(past 360 days)"),
    "growth90": ("搜索量增长(过去 90 天)", "search volume growth (past 90 days)"),
    "growth180": ("搜索量增长(过去 180 天)", "search volume growth (past 180 days)"),
    "click": ("点击份额(过去 360 天)", "click share (past 360 days)"),
    "conversion": ("搜索转化率(过去 360 天)", "search conversion rate (past 360 days)"),
    "department": ("department name", "报告类目"),
    "clicked_category": ("点击量最高的分类", "top clicked category #1"),
    "clicked_category2": ("点击量第二的分类", "top clicked category #2"),
    "clicked_category3": ("点击量第 3 的分类", "点击量第三的分类", "top clicked category #3"),
}
for index, chinese in enumerate(("最高", "第二", "第三"), 1):
    HEADERS[f"asin{index}"] = (f"点击率最高的商品{index} (asin)", f"点击率最高的商品{index}(asin)",
        f"点击量第{index}的商品:asin", f"点击量{chinese}的商品:asin", f"#{index} clicked asin", f"clicked asin #{index}")
    HEADERS[f"click{index}"] = (f"点击量{chinese}的商品:点击份额", f"点击量第{index}的商品:点击份额",
        f"#{index} click share", f"click share #{index}")
    HEADERS[f"conv{index}"] = (f"点击量第{index}的商品:转化贡献占比", f"热门点击商品第{index}名:转化贡献占比",
        f"#{index} conversion share", f"conversion share #{index}")


class ReportFormatError(ValueError):
    pass


def normalized(value):
    return " ".join(unicodedata.normalize("NFKC", str(value or "")).casefold().split())


ALIASES = {normalized(alias).replace(" ", ""): field for field, aliases in HEADERS.items() for alias in aliases}


def weekly(start, end):
    period = period_window(f"{start} / {end}")
    if not period or period[2] != "WEEK":
        raise ReportFormatError("未识别完整的美国站周报周期")
    return start, end


def dates(text):
    return [date(*map(int, re.split(r"[-/]", value))).isoformat() for value in DATE.findall(text)]


def number(value, *, integer=False, percent_points=False, ratio=False):
    text = str(value or "").strip().replace(",", "")
    if value == 0:
        text = "0"
    if not text or text in {"-", "—", "N/A"}:
        return None
    try:
        explicit_percent = text.endswith("%")
        v = float(text.rstrip("%"))
        if explicit_percent or percent_points:
            v /= 100
        if not math.isfinite(v) or (ratio and not 0 <= v <= 1):
            return None
        if integer:
            return int(v) if v >= 0 and v.is_integer() else None
        return v
    except (ValueError, OverflowError):
        return None


def csv_header(reader):
    notes = []
    for _ in range(24):
        row = next(reader, None)
        if row is None:
            break
        fields = {ALIASES.get(normalized(value).replace(" ", "")): index for index, value in enumerate(row)}
        fields.pop(None, None)
        if "term" in fields and "asin1" in fields:
            if "volume" in fields:
                return POE, fields, notes
            if "rank" in fields:
                return SEARCH_TERMS, fields, notes
        notes.extend(str(value).strip() for value in row if value)
    raise ReportFormatError("未识别 POE 或 Amazon Search Terms 原始报表表头")


def report_reader(binary):
    prefix = binary.peek(32)[:32]
    if prefix.startswith(b"\x1f\x8b"):
        gzip_stream = io.BufferedReader(gzip.GzipFile(fileobj=binary))
        return gzip_stream, gzip_stream.peek(32)[:32]
    return binary, prefix


def visible_csv_header(path):
    with path.open("rb") as file:
        sample = file.read(64 * 1024)
    encoding = "utf-16" if sample[:2] in {b"\xff\xfe", b"\xfe\xff"} else "utf-8-sig"
    return csv_header(csv.reader(io.StringIO(sample.decode(encoding, errors="ignore"))))[0]


def parse_csv(binary, expected_week):
    encoding = "utf-16" if binary.peek(2)[:2] in {b"\xff\xfe", b"\xfe\xff"} else "utf-8-sig"
    reader = csv.reader(io.TextIOWrapper(binary, encoding=encoding, newline=""), strict=True)
    kind, fields, notes = csv_header(reader)
    note_text = " ".join(notes)
    windows = dates(note_text)
    if kind == POE:
        niche = next((re.split(r"[:：]", note, maxsplit=1)[1].strip()
                      for note in notes if re.match(r"^(?:细分市场名称|niche name)\s*[:：]", note, re.I)), "")
        if not niche or len(windows) != 1:
            raise ReportFormatError("POE 缺少细分市场名称或官方更新时间")
        metadata = {"kind": kind, "niche": niche[:240], "period_end": windows[0], "window_days": 360}
    else:
        if len(windows) >= 2:
            start, end = weekly(*windows[:2])
        elif expected_week:
            start, end = weekly(*expected_week)
        else:
            raise ReportFormatError("Search Terms 文件缺少完整周报周期")
        if expected_week and (start, end) != expected_week:
            raise ReportFormatError("周报文件的统计周期与任务不一致")
        metadata = {"kind": kind, "period_start": start, "period_end": end}

    def entries():
        while True:
            line = reader.line_num + 1
            row = next(reader, None)
            if row is None:
                break
            if not any(row):
                continue

            def get(key):
                i = fields.get(key)
                return row[i].strip() if i is not None and i < len(row) else ""

            reported = get("updated")
            if kind == SEARCH_TERMS and reported and dates(reported) != [metadata["period_end"]]:
                raise ReportFormatError("Search Terms 行日期与周报截止日期不一致")
            marketplace = normalized(get("market"))
            if marketplace and marketplace not in {"美国", "美国站", "us", "united states", "amazon.com", US.casefold()}:
                raise ReportFormatError("报表包含非美国站记录")
            term = get("term")
            if not term or len(term) > 300:
                yield None
                continue
            products = []
            for i in (1, 2, 3):
                asin = get(f"asin{i}").upper()
                if ASIN.fullmatch(asin):
                    products.append(dict(asin=asin, click_rank=i,
                        click_share=number(get(f"click{i}"), percent_points=kind == SEARCH_TERMS, ratio=True),
                        conversion_share=number(get(f"conv{i}"), percent_points=kind == SEARCH_TERMS, ratio=True)))
            clicked = [name[:120] for key in ("clicked_category", "clicked_category2", "clicked_category3")
                       if (name := get(key)) and name != "-"]
            result = dict(keyword=term, row=line, products=products, department=get("department")[:100] or None,
                          clicked_category=get("clicked_category")[:100] or None, clicked_categories=clicked)
            if kind == POE:
                result.update(search_volume=number(get("volume"), integer=True), growth90=number(get("growth90")),
                              growth180=number(get("growth180")), click_share=number(get("click"), ratio=True),
                              search_conversion_rate=number(get("conversion"), ratio=True))
            else:
                result["frequency_rank"] = number(get("rank"), integer=True)
            yield result

    return metadata, entries()


def json_entries(binary, metadata, expected_week):
    specs = None
    root = "dataByDepartmentAndSearchTerm"
    builder = capture = None
    line = 0
    has_rows_array = False
    for prefix, event, value in ijson.parse(binary, use_float=True):
        if prefix == root and event == "start_array":
            has_rows_array = True
        if capture is None and prefix in {"reportSpecification", f"{root}.item"} and event == "start_map":
            capture, builder = prefix, ObjectBuilder()
        if capture is None:
            continue
        builder.event(event, value)
        if prefix != capture or event != "end_map":
            continue
        data = builder.value
        source, capture = capture, None
        if source == "reportSpecification":
            specs = data
            continue
        line += 1
        term, asin = data.get("searchTerm"), str(data.get("clickedAsin") or "")
        if not isinstance(term, str) or not term.strip() or len(term) > 300:
            yield None
            continue
        products = [dict(asin=asin, click_rank=number(data.get("clickShareRank"), integer=True),
                         click_share=number(data.get("clickShare"), ratio=True),
                         conversion_share=number(data.get("conversionShare"), ratio=True))] if ASIN.fullmatch(asin) else []
        yield dict(keyword=term.strip(), row=line, products=products, department=str(data.get("departmentName") or "")[:100] or None,
                   frequency_rank=number(data.get("searchFrequencyRank"), integer=True))
    if (not has_rows_array or not specs or specs.get("reportType") != SP_TYPE or specs.get("marketplaceIds") != [US]
            or (specs.get("reportOptions") or {}).get("reportPeriod") != "WEEK"):
        raise ReportFormatError("SP-API 文件类型、美国站或周期不匹配")
    start, end = weekly(str(specs.get("dataStartTime") or "")[:10], str(specs.get("dataEndTime") or "")[:10])
    if expected_week and (start, end) != expected_week:
        raise ReportFormatError("SP-API 文件周期与申请任务不一致")
    metadata.update(period_start=start, period_end=end)


def parse_report(binary, *, focus=(), expected_week=None, minimum_scope_share=None, clicked_filter=""):
    stream, prefix = report_reader(binary)
    if prefix.removeprefix(b"\xef\xbb\xbf").lstrip().startswith(b"{"):
        if prefix.startswith(b"\xef\xbb\xbf"):
            stream.read(3)
        metadata = {"kind": SEARCH_TERMS}
        entries = json_entries(stream, metadata, expected_week)
    else:
        metadata, entries = parse_csv(stream, expected_week)
    phrases = sorted({normalized(word) for word in focus if normalized(word)}) if metadata["kind"] == SEARCH_TERMS else []
    matcher = re.compile("|".join(re.escape(word) for word in phrases)) if phrases else None
    category = normalized(clicked_filter)
    tokens = re.compile(r"[^\W_]+", re.UNICODE)
    query_tokens = {word: set(tokens.findall(word)) for word in phrases} if category or minimum_scope_share is not None else {}
    query_tokens = {word: parts for word, parts in query_tokens.items() if parts}
    facts = {}
    total = valid = matched = 0

    def order(fact):
        return fact.get("frequency_rank") or math.inf, fact["row"]

    for fact in entries:
        total += 1
        if total > 18_000_000:
            raise ReportFormatError("报表超出 1800 万行的后台处理范围")
        if not fact:
            continue
        valid += 1
        if category and category not in {normalized(value) for value in fact.get("clicked_categories", [])}:
            continue
        term = normalized(fact["keyword"])
        if metadata["kind"] == SEARCH_TERMS and matcher and not matcher.search(term):
            if not query_tokens or not any(words.issubset(set(tokens.findall(term))) for words in query_tokens.values()):
                continue
        matched += 1
        key = normalized(fact["keyword"]), fact.get("department") or ""
        prior = facts.get(key)
        if prior:
            # The JSON report lists one row per clicked ASIN. Retain each actual
            # ranked observation once and keep the original source row.
            products = {item["asin"]: item for item in prior["products"]}
            for item in fact["products"]:
                products.setdefault(item["asin"], {**item, "row": fact["row"]})
            prior["products"] = sorted(products.values(), key=lambda item: item.get("click_rank") or math.inf)[:3]
        else:
            facts[key] = fact
        if len(facts) >= MAX_FACTS * 2:
            facts = dict(sorted(facts.items(), key=lambda item: order(item[1]))[:MAX_FACTS])
    if total and not valid:
        raise ReportFormatError("报表没有可识别的搜索词")
    if minimum_scope_share is not None and (not (matcher or category) or not valid or not matched or matched / valid < minimum_scope_share):
        raise ReportFormatError("下载文件含过多筛选范围外关键词，已暂停此下载方案")
    selected = sorted(facts.values(), key=order)[:MAX_FACTS]
    selected_terms = [normalized(fact["keyword"]) for fact in selected]
    covered = [phrase for phrase in phrases if any(
        phrase in term or (phrase in query_tokens and query_tokens[phrase].issubset(tokens.findall(term)))
        for term in selected_terms)]
    return {**metadata, "rows": total, "valid_rows": valid, "matched_rows": matched, "phrases": phrases,
            "filter_verified": minimum_scope_share is not None, "facts": selected, "covered_phrases": covered,
            **({"clicked_filter": clicked_filter} if category else {})}
