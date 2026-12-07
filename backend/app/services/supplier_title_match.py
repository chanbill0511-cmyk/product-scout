"""Conservative query matching; never a compatibility or purchasing score."""
import re
import unicodedata

VERSION = "supplier_attributes.v2"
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


# Only classify explicit words. A missing attribute never proves a mismatch.
DIMENSIONS = {
    "用途": ("调料", "刀叉", "工业", "电缆", "收纳", "保鲜", "保温", "防滑", "散热", "降温", "清洁", "防水", "防尘", "沥水", "烘焙", "旅行", "厨房", "运动", "宠物", "车载", "桌面", "理线", "防漏", "洗碗", "隔热", "吸水", "防潮", "速干", "刀具", "餐具", "水槽", "水龙头", "咖啡", "浴室", "防溅"),
    "形态": ("桌下", "线槽", "桥架", "走线管", "台面式", "壁挂", "抽屉", "斜插", "折叠", "伸缩", "刀座", "刀架", "支架", "底座", "挂钩", "挂架", "置物架", "风扇", "杯", "瓶", "盒", "袋", "包", "盘", "垫", "篮", "架", "刷", "桶", "夹", "套筒", "吸管", "托盘", "碗", "罐", "灯"),
    "材质": ("硅藻土", "石材", "竹制", "松木", "实木", "不锈钢", "铝合金", "硅胶", "塑料", "玻璃", "陶瓷", "木质", "棉布", "皮革", "橡胶", "尼龙", "亚克力", "金属", "abs", "pp", "pvc", "pet"),
}
SIZE = re.compile(r"(?<![.\d])(\d+(?:\.\d+)?)\s*(毫米|厘米|毫升|升|英寸|mm|cm|ml|inch|in|oz|l)(?![a-z])")
PACK = re.compile(r"(?<![.\d])(\d+)\s*(?:件套|件装|只装|个装|片装|支装|入装|pcs?\b|pack\b)")
SCALES = {"毫米": (1, "mm"), "厘米": (10, "mm"), "cm": (10, "mm"), "毫升": (1, "ml"),
          "升": (1000, "ml"), "l": (1000, "ml"), "英寸": (1, "in"), "inch": (1, "in")}


ALIASES = {
    "调味料": "调料", "调味": "调料", "桌面式": "台面式", "抽屉内": "抽屉", "抽屉式": "抽屉",
    "理线槽": "理线 线槽", "走线槽": "理线 线槽", "桌底": "桌下", "桌子下": "桌下",
    "硅藻泥": "硅藻土", "硅藻石": "硅藻土", "竹质": "竹制", "竹木": "竹制",
    "台面款": "台面式", "台式": "台面式", "壁挂式": "壁挂",
    "silicone": "硅胶", "stainless steel": "不锈钢", "bamboo": "竹制", "pine wood": "松木",
    "diatomaceous earth": "硅藻土", "diatomite": "硅藻土",
}


def _canonical(value):
    text = normalized(value)
    for original, alias in ALIASES.items():
        text = text.replace(original, alias)
    return re.sub(r"([一二三四五六七八九])层", lambda m: str("一二三四五六七八九".index(m[1])+1)+"层", text)


def _attributes(value):
    text = _canonical(value)
    attrs = {}
    for key, words in DIMENSIONS.items():
        uncovered = text
        found = set()
        for word in sorted(words, key=len, reverse=True):
            pattern = rf"(?<![a-z]){word}(?![a-z])" if word.isascii() else word
            if re.search(pattern, uncovered):
                found.add(word)
                uncovered = re.sub(pattern, " ", uncovered)
        attrs[key] = found
    attrs["尺寸"] = set()
    for number, unit in SIZE.findall(text):
        factor, base = SCALES.get(unit, (1, unit))
        attrs["尺寸"].add(f"{float(number) * factor:g}{base}")
    attrs["尺寸"].update(re.findall(r"\d+层", text))
    attrs["套装"] = {f"{n}件" for n in PACK.findall(text)}
    return attrs


