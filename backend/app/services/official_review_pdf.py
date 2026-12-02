"""Render the same local report used by Markdown export as a downloadable PDF."""

from functools import lru_cache
from html import unescape
from io import BytesIO
from pathlib import Path
import re
from xml.sax.saxutils import escape

from reportlab.graphics.shapes import Drawing, Rect
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont, TTFError
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Table, TableStyle


ACCENT = colors.HexColor("#136c65")
INK = colors.HexColor("#17262a")
MUTED = colors.HexColor("#526267")
LINE = colors.HexColor("#dce7e6")
LEFT = RIGHT = 40
TOP = BOTTOM = 49


@lru_cache(maxsize=1)
def _font():
    for path in (
        "/System/Library/Fonts/STHeiti Light.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    ):
        if Path(path).is_file():
            try:
                pdfmetrics.registerFont(TTFont("ProductScoutCJK", path, subfontIndex=0))
                return "ProductScoutCJK"
            except (OSError, TTFError):
                continue
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    return "STSong-Light"


def _paragraph(value, style):
    return Paragraph(escape(unescape(value.replace(r"\|", "|"))), style)


def _feedback_chart(rows, width, base):
    if rows[0] != ["方向", "主题", "提及次数"]:
        return None
    entries = rows[1:]
    if not 1 <= len(entries) <= 8 or any(
        direction not in {"正向", "负向"} or not re.fullmatch(r"[0-9]{1,16}", count)
        for direction, _, count in entries
    ):
        return None
    maximum = max(1, *(int(row[2]) for row in entries))
    label = ParagraphStyle("chart_label", parent=base, fontSize=9.5, leading=14, spaceBefore=5, spaceAfter=2)
    heading = ParagraphStyle("chart_heading", parent=base, fontSize=11.5, textColor=ACCENT, spaceAfter=4)
    bar_width = width / 2 - 24
    columns = []
    for direction, foreground, track in (
        ("正向", "#43836e", "#eaf1ee"), ("负向", "#b87545", "#f6eee5"),
    ):
        column = [_paragraph(f"{direction}主题", heading)]
        for side, topic, count in entries:
            if side != direction:
                continue
            column.append(_paragraph(f"{topic}　{count} 次", label))
            bar = Drawing(bar_width, 5)
            bar.add(Rect(0, 0, bar_width, 4, strokeColor=None, fillColor=colors.HexColor(track)))
            if int(count):
                bar.add(Rect(0, 0, bar_width * int(count) / maximum, 4,
                             strokeColor=None, fillColor=colors.HexColor(foreground)))
            column.append(bar)
        if len(column) == 1:
            column.append(_paragraph("暂无可绘制的提及次数。", label))
        columns.append(column)
    chart = Table([columns], colWidths=[width / 2] * 2, hAlign="LEFT", spaceAfter=10)
    chart.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOX", (0, 0), (-1, -1), .5, LINE),
        ("LINEBEFORE", (1, 0), (1, 0), .5, LINE),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
    ]))
    return chart


