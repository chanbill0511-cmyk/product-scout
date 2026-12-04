"""Conservative title-only query matching; never a compatibility or purchasing score."""
import re
import unicodedata

VERSION = "macmini_title.v1"
DEVICE = re.compile(r"mac[\s_-]*mini(?=$|[^a-z]|m\d)", re.I)
PURPOSE = ("散热", "冷却", "降温", "风扇", "通风", "风冷")
FORM = ("底座", "底托", "支架", "托架")


def normalized(value):
    return unicodedata.normalize("NFKC", str(value or "")).casefold()


def model_mentions(text):
    # Replacing the device anchor creates the boundary in Applemacminim4,
    # without guessing that Macmini4M5 or Pro4Macmini means M4.
    without_device = DEVICE.sub(" ", normalized(text))
    base = pro = False
    for match in re.finditer(r"(?<![a-z0-9])m4(?!\d)", without_device):
        suffix = without_device[match.end():]
        pro_suffix = re.match(r"\s*pro", suffix)
        if pro_suffix:
            following = suffix[pro_suffix.end():]
            if not following or not re.match(r"[a-z0-9]", following):
                pro = True
        elif not suffix or not re.match(r"[a-z0-9]", suffix):
            base = True
    return base, pro


def query_rule(query):
    text = normalized(query)
    if not DEVICE.search(text) or not any(term in text for term in PURPOSE):
        return None
    without_device = DEVICE.sub(" ", text)
    models = re.findall(r"m(\d+)", without_device)
    if any(model != "4" for model in models):
        return None
    base, pro = model_mentions(text)
    if models and not (base or pro):
        return None
    return {"model": "m4pro" if pro and not base else "m4" if base else None,
            "form_required": any(term in text for term in FORM)}


def title_match(query, title):
    rule = query_rule(query)
    result = {"rule_version": VERSION, "source_type": "DERIVED", "basis": "title_only"}
    if rule is None:
        return {**result, "tier": "neutral", "reason_codes": ["QUERY_RULE_UNAVAILABLE"], "matched": [], "missing": []}
    text = normalized(title)
    device = bool(DEVICE.search(text))
    base, pro = model_mentions(text)
    model = rule["model"] is None or (pro if rule["model"] == "m4pro" else base)
    purpose = any(term in text for term in PURPOSE)
    form = not rule["form_required"] or any(term in text for term in FORM)
    required = [("MAC_MINI", "Mac mini 字样", device),
                ("PURPOSE", "散热用途字样", purpose)]
    if rule["model"]:
        required.append(("MODEL", "M4 Pro 字样" if rule["model"] == "m4pro" else "基础 M4 字样", model))
    if rule["form_required"]:
        required.append(("FORM", "底座／支架字样", form))
    missing = [(key, label) for key, label, found in required if not found]
    tier = "core" if not missing else "boundary" if device else "weak"
    return {**result, "tier": tier,
            "reason_codes": [key + "_NOT_EXPLICIT" for key, _ in missing] or ["CORE_WORDS_PRESENT"],
            "matched": [label for _, label, found in required if found],
            "missing": [label for _, label in missing]}


def annotate_title_matches(payload):
    query = payload.get("keyword") or ""
    cards = payload.get("results") or []
    counts = {"core": 0, "boundary": 0, "weak": 0, "neutral": 0}
    for card in cards:
        match = title_match(query, card.get("description") or "")
        card["title_match"] = match
        counts[match["tier"]] += 1
    payload["title_match_summary"] = {
        "supported": query_rule(query) is not None, "rule_version": VERSION, "basis": "title_only",
        "source_type": "DERIVED", "total": len(cards), **counts,
        "note": "只按标题字面核对设备、型号和用途；待核对不等于不兼容，核心词齐全也不认证实际兼容或采购条件。",
    }
    return payload