def _attribute_match(query, title, specs, device_match):
    wanted, words = _attributes(query), _attributes(title)
    if isinstance(specs, dict):
        specs = [{"value": value} for value in specs.values()]
    details = _attributes(" ".join(str(s.get("value") or "") for s in specs if isinstance(s, dict)))
    match = device_match.copy()
    if not device_match and not (wanted["形态"] and sum(bool(v) for v in wanted.values()) >= 2):
        return None
    missing, matched, conflicts, checks = [], [], [], []
    for key, expected in wanted.items():
        listed, observed = words[key], details[key]
        conflict = bool(listed and observed and listed.isdisjoint(observed))
        if key == "形态":
            mounting = {"台面式", "壁挂", "抽屉", "斜插"}
            if listed & mounting and observed & mounting and (observed & mounting) - listed:
                conflict = True
        if key == "用途":
            for left, right in [({"调料"}, {"刀叉"}), ({"理线"}, {"工业", "电缆"})]:
                if (listed & left and observed & right) or (listed & right and observed & left):
                    conflict = True
        if conflict:
            conflicts.append(f"{key}：标题 {'/'.join(sorted(listed))}，详情 {'/'.join(sorted(observed))}")
        checks.append(dict(attribute=key, expected=sorted(expected), title=sorted(listed), detail=sorted(observed),
                           conflict=conflict))
        if not expected or (device_match and key in ("形态", "用途")):
            continue
        label = f"{key} {'/'.join(sorted(expected))}"
        (matched if expected <= (listed | observed) else missing).append(label)
        if key == "形态" and expected & mounting and listed & mounting and (expected & mounting).isdisjoint(listed):
            conflicts.append(f"要求 {label}，标题 {'/'.join(sorted(listed))}")
        if observed and expected.isdisjoint(observed) and not conflict:
            conflicts.append(f"{label}，详情 {'/'.join(sorted(observed))}")
    if not device_match:
        # Keep product identifiers and unknown use cases in the query as literal anchors.
        rest = re.sub(r"\d+层", " ", PACK.sub(" ", SIZE.sub(" ", _canonical(query))))
        for word in sorted(set().union(*DIMENSIONS.values()), key=len, reverse=True):
            rest = rest.replace(word, " ")
        for term in re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]+", rest):
            (matched if term in normalized(title) else missing).append(f"关键词 {term}")
    previous = match.get("tier")
    different_use = ("调料" in wanted["用途"] and "刀叉" in words["用途"] and "调料" not in words["用途"])
    if conflicts or different_use or previous == "weak" or (not device_match and wanted["形态"].isdisjoint(words["形态"] | details["形态"])):
        tier = "weak"
    elif previous == "boundary" or missing:
        tier = "boundary"
    else:
        tier = "core"
    return {**match, "tier": tier, "checks": checks, "conflicts": conflicts,
            "matched": match.get("matched", []) + matched, "missing": match.get("missing", []) + missing,
            "basis": "title_and_specs" if specs else "title_only",
            "reason_codes": (["TITLE_DETAIL_CONFLICT"] if conflicts else []) +
                            (["ATTRIBUTE_NOT_EXPLICIT"] if missing else []) +
                            (match.get("reason_codes") or (["CORE_WORDS_PRESENT"] if tier == "core" else []))}


def title_match(query, title, specs=None):
    rule = query_rule(query)
    result = {"rule_version": VERSION, "source_type": "DERIVED", "basis": "title_only"}
    if rule is None:
        generic = _attribute_match(query, title, specs or [], {}) if not DEVICE.search(normalized(query)) else None
        if generic:
            return {**result, **generic}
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
    device_result = {**result, "tier": tier,
            "reason_codes": [key + "_NOT_EXPLICIT" for key, _ in missing] or ["CORE_WORDS_PRESENT"],
            "matched": [label for _, label, found in required if found],
            "missing": [label for _, label in missing]}
    return _attribute_match(query, title, specs or [], device_result)


def annotate_title_matches(payload):
    query = payload.get("keyword") or ""
    cards = payload.get("results") or []
    counts = {"core": 0, "boundary": 0, "weak": 0, "neutral": 0}
    for card in cards:
        match = title_match(query, card.get("description") or card.get("title") or "", card.get("specs"))
        card["title_match"] = match
        counts[match["tier"]] += 1
    payload["title_match_summary"] = {
        "supported": bool(len(cards) - counts["neutral"]) or query_rule(query) is not None,
        "rule_version": VERSION, "basis": "title_and_specs" if any(c.get("specs") for c in cards) else "title_only",
        "conflicts": sum(bool(c["title_match"].get("conflicts")) for c in cards),
        "source_type": "DERIVED", "total": len(cards), **counts,
        "note": "按标题和已取得的详情核对用途、形态、材质、尺寸和套装。缺项需核对，文字匹配不能证明同款或确认采购价。",
    }
    return payload
