"""Display-only product imagery from first-party observations."""
import re
from urllib.parse import urlsplit

AMAZON_US = "ATVPDKIKX0DER"
IMAGE_HOSTS = {
    "amazon": {"m.media-amazon.com", "images-na.ssl-images-amazon.com", "images.amazon.com"},
    "1688": {"cbu01.alicdn.com", "img.1688.com", "img.alicdn.com"},
}


def image_url(value, source):
    if not isinstance(value, str):
        return None
    value = value.strip()
    if value.startswith("//"):
        value = "https:" + value
    elif value.startswith("http://"):
        value = "https://" + value[7:]
    try:
        parts = urlsplit(value)
        if (parts.scheme == "https" and parts.hostname in IMAGE_HOSTS[source]
                and not parts.username and not parts.password and parts.port in (None, 443)
                and parts.path not in ("", "/")):
            return value
    except ValueError:
        pass
    return None


def catalog_product_image(item, marketplace_id=AMAZON_US):
    """Prefer a valid MAIN URL, then another real image of the same US ASIN."""
    groups = item.get("images") or []
    if isinstance(groups, dict):
        return image_url((groups.get("primary") or {}).get("link"), "amazon")
    options = []
    for group in groups:
        if not isinstance(group, dict) or group.get("marketplaceId") not in (None, marketplace_id):
            continue
        for image in group.get("images") or []:
            if not isinstance(image, dict):
                continue
            url = image_url(image.get("link"), "amazon")
            if url:
                width = image.get("width")
                size = width if type(width) is int else 0
                options.append((image.get("variant") == "MAIN", size, url))
    return max(options)[2] if options else None


def _archived_images(records):
    """Read persisted catalog responses when older normalized records dropped a URL."""
    for record in reversed(records):
        if record.get("operation") not in {"catalog_search", "reference_enrichment"}:
            continue
        limited = record.get("reference_asins")
        for reference in record.get("references") or []:
            if reference.get("source_type") == "OBSERVED" and (limited is None or reference.get("asin") in limited):
                url = image_url(reference.get("main_image_url"), "amazon")
                if url:
                    yield reference.get("asin"), url, record["snapshot_id"]
        for key, component in (record.get("components") or {}).items():
            success = component.get("last_success") or {}
            payload = success.get("payload") or {}
            if key == "catalog_search":
                items = payload.get("items") or []
            elif key.startswith("reference_"):
                bundle = payload or component.get("checkpoint") or {}
                evidence = ((bundle.get("components") or {}).get("catalog") or {}).get("last_success") or {}
                nested = evidence.get("payload") or bundle.get("catalog") or {}
                items = [nested.get("payload") or {}]
            else:
                continue
            for item in items:
                if isinstance(item, dict) and (limited is None or item.get("asin") in limited) and (url := catalog_product_image(item)):
                    yield item.get("asin"), url, record["snapshot_id"]


def reference_images(records, scope, references=()):
    result = {}
    if not scope:
        return result
    for asin, url, snapshot_id in _archived_images([row for row in records if row.get("scope") == scope]):
        if asin and asin not in result:
            result[asin] = {"url": url, "source": "amazon", "snapshot_id": snapshot_id}
    for ref in references:
        asin = ref.get("asin")
        if ref.get("scope") != scope or not asin or asin in result or ref.get("role") == "excluded":
            continue
        for card in reversed(ref.get("search_observations") or []):
            url = image_url(card.get("main_image_url"), "amazon")
            if card.get("asin") == asin and card.get("marketplace") == "US" and card.get("snapshot_id") and url:
                result[asin] = {"url": url, "source": "amazon", "search_snapshot_id": card["snapshot_id"]}
                break
    return result


def opportunity_presentation(value, selected, versions, matches, images):
    supply = [m.get("source_evidence") or {} for m in reversed(matches)
              if m.get("capture_validated") and m.get("match_status") != "rejected"]
    name = next((name.strip() for name in (
        value.get("name_zh"), *(v.get("name") for v in reversed(versions)),
        *(offer.get("title") for offer in supply), value.get("keyword"),
    ) if isinstance(name, str) and re.search(r"[\u3400-\u9fff]", name)), None)
    for reference in sorted(selected, key=lambda row: row.get("role") != "direct"):
        if reference.get("source_type") == "OBSERVED" and (url := image_url(reference.get("main_image_url"), "amazon")):
            return name, {"source": "amazon", "url": url}
        if cover := images.get(reference.get("asin")):
            return name, cover
    for offer in supply:
        if url := image_url(offer.get("image_url"), "1688"):
            return name, {"source": "1688", "url": url}
    if not selected:
        excluded = {row["asin"] for row in value["references"] if row.get("scope") == value["research_scope"] and row.get("role") == "excluded"}
        return name, next((cover for asin, cover in images.items() if asin not in excluded), None)
    return name, None
