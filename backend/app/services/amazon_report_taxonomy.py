"""US POE browse tree and source-specific Amazon report category filters."""
from hashlib import sha256
import re
import unicodedata

from app.services.amazon_poe_category_labels import BROWSE_LABELS_ZH, NICHE_ID_LABELS_ZH, NICHE_LABELS_ZH

ROOTS = (
    ("luxury", "Amazon Luxury", "亚马逊奢品"),
    ("appliances", "Appliances", "家电"),
    ("arts", "Arts, Crafts & Sewing", "艺术、手工与缝纫"),
    ("automotive", "Automotive", "汽车用品"),
    ("baby", "Baby Products", "母婴用品"),
    ("beauty", "Beauty & Personal Care", "美妆与个护"),
    ("phones", "Cell Phones & Accessories", "手机与配件"),
    ("fashion", "Clothing, Shoes & Jewelry", "服装、鞋履与珠宝"),
    ("collectibles", "Collectibles & Fine Art", "收藏品与艺术品"),
    ("electronics", "Electronics", "电子产品"),
    ("grocery", "Grocery & Gourmet Food", "食品杂货与美食"),
    ("health", "Health & Household", "健康与家居日用"),
    ("home", "Home & Kitchen", "家居与厨房"),
    ("industrial", "Industrial & Scientific", "工业与科研用品"),
    ("music", "Musical Instruments", "乐器"),
    ("office", "Office Products", "办公用品"),
    ("other", "Other", "其他"),
    ("garden", "Patio, Lawn & Garden", "庭院、草坪与园艺"),
    ("pets", "Pet Supplies", "宠物用品"),
    ("sports", "Sports & Outdoors", "运动与户外"),
    ("tools", "Tools & Home Improvement", "工具与家装"),
    ("toys", "Toys & Games", "玩具与游戏"),
    ("video_games", "Video Games", "电子游戏"),
)
PHONE_SECTIONS = (
    ("Accessories", "配件"), ("Cases, Holsters & Sleeves", "保护壳、腰夹与保护套"),
    ("Cell Phones", "手机"), ("SIM Cards & Prepaid Minutes", "SIM 卡与预付通话"),
)
ACCESSORIES = (
    ("Adhesive Card Holders", "贴式卡包"), ("Anti-Radiation Stickers & Chips", "防辐射贴片与芯片"),
    ("Automobile Accessories", "车载配件"), ("Cables & Adapters", "线缆与适配器"),
    ("Chargers & Power Adapters", "充电器与电源适配器"), ("Décor", "装饰配件"),
    ("Gaming Accessories", "游戏配件"), ("Grips", "手机握持配件"), ("Lanyards & Wrist Straps", "挂绳与腕带"),
    ("Maintenance, Upkeep & Repairs", "保养与维修"), ("Mounts", "固定支架"),
    ("Photo & Video Accessories", "摄影摄像配件"), ("Projectors", "投影仪"), ("Protective Skins", "保护贴膜"),
    ("Screen Expanders & Magnifiers", "屏幕放大器"), ("Signal Boosters", "信号增强器"),
    ("Single Ear Bluetooth Headsets", "单耳蓝牙耳机"), ("Smartwatch Accessories", "智能手表配件"),
    ("Stands", "桌面支架"), ("Stylus Parts & Accessories", "触控笔零件与配件"),
    ("Stylus Pens", "触控笔"), ("UV Phone Sterilizer Boxes", "手机紫外线消毒盒"),
    ("Virtual Reality (VR) Headsets", "虚拟现实头显"),
)
CASES = (
    ("Armbands", "运动臂带"), ("Basic Cases", "基础保护壳"), ("Battery Charger Cases", "充电保护壳"),
    ("Bumpers", "防撞边框"), ("Case & Cover Bundles", "保护壳与保护套组合"),
    ("Crossbody & Lanyard Cases", "斜挎与挂绳保护壳"), ("Dry Bags", "防水袋"), ("Flip Cases", "翻盖保护壳"),
    ("Holsters", "手机腰夹"), ("Sleeves", "手机保护袋"), ("Waterproof Phone Cases", "防水手机壳"),
)
# Niche ids are the observed POE identifiers. Browse-node paths and demand niches
# carry separate types so a niche never becomes an invented browse node.
NICHES = (
    ("cd424f43-3534-4ecd-8133-111193a89956", "iphone 17 pro max case", "iPhone 17 Pro Max 保护壳"),
    ("6f05701d1163ab480b5c4acd933a1ba5", "apple watch band", "Apple Watch 表带"),
    ("bfabd261b9f7ad710d330559544cbf19", "portable charger", "便携充电宝"),
    ("48332a1da9f143cac7cca89f2cdbce56", "phone mount for car", "车载手机支架"),
)
ABA_CATEGORIES = {
    "Wireless": "无线通信", "Mobile Electronics": "移动电子产品", "Electronics": "电子产品",
    "PC": "电脑", "Camera": "相机", "Home": "家居", "Kitchen": "厨房",
    "Home Improvement": "家装", "Tools": "工具", "Furniture": "家具", "Toys": "玩具", "Sports": "运动",
    "Outdoors": "户外", "Automotive": "汽车用品", "Office Products": "办公用品",
    "Video Games": "电子游戏", "Pet Products": "宠物用品", "Baby": "母婴用品",
    "Beauty": "美妆", "Health & Personal Care": "健康与个护", "Books": "图书",
    "Musical Instruments": "乐器", "Apparel": "服装", "Shoes": "鞋履", "Jewelry": "珠宝",
}
ROOT_ID_BY_NAME = {en: f"amazon:{key}" for key, en, _ in ROOTS}
KNOWN_ZH = {en: zh for _, en, zh in ROOTS} | dict((*PHONE_SECTIONS, *ACCESSORIES, *CASES))