def render_pdf(markdown: str, asin: str) -> bytes:
    font = _font()
    base = ParagraphStyle("body", fontName=font, fontSize=10.5, leading=16, wordWrap="CJK",
                          alignment=TA_LEFT, textColor=INK, spaceAfter=5, splitLongWords=True)
    table_cell = ParagraphStyle("cell", parent=base, fontSize=9.5, leading=14, spaceAfter=0)
    small = ParagraphStyle("detail", parent=base, fontSize=9, leading=14, textColor=MUTED, leftIndent=12)
    appendix = ParagraphStyle("appendix", parent=base, fontSize=9, leading=12, spaceAfter=2)
    appendix_detail = ParagraphStyle("appendix_detail", parent=appendix, textColor=MUTED, leftIndent=12)
    brief_title = ParagraphStyle("brief_title", parent=base, fontSize=13, leading=20, textColor=ACCENT)
    action = ParagraphStyle("action", parent=base, backColor=colors.HexColor("#edf5ef"),
                            borderPadding=5, leftIndent=6, rightIndent=6, spaceBefore=4, spaceAfter=7)
    chart_caption = ParagraphStyle("chart_caption", parent=base, fontSize=9, textColor=MUTED, keepWithNext=True)
    styles = {
        "#": ParagraphStyle("title", parent=base, fontSize=22, leading=30, textColor=ACCENT,
                            spaceAfter=12, keepWithNext=True),
        "##": ParagraphStyle("section", parent=base, fontSize=16, leading=23, textColor=ACCENT,
                             spaceBefore=12, spaceAfter=6, keepWithNext=True),
        "###": ParagraphStyle("heading", parent=base, fontSize=12, leading=18,
                              spaceBefore=7, keepWithNext=True),
    }
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=LEFT, rightMargin=RIGHT,
                            topMargin=TOP, bottomMargin=BOTTOM, title=f"ProductScout Review {asin}",
                            author="ProductScout")
    story, rows, quotes = [], [], []
    in_appendix = False

    def flush_table():
        if not rows:
            return
        chart = _feedback_chart(rows, doc.width, base)
        if chart is not None:
            story.append(chart)
            rows.clear()
            return
        shares = {
            ("主题", "正向表现", "负向表现"): (.24, .38, .38),
            ("痛点", "官方指标", "线索强度"): (.26, .51, .23),
        }.get(tuple(rows[0]), (.14, .27, .59))
        table = LongTable([[_paragraph(cell, table_cell) for cell in row] for row in rows],
                          colWidths=[doc.width * share for share in shares],
                          repeatRows=1, hAlign="LEFT", spaceAfter=8)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8f5f3")),
            ("LINEBELOW", (0, 0), (-1, -1), .5, LINE),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 3 if in_appendix else 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3 if in_appendix else 5),
        ]))
        story.append(table)
        rows.clear()

    def flush_quotes():
        if not quotes:
            return
        brief = Table([[[_paragraph(value, brief_title if index == 0 else base)
                          for index, value in enumerate(quotes)]]], colWidths=[doc.width],
                      hAlign="LEFT", spaceAfter=8)
        brief.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (0, 0), colors.HexColor("#f1f7f2")),
            ("LINEBEFORE", (0, 0), (0, 0), 2, ACCENT),
            ("LEFTPADDING", (0, 0), (0, 0), 12),
            ("RIGHTPADDING", (0, 0), (0, 0), 12),
            ("TOPPADDING", (0, 0), (0, 0), 9),
            ("BOTTOMPADDING", (0, 0), (0, 0), 7),
        ]))
        story.append(brief)
        quotes.clear()

    for line in markdown.splitlines():
        if line.startswith("> ") and len(quotes) < 3 and len(line) < 500:
            flush_table()
            quotes.append(line[2:])
            continue
        flush_quotes()
        if line.startswith("|") and line.endswith("|"):
            cells = re.split(r"(?<!\\)\|", line[1:-1])
            if len(cells) == 3:
                if not all(re.fullmatch(r"\s*:?-+:?\s*", cell) for cell in cells):
                    rows.append([cell.strip() for cell in cells])
                continue
        flush_table()
        if not line.strip():
            continue
        prefix, _, rest = line.partition(" ")
        if prefix in styles and rest:
            if prefix == "##" and rest == "证据附录":
                in_appendix = True
            story.append(_paragraph(rest, styles[prefix]))
        elif line.startswith("- 怎么验　") or line.startswith("- 验完怎么决定　"):
            story.append(_paragraph(line[2:], action))
        elif line.startswith("- 来源　"):
            story.append(_paragraph(line[2:], small))
        elif line.startswith("正负主题共用提及次数刻度"):
            story.append(_paragraph(line, chart_caption))
        elif line.startswith("- "):
            story.append(_paragraph("•  " + line[2:], appendix if in_appendix else base))
        else:
            main, inset = (appendix, appendix_detail) if in_appendix else (base, small)
            story.append(_paragraph(line.strip(), inset if line.startswith("  ") else main))
    flush_table()
    flush_quotes()

    def decorate(canvas, document):
        width, height = A4
        canvas.saveState()
        canvas.setFont(font, 9)
        canvas.setFillColor(MUTED)
        canvas.setStrokeColor(LINE)
        canvas.drawString(LEFT, height - 29, "ProductScout  /  评论研究")
        canvas.drawRightString(width - RIGHT, height - 29, asin)
        canvas.line(LEFT, 36, width - RIGHT, 36)
        canvas.drawRightString(width - RIGHT, 23, f"{document.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=decorate, onLaterPages=decorate)
    return buffer.getvalue()
