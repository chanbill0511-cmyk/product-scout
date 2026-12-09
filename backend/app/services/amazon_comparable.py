"""Explicit attributes only. A group is a comparison aid, never a demand metric."""
import re
import unicodedata
from decimal import Decimal

RULES = {
    "material": {"硅胶": r"silicone|硅胶", "硅藻土/石材": r"diatom(?:ite|aceous)?|\bstone\b|硅藻|石材",
                 "竹制": r"bamboo|竹制|竹质|竹木", "松木": r"\bpine(?: wood)?\b|松木", "玻璃": r"glass|玻璃",
                 "不锈钢": r"stainless steel|不锈钢", "塑料": r"plastic|塑料", "亚克力": r"acrylic|亚克力",
                 "铝": r"alumin[i]?um|铝合金", "陶瓷": r"ceramic|陶瓷", "金属":r"\bmetal\b|金属", "碳钢":r"carbon steel|碳钢"},
    "form": {"抽屉内": r"\bdrawer\b|抽屉", "壁挂": r"wall[- ]mount|wall[- ]hang|壁挂|挂墙",
             "台面": r"counter ?top|table ?top|free[- ]?standing|台面|桌面式", "桌下": r"under[- ]desk|桌下|桌底",
             "斜插": r"slanted|inclined|斜插", "走线管": r"cable sleeve|走线管", "桥架": r"industrial cable tray|工业桥架|电缆桥架"},
    "use": {"调料": r"spice|seasoning|调料|调味", "刀叉": r"flatware|cutlery|silverware|刀叉",
            "理线": r"cable management|cord organizer|理线|走线"},
}
LABEL = {"material":"材质", "form":"形态", "size":"尺寸", "bundle":"套装件数", "pegs":"定型针数量", "use":"用途"}
SIZE = re.compile(r'(?<![.\d])(\d{1,4}(?:\.\d{1,3})?)\s*(mm|cm|inches|inch|in\b|"|毫米|厘米|英寸|ml|毫升|升|l\b|oz\b|层|[- ]?tier\b)', re.I)
PACK = re.compile(r'\b(?:set|pack) of (\d{1,4})\b|(?<![.\d])(\d{1,4})\s*[- ]?\s*(?:pack\b|count\b|pieces?\b|pcs?\b|件套|件装|只装|个装|片装)')

# Board accessories and sale units have different price bases.
BOARD = re.compile(r"blocking boards?|定型板|定型盘", re.I)
PEG_COUNT = re.compile(r"(?<![.\d])(\d{1,3})\s*(?:(?:metal|steel|stainless steel|wooden)\s+)?(?:pins?\b|pegs?\b|根(?:钢针|定位针|定型针))", re.I)
WOOD = re.compile(r"\bwood(?:en)?\b(?![- ](?:look|effect|grain))|木质|木制|实木", re.I)


def attributes(text, units=None):
    text = unicodedata.normalize("NFKC", str(text or "")).casefold().replace("”", '"')
    text = re.sub(r"([一二三四五六七八九])层", lambda m: str("一二三四五六七八九".index(m[1])+1)+"层", text)
    attrs = {key: sorted(k for k, pattern in rules.items() if re.search(pattern, text)) for key, rules in RULES.items()}
    if WOOD.search(text) and not {"松木", "竹制"}.intersection(attrs["material"]):
        attrs["material"].append("木质")
    attrs["pegs"] = sorted({n + "根定型针" for n in PEG_COUNT.findall(text)}) if BOARD.search(text) else []
    sizes = set()
    for number, unit in SIZE.findall(text):
        unit = unit.strip(" -")
        scale, base = ({"cm":(10,"mm"), "厘米":(10,"mm"), "毫米":(1,"mm"),
                        "l":(1000,"ml"), "升":(1000,"ml"), "毫升":(1,"ml"), "tier":(1,"层")}.get(unit)
                       or (("25.4", "mm") if unit in {'"', "inch","inches","in","英寸"} else (1,unit)))
        sizes.add(format((Decimal(number)*Decimal(scale)).normalize(), "f")+base)
    attrs["size"] = sorted(sizes)
    attrs["bundle"] = [str(units)] if units else sorted({a or b for a,b in PACK.findall(text)})
    return attrs


def grouping(attrs):
    return " · ".join("/".join(attrs[key]) + ("件" if key == "bundle" else "") for key in LABEL if attrs.get(key)) or "规格待核对"


def concept_attributes(version):
    variant = version.get("variant") or {}
    text = " ".join(str(x or "") for x in (version.get("name"), variant.get("name"), *(variant.get("attributes") or {}).values()))
    return attributes(text, (version.get("sales_unit") or {}).get("units_per_sale"))


def comparison_issues(version, references):
    groups = [("方案", concept_attributes(version))]
    issues = []
    for ref in references:
        current = attributes(" ".join(str(v or "") for v in (ref.get("title"), ref.get("note"), (ref.get("search_observations") or [{}])[-1].get("title"))))
        for label, other in groups:
            for key, name in LABEL.items():
                a, b = set(current[key]), set(other[key])
                if key == "material" and ("木质" in a or "木质" in b):
                    # A species-specific wood is compatible with a generic wood declaration.
                    if "木质" in a and "松木" in b:
                        b = (b - {"松木"}) | {"木质"}
                    if "木质" in b and "松木" in a:
                        a = (a - {"松木"}) | {"木质"}
                if key == "size":
                    # Capacity and physical length may be present independently.
                    common = {re.sub(r"[\d.]", "", x) for x in a} & {re.sub(r"[\d.]", "", x) for x in b}
                    a,b = ({x for x in group if re.sub(r"[\d.]", "", x) in common} for group in (a,b))
                if a and b and a != b:
                    issues.append(f"{ref['asin']} 与{label}的{name}不同（{'/'.join(sorted(a))} / {'/'.join(sorted(b))}）")
        groups.append((ref["asin"], current))
    return issues


def require_comparable(version, references):
    from app.services.market_opportunity_service import OpportunityError
    issues = comparison_issues(version, references)
    if issues:
        raise OpportunityError("COMPARISON_GROUP_CONFLICT", "请按组核价或移除可比勾选。" + "；".join(issues[:4]), conflicts=issues[:20])


def frozen_conflicts(version, opportunity, primary=None):
    ids = set(version.get("comparable_reference_ids") or [])
    if primary:
        ids.add(primary["reference_id"])
    frozen = [r for r in version.get("reference_snapshots") or [] if r.get("reference_id") in ids]
    live = [r for r in opportunity.get("references") or [] if r.get("reference_id") in ids]
    return comparison_issues(version, frozen + live)


def guard_benchmark(version, opportunity, primary=None):
    from app.services.market_opportunity_service import OpportunityError
    issues = frozen_conflicts(version, opportunity, primary)
    if issues:
        raise OpportunityError("COMPARISON_GROUP_CONFLICT", "对标商品存在跨组冲突，请重新选取可比商品。" + "；".join(issues[:4]))