def label_key(value):
    text = unicodedata.normalize("NFKC", value).casefold().replace("’", "'")
    text = re.sub(r"[-‐‑]", " ", text)
    return " ".join(text.replace("&", " and ").split())


_BROWSE_ZH = {label_key(en): zh for en, zh in (KNOWN_ZH | BROWSE_LABELS_ZH).items()}
_NICHE_ZH = {label_key(en): zh for en, zh in NICHE_LABELS_ZH.items()}


def localize_node(node):
    if node.get("zh") and node.get("zh_source") not in {"glossary", "local_model"}:
        return node
    english = label_key(node["en"])
    if node["kind"] == "niche":
        chinese = NICHE_ID_LABELS_ZH.get(node.get("niche_id")) or _NICHE_ZH.get(english)
    else:
        chinese = _BROWSE_ZH.get(english)
    if not chinese:
        return node
    return {**node, "zh": chinese, "zh_source": "glossary"}


def browse_key(parent, english):
    return "amazon:" + sha256(f"{parent}\0{english}".encode()).hexdigest()[:20]


def official_nodes():
    roots = [
        {"id": f"amazon:{key}", "parent_id": None, "en": en, "zh": zh, "kind": "browse",
         "amazon_browse_id": "2335753011" if key == "phones" else None}
        for key, en, zh in ROOTS
    ]
    phones = ROOT_ID_BY_NAME["Cell Phones & Accessories"]
    accessory = browse_key(phones, "Accessories")
    cases = browse_key(phones, "Cases, Holsters & Sleeves")
    branches = [make_node(phones, en, zh) for en, zh in PHONE_SECTIONS]
    branches.extend(make_node(accessory, en, zh) for en, zh in ACCESSORIES)
    branches.extend(make_node(cases, en, zh) for en, zh in CASES)
    for node in branches:
        if node["id"] in {accessory, cases}:
            node["amazon_browse_id"] = "2407755011" if node["id"] == accessory else "2407760011"
    details = [{"id": f"poe:{niche}", "parent_id": cases if english == "iphone 17 pro max case" else phones, "en": english, "zh": chinese,
                "kind": "niche", "niche_id": niche} for niche, english, chinese in NICHES]
    return {node["id"]: node for node in [*roots, *branches, *details]}


def make_node(parent, english, chinese=None):
    return localize_node({"id": browse_key(parent, english), "parent_id": parent, "en": english,
                          "zh": chinese, "kind": "browse"})


def trail(nodes, scope):
    leaf = nodes.get(scope)
    path = []
    while leaf and not any(part["id"] == leaf["id"] for part in path):
        path.append(leaf)
        leaf = nodes.get(leaf["parent_id"])
    return list(reversed(path))


def amazon_scope(scope):
    return scope.startswith(("amazon:", "poe:"))


def checked_niche_id(value):
    return bool(re.fullmatch(r"(?:[0-9a-f]{32}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})", value or ""))


def categorize_phone(keyword, nodes):
    word = keyword.casefold()
    phone = ROOT_ID_BY_NAME["Cell Phones & Accessories"]
    children = {node["en"]: node["id"] for node in nodes.values() if node["kind"] == "browse" and phone in
                {part["id"] for part in trail(nodes, node["id"])}}
    phone_context = bool(re.search(r"\b(?:iphone|(?:samsung )?galaxy|pixel|phone)\b", word))
    if phone_context and re.search(r"\b(?:case|cases|holster|sleeve)\b", word):
        return children.get("Cases, Holsters & Sleeves")
    if re.search(r"\b(?:apple watch bands?|smartwatch bands?)\b", word):
        return children.get("Smartwatch Accessories")
    if re.search(r"\b(?:portable charger|power bank|phone charger)\b", word):
        return children.get("Chargers & Power Adapters")
    if phone_context and re.search(r"\b(?:mount|holder)\b", word) and "car" in word:
        return children.get("Automobile Accessories")
    if phone_context:
        return phone
    return None
