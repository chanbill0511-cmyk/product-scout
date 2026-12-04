"""Search suggestions from the owner's observed US catalog history."""
from __future__ import annotations

from dataclasses import dataclass
import json
import re

from app.services.market_opportunity_service import _key

MAX_GROUPS = 10

# The first release uses product phrases and feature vocabulary evaluated in the
# storage pilot. Only a feature observed across brands and variants becomes a suggestion.
@dataclass(frozen=True)
class Direction:
    label: str
    base: str
    context: str
    title: str
    features: tuple[str, ...]


DIRECTIONS = (
    Direction("桌下理线", "under desk cable management tray", r"cable.*(?:tray|management)|under desk.*(?:cable|cord)",
              r"(?=.*(?:cable|cord|wire))(?=.*(?:tray|rack|basket))", ("no-drill", "clamp-on", "metal", "mesh", "with cable ties")),
    Direction("水槽下收纳", "under sink organizer", r"under[- ]sink.*(?:organizer|storage)",
              r"(?=.*under[- ]sink)(?=.*(?:organi[sz]|storage))", ("l-shaped", "pull-out", "metal", "adjustable", "with dividers", "with hooks")),
    Direction("竹制抽屉分隔", "bamboo drawer dividers", r"bamboo.*drawer.*(?:dividers?|separator)",
              r"(?=.*bamboo)(?=.*drawer.*(?:divid|separator))", ("12-17 inch", "spring-loaded", "deep", "non-slip")),
    Direction("衣橱层板分隔", "acrylic shelf dividers", r"acrylic.*(?:purse.*dividers?|shelf.*dividers?)",
              r"(?=.*acrylic)(?=.*shelf.*(?:divid|separator))", ("clear", "removable", "adjustable", "tall", "clip-on")),
    Direction("桌下抽屉", "under desk drawer", r"under[- ]desk.*drawer",
              r"(?=.*under[- ](?:desk|table))(?=.*drawer)", ("slide-out", "hidden", "with dividers", "drill-on", "steel")),
    Direction("冰箱磁吸调料架", "magnetic spice rack for refrigerator", r"magnetic.*spice",
              r"(?=.*magnet)(?=.*spice.*(?:rack|shelf|organi[sz]))", ("with hooks", "metal", "4 pack", "heavy-duty", "adjustable")),
    Direction("水杯收纳", "stackable water bottle organizer", r"water bottle.*(?:organi[sz]|holder|rack)",
              r"(?=.*(?:bottle|tumbler))(?=.*(?:organi[sz]|rack|holder|storage))", ("clear", "for cabinet", "for fridge", "3 tier", "wide")),
    Direction("旅行数码收纳", "travel cable organizer bag", r"tech.*organi[sz].*(?:bag|pouch)|electronics.*organi[sz].*(?:bag|pouch)|travel.*cable.*organi[sz]",
              r"(?=.*(?:tech|electronic|cable|cord|charger))(?=.*(?:bag|case|pouch))", ("waterproof", "water-resistant", "double-layer", "compact", "expandable")),
    Direction("咖啡胶囊收纳", "rotating coffee pod holder", r"coffee pod.*(?:holder|rack|stand|organi[sz])",
              r"(?=.*(?:coffee pod|k[- ]?cup|nespresso|capsule))(?=.*(?:holder|organi[sz]|carousel|rack))", ("metal", "36 count", "40 count", "countertop")),
    Direction("美发工具收纳", "hair tool organizer", r"hair.*(?:tool|dryer).*organi[sz]",
              r"(?=.*(?:hair (?:tool|dryer|styling)|blow dryer|flat iron))(?=.*(?:organi[sz]|holder|stand|storage))", ("countertop", "wall-mounted", "stainless steel", "heat-resistant", "with cups")),
)
ALIASES = {
    "slide-out": r"slide[- ]?out|pull[- ]?out|sliding",
    "pull-out": r"pull[- ]?out|slide[- ]?out|sliding",
    "drill-on": r"drill[- ]?on|screw[- ]?mount",
    "12-17 inch": r"12\s*(?:[-–]|to)\s*17",
    "no-drill": r"no[- ]drill(?:ing)?",
    "with hooks": r"hooks?",
    "with dividers": r"with (?:\d+ )?(?:\w+ ){0,2}dividers?",
    "with cups": r"\d\s+cups?",
    "for cabinet": r"cabinet",
    "for fridge": r"fridge|refrigerator",
    "3 tier": r"3[- ]tier|three[- ]tier",
    "4 pack": r"4[- ]pack",
    "36 count": r"36\s*(?:count|pods?|k[- ]?cups?)",
    "40 count": r"40\s*(?:count|pods?|k[- ]?cups?)",
    "water-resistant": r"water[- ]resistant|water[- ]repellent",
    "double-layer": r"double[- ]layer|2[- ]layer",
    "metal": r"metal|steel|iron",
    "wall-mounted": r"wall[- ]mount(?:ed)?|wall[- ]hung",
}
FEATURE_TOPICS = {
    "drill-on": {"Adhesion/Stickiness", "Assembly/Installation"},
    "clamp-on": {"Adhesion/Stickiness", "Assembly/Installation"},
    "no-drill": {"Assembly/Installation"},
    "deep": {"Size-Overall"},
    "tall": {"Size-Overall"},
    "wide": {"Size-Overall"},
    "l-shaped": {"Compatibility-Overall"},
    "12-17 inch": {"Size-Overall"},
    "expandable": {"Size-Overall"},
}


