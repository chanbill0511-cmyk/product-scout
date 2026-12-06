"""Bilingual research scopes and calendar-week search rank comparisons."""
from datetime import date, timedelta
import re
from statistics import median

from app.services.amazon_category_taxonomy import flatten_category_options
from app.services.amazon_report_parser import normalized
from app.services.amazon_report_taxonomy import categorize_phone, official_nodes, trail

WEEKLY_BYTES = 10 * 1024**2
ARCHIVE_BYTES = 100 * 1024**2
ORIGINAL_DAYS = 90
STRUCTURED_WEEKS = 52
NARROW = "under_desk_cable_management"
DESK = "desk_cable_management"
CABLE = "cable_management"
POE_CABLE_URL = "https://sellercentral.amazon.com/opportunity-explorer/explore/niche/932e6b85d8d6fd8bfc38650808974393/search-queries"

_STORAGE = next(item for item in flatten_category_options() if item["id"] == "storage_organization")
PARENT = {"id": _STORAGE["id"], "zh": _STORAGE["label_zh"], "en": _STORAGE["label"]}
_OPTIONS = {
    NARROW: ("桌下理线", "Under-Desk Cable Management"),
    DESK: ("办公桌理线", "Desk Cable Management"),
    CABLE: ("线缆整理", "Cable Management"),
    "under_sink_organization": ("水槽下收纳", "Under-Sink Organization"),
    "drawer_dividers": ("抽屉分隔", "Drawer Dividers"),
    "shelf_dividers": ("层板分隔", "Shelf Dividers"),
    "under_desk_drawers": ("桌下抽屉", "Under-Desk Drawers"),
    "spice_organization": ("调料收纳", "Spice Organization"),
    "water_bottle_organization": ("水杯收纳", "Water Bottle Organization"),
    "travel_tech_organization": ("旅行数码收纳", "Travel Tech Organization"),
    "coffee_pod_organization": ("咖啡胶囊收纳", "Coffee Pod Organization"),
    "hair_tool_organization": ("美发工具收纳", "Hair Tool Organization"),
}
MONITOR_SCOPES = {
    NARROW: ("cable management", "under desk cable management tray", "under desk cable management"),
    DESK: ("cable management", "desk cable management", "desk cord organizer"),
    CABLE: ("cable management", "cord organizer", "wire organizer"),
}
for key, seed in (
    ("under_sink_organization", "under sink organizer"), ("drawer_dividers", "drawer dividers"),
    ("shelf_dividers", "shelf dividers"), ("under_desk_drawers", "under desk drawer"),
    ("spice_organization", "spice rack"), ("water_bottle_organization", "water bottle organizer"),
    ("travel_tech_organization", "travel cable organizer"), ("coffee_pod_organization", "coffee pod holder"),
    ("hair_tool_organization", "hair tool organizer"),
):
    MONITOR_SCOPES[key] = (seed,)

UNDER_DESK = re.compile(r"\bunder[- ](?:the |an? |my )?(?:desk|table)\b")
CABLE_TERMS = re.compile(r"\b(?:cables?|cords?|wires?)\b")
DESK_TERMS = re.compile(r"\bdesk(?:top)?\b")
AMBIGUOUS = re.compile(r"\b(?:wall|tv|network|rackmount|vehicle|automotive|car|gaming|server|pc)\b")
ADJACENT = tuple((key, re.compile(r"\b" + re.escape(words[0]).replace(r"\ ", "[- ]") + r"s?\b"))
                 for key, words in MONITOR_SCOPES.items() if key not in {NARROW, DESK, CABLE})
TRANSLATIONS = {
    "under desk cable management tray": "桌下理线托盘",
    "under desk cable management": "桌下理线",
    "cable management under desk": "桌下理线",
    "desk cable management": "办公桌理线",
    "cable organizer for desk": "办公桌理线器",
    "desk cable organizer": "办公桌理线器",
    "desk cord organizer": "办公桌线缆收纳器",
    "cable management box": "理线盒",
}


def scope_labels(scope, nodes=None):
    nodes = nodes if nodes is not None else official_nodes()
    if scope in nodes:
        path = trail(nodes, scope)
        other = [trail(nodes, parent) for parent in nodes[scope].get("also_in", []) if parent != nodes[scope].get("parent_id")]
        return {"parent": path[-2] if len(path) > 1 else None, "niche": path[-1], "path": path, "other_paths": other}
    if scope not in _OPTIONS:
        return {"parent": None, "niche": {"id": "unclassified", "zh": "待归类", "en": "Unclassified"}}
    zh, en = _OPTIONS[scope]
    leaf = {"id": scope, "zh": zh, "en": en, "kind": "research", "parent_id": PARENT["id"]}
    return {"parent": PARENT, "niche": leaf, "path": [nodes["amazon:home"], PARENT, leaf]}


def weekly_seed(scope):
    """One narrow query for a research leaf, independent of broader import aliases."""
    if scope == NARROW:
        return "under desk cable management"
    if scope == DESK:
        return "desk cable management"
    return MONITOR_SCOPES.get(scope, ("",))[0]


