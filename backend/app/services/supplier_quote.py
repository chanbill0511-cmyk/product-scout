"""Admission for manually evidenced supplier prices, including historical records."""
from datetime import datetime, timezone
from math import isfinite
import re
import unicodedata


def _positive(value, *, integer=False):
    return (type(value) in (int, float) and 0 < value <= 1e9 and isfinite(value)
            and (not integer or int(value) == value))


def _text(value):
    return unicodedata.normalize("NFKC", value).strip() if isinstance(value, str) else ""


def listing_currency(offer):
    """Older scrapers hard-coded unit=元, so it cannot prove the currency."""
    prices = offer.get("price_range") or {}
    explicit = [_text(value).upper() for value in (
        prices.get("currency"), offer.get("currency"), offer.get("price_currency"),
    ) if _text(value)]
    markers = " ".join(_text(x) for x in (
        prices.get("unit"), prices.get("raw"), offer.get("price_text"), offer.get("raw_price"),
        offer.get("title"), offer.get("description"), *explicit))
    if re.search(r"R\s*\$|BRL", markers, re.I):
        return "BRL"
    if re.search(r"\$|USD|JPY|EUR|HKD|GBP|€|£", markers, re.I):
        return None
    return "CNY" if explicit and all(code in ("CNY", "RMB") for code in explicit) else None


def quote_admission_issues(quote: dict) -> list[str]:
    issues = []
    if not _text(quote.get("supplier_name")):
        issues.append("SUPPLIER_REQUIRED")
    if _text(quote.get("sku_id")).lower() in {"", "-", "unknown", "n/a", "未知", "待定", "待核对"}:
        issues.append("SKU_REQUIRED")
    if quote.get("freight_terms") not in ("included", "excluded"):
        issues.append("FREIGHT_TERMS_REQUIRED")
    if quote.get("quote_source") not in ("supplier_written", "supplier_contract"):
        issues.append("SUPPLIER_EVIDENCE_REQUIRED")
    ref = re.sub(r"\s+", "", _text(quote.get("quote_reference")))
    if len(ref) < 4 or re.search(r"1688商品详情|展示价|列表价|标价|起批价|网页价|参考价|采集价|list(?:ing)?price|displayprice|detail\.1688\.com|^https?://", ref, re.I):
        issues.append("SUPPLIER_REFERENCE_REQUIRED")
    if re.search(r"R\$|BRL|币种不明|币种未知|币种待核", ref, re.I):
        issues.append("QUOTE_CURRENCY_CONFLICT")
    if quote.get("quote_currency") not in ("CNY", "USD") or not _positive(quote.get("quoted_price")):
        issues.append("PRICE_CURRENCY_REQUIRED")
    unit = quote.get("quote_sales_unit")
    if not isinstance(unit, dict) or not _text(unit.get("label")) or not _positive(unit.get("units_per_sale"), integer=True):
        issues.append("SALES_UNIT_REQUIRED")
    moq, low, high = (quote.get(key) for key in ("moq", "quantity_min", "quantity_max"))
    if (not _positive(moq, integer=True) or not _positive(low, integer=True) or low < moq
            or (high is not None and (not _positive(high, integer=True) or high < low))):
        issues.append("INVALID_MOQ_OR_TIER")
    try:
        date = datetime.fromisoformat(str(quote.get("quoted_at")).replace("Z", "+00:00"))
        if date.tzinfo is None or date > datetime.now(timezone.utc):
            issues.append("INVALID_QUOTE_DATE")
    except (TypeError, ValueError, OverflowError):
        issues.append("INVALID_QUOTE_DATE")
    return issues