def _feature_match(feature, text):
    literal = re.escape(feature).replace(r"\-", "[- ]")
    return re.search(rf"\b(?:{ALIASES.get(feature, literal)})\b", text, re.I) is not None


def _nodes(row):
    return sorted({node["classificationId"] for group in row.get("browse_nodes") or []
                   for node in group.get("classifications") or [] if node.get("classificationId")})


def _family(row):
    parents = row.get("parent_asins") or []
    return parents[0] if len(parents) == 1 else row["asin"]


def _storage_category(row):
    for group in row.get("browse_nodes") or []:
        for node in group.get("classifications") or []:
            while node:
                if _key(node.get("displayName")) == "storage & organization":
                    return True
                node = node.get("parent")
    return False


def _observations(snapshots, accepts):
    products = {}
    for _, _, observed_at, refs in snapshots:
        for row in refs:
            if row.get("source_type") != "OBSERVED" or row.get("marketplace") != "US" or not accepts(row):
                continue
            when = row.get("observed_at") or observed_at
            if not when or not re.fullmatch(r"[A-Z0-9]{10}", row.get("asin") or ""):
                continue
            previous = products.get(row["asin"])
            if previous is None or when > previous["observed_at"]:
                products[row["asin"]] = {**row, "observed_at": when}
    return sorted(products.values(), key=lambda row: (row["observed_at"], row["asin"]), reverse=True)


def _support(word, kind, products, feature=None):
    brands = {_key(row["brand"]) for row in products if row.get("brand")}
    # Select one representative per verified parent before choosing display examples.
    families = {}
    for row in products:
        families.setdefault(_family(row), row)
    samples = list(families.values())
    representatives = list({key: sample for sample in reversed(samples)
                            if (key := _key(sample.get("brand")))}.values())
    examples = list({row["asin"]: row for row in [*reversed(representatives), *samples]}.values())[:4]
    return dict(keyword=word, kind=kind, feature=feature, brands=len(brands), families=len(families),
                observed_at=products[0]["observed_at"],
                sources=[{key: row.get(key) for key in ("asin", "title", "brand", "observed_at")} for row in examples])