def scope_options(nodes=None):
    nodes = nodes if nodes is not None else official_nodes()
    research = {**PARENT, "kind": "research", "parent_id": "amazon:home"}
    options = [{**node, "search_term": normalized(node["en"])} if node["kind"] == "niche" else node
               for node in nodes.values()]
    return [*options, research, *({**scope_labels(key, nodes)["niche"], "search_term": weekly_seed(key)}
                                 for key in MONITOR_SCOPES)]


def is_cable_niche(niche):
    return normalized(niche) == "cable management"


def fact_asins(fact):
    return {item["asin"] for item in fact.get("products", []) if item.get("asin")}


def cable_anchors(facts):
    return {asin for fact in facts if UNDER_DESK.search(normalized(fact["keyword"]))
            and CABLE_TERMS.search(normalized(fact["keyword"])) for asin in fact_asins(fact)}


def categorize(keyword, *, niche="", products=(), anchors=frozenset()):
    term = normalized(keyword)
    if UNDER_DESK.search(term) and CABLE_TERMS.search(term):
        return NARROW, "买家原词包含桌下使用场景"
    related = is_cable_niche(niche) or bool(CABLE_TERMS.search(term) and re.search(r"\b(?:management|organi[sz]\w*|keeper|tray)\b", term))
    for scope, pattern in ADJACENT:
        if pattern.search(term):
            return scope, "买家原词与研究范围匹配"
    if related and not AMBIGUOUS.search(term) and len({row.get("asin") for row in products} & anchors) >= 2:
        return NARROW, "共享至少两个已观察的桌下理线高点击商品"
    if related and DESK_TERMS.search(term):
        return DESK, "买家原词包含办公桌使用场景"
    if related:
        return CABLE, "命中线缆整理原词或 POE 细分市场"
    return "unclassified", None


def tag_report(value, anchors, nodes=None, niche_membership=None):
    nodes = nodes if nodes is not None else official_nodes()
    niche = value.get("niche")
    known_niche = f"poe:{value.get('niche_id')}"
    matching = [node["id"] for node in nodes.values() if node["kind"] == "niche" and normalized(node["en"]) == normalized(niche)]
    if known_niche not in nodes and value.get("kind") == "poe" and len(matching) == 1:
        known_niche = matching[0]
    facts = []
    ids = set()
    for fact in value["facts"]:
        scope, basis = categorize(fact["keyword"], niche=niche, products=fact.get("products", []), anchors=anchors)
        if known_niche in nodes:
            scope, basis = known_niche, "来自所选 Amazon POE 细分市场"
        elif value.get("kind") == "search_terms" and (linked := (niche_membership or {}).get(normalized(fact["keyword"]))):
            scope, basis = linked, "同一买家原词出现在已归档的 POE 细分市场"
        elif scope == "unclassified" and (phone := categorize_phone(fact["keyword"], nodes)):
            scope, basis = phone, "买家原词与商品类目匹配"
        facts.append({**fact, "category_id": scope, "category_basis": basis})
        ids.add(scope)
    return {**value, "facts": facts, "categories": [scope_labels(scope, nodes) for scope in sorted(ids)]}


def term_category(item, *, niche="", anchors=frozenset(), nodes=None):
    nodes = nodes if nodes is not None else official_nodes()
    key, basis = item.get("category_id"), item.get("category_basis")
    if not key or key == "unclassified":
        key, basis = categorize(item["keyword"], niche=niche, products=item.get("products", []), anchors=anchors)
        if key == "unclassified" and (phone := categorize_phone(item["keyword"], nodes)):
            key, basis = phone, "买家原词与商品类目匹配"
    return {**scope_labels(key, nodes),
            "basis": item.get("category_basis") or basis,
            "keyword_zh": TRANSLATIONS.get(normalized(item["keyword"]))}


def matches_scope(category, scope):
    return not scope or category["niche"]["id"] == scope or (
        category["parent"] and category["parent"]["id"] == scope) or any(
        node["id"] == scope for path in [category.get("path", []), *category.get("other_paths", [])] for node in path)


def trend_summary(rank_by_week, latest):
    end = date.fromisoformat(latest)
    weeks = [(end - timedelta(weeks=offset)).isoformat() for offset in range(8)]
    recent = [rank_by_week[w] for w in weeks[:4] if w in rank_by_week]
    prior = [rank_by_week[w] for w in weeks[4:] if w in rank_by_week]
    result = {"status": "insufficient", "recent_weeks": len(recent), "prior_weeks": len(prior),
              "weeks": [{"end": w, "rank": rank_by_week.get(w)} for w in reversed(weeks)]}
    if len(recent) >= 3 and len(prior) >= 3:
        current, previous = median(recent), median(prior)
        status = "rising" if current <= .9 * previous else "falling" if current >= 1.1 * previous else "stable"
        result.update(status=status, recent_rank=current, prior_rank=previous)
    return result
