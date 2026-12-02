"""Render the same local report used by Markdown export as a downloadable PDF."""

from functools import lru_cache
from html import unescape
from io import BytesIO
from pathlib import Path
import re
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont, TTFError
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, TableStyle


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


def render_pdf(markdown: str, asin: str) -> bytes:
    font = _font()
    base = ParagraphStyle("body", fontName=font, fontSize=10.5, leading=16, wordWrap="CJK",
                          alignment=TA_LEFT, textColor=INK, spaceAfter=5, splitLongWords=True)
    table_cell = ParagraphStyle("cell", parent=base, fontSize=9.5, leading=14, spaceAfter=0)
    small = ParagraphStyle("detail", parent=base, fontSize=9, leading=14, textColor=MUTED, leftIndent=12)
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
    story, rows = [], []

    def flush_table():
        if not rows:
            return
        table = LongTable(rows[:], colWidths=[doc.width * share for share in (.14, .27, .59)],
                          repeatRows=1, hAlign="LEFT", spaceAfter=8)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8f5f3")),
            ("LINEBELOW", (0, 0), (-1, -1), .5, LINE),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(table)
        rows.clear()

    for line in markdown.splitlines():
        if line.startswith("|") and line.endswith("|"):
            cells = re.split(r"(?<!\\)\|", line[1:-1])
            if len(cells) == 3:
                if not all(re.fullmatch(r"\s*:?-+:?\s*", cell) for cell in cells):
                    rows.append([_paragraph(cell.strip(), table_cell) for cell in cells])
                continue
        flush_table()
        if not line.strip():
            continue
        prefix, _, rest = line.partition(" ")
        if prefix in styles and rest:
            story.append(_paragraph(rest, styles[prefix]))
        elif line.startswith("- "):
            story.append(_paragraph("•  " + line[2:], base))
        else:
            story.append(_paragraph(line.strip(), small if line.startswith("  ") else base))
    flush_table()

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