def _direction_words(direction, products, preferred_sources):
    base = _support(direction.base, "base", products)
    featured = []
    for feature in direction.features:
        if _feature_match(feature, direction.base) or any(_feature_match(feature, query) for query in preferred_sources):
            continue
        hits = [row for row in products if _key(row.get("brand")) and _feature_match(feature, row.get("title") or "")]
        brands = {_key(row.get("brand")) for row in hits}
        if len(brands) < 2 or len({_family(row) for row in hits}) < 2:
            continue
        suffix = feature.startswith(("for ", "with ")) or feature.endswith((" pack", " count"))
        keyword = f"{direction.base} {feature}" if suffix else f"{feature} {direction.base}"
        featured.append((_support(keyword, "feature", hits, feature), hits))
    featured.sort(key=lambda item: (item[0]["brands"], item[0]["families"]), reverse=True)
    return [(base, products), *featured[:1]]


def _related(seed, query):
    return query == seed or (len(seed.split()) >= 2 and set(seed.split()).issubset(query.split()))


def keyword_inspiration(db, owner: str, category: str, seed: str = "", *, feedback_loader=None) -> dict:
    """Project finished, owner-bound observations only. No SP-API calls are made here."""
    seed = _key(seed)
    with db.read() as tx:
        history = tx.list_fields("opportunity_discovery_jobs",
            ("$.parameters.keyword", "$.result.observed_at", "$.result.references"),
            where={"$.owner": owner, "$.scope.marketplace": "US", "$.operation": "catalog_search",
                   "$.status": "succeeded", "$.phase": "finished"}, limit=150)
    snapshots = [(job_id, _key(keyword), observed_at, json.loads(refs))
                 for job_id, keyword, observed_at, refs in history if keyword and observed_at and refs]
    groups = []
    for direction in DIRECTIONS:
        if seed and not re.search(direction.context, seed):
            continue
        related = [snapshot for snapshot in snapshots if re.search(direction.context, snapshot[1])]
        products = _observations(related, lambda row: re.search(direction.title, row.get("title") or "", re.I))
        if not products:
            continue
        words = _direction_words(direction, products, [seed] if seed else [])
        groups.append((direction.label, words))
    if category == "recent" or (seed and not groups):
        used = {word["keyword"] for _, words in groups for word, _ in words}
        for snapshot in snapshots:
            query = snapshot[1]
            if query in used or (seed and not _related(seed, query)):
                continue
            products = _observations([snapshot], lambda row: bool(row.get("title")) and
                                     (category == "recent" or _storage_category(row)))
            if products:
                groups.append((query, [(_support(query, "history", products), products)]))
                used.add(query)
    if category == "recent":
        groups.sort(key=lambda item: item[1][0][0]["observed_at"], reverse=True)
    else:
        groups.sort(key=lambda item: (len(item[1]) > 1, item[1][0][0]["observed_at"]), reverse=True)
    groups = groups[:MAX_GROUPS]
    if feedback_loader:
        targets = {}
        for _, words in groups:
            for word, products in words:
                if word["feature"] in FEATURE_TOPICS:
                    targets[word["keyword"]] = products
        keys = {("item_review_topics", row["asin"]) for rows in targets.values() for row in rows}
        keys.update(("browse_node_return_topics", node) for rows in targets.values() for row in rows for node in _nodes(row))
        feedback = feedback_loader(keys) if keys else {}
        for _, words in groups:
            for word, _ in words:
                items = targets.get(word["keyword"], [])
                scope = [("item_review_topics", row["asin"]) for row in items]
                scope.extend(("browse_node_return_topics", node) for row in items for node in _nodes(row))
                match = next((topic for key in dict.fromkeys(scope) for topic in feedback.get(key, [])
                              if topic["topic"] in FEATURE_TOPICS.get(word["feature"], set())), None)
                if match:
                    word["feedback"] = match
    return dict(marketplace="US", category=category, seed=seed, is_demand_evidence=False,
                groups=[dict(label=label, terms=[word for word, _ in words]) for label, words in groups])
