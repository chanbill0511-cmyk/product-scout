const translations: Record<string, string> = {
  "bath rugs": "浴室地垫", "bath towels": "浴巾", "bathroom accessory sets": "浴室配件套装",
  "bathroom cleaners": "浴室清洁剂", "bathroom organizers": "浴室收纳用品",
  "bathroom sink & bathtub accessories": "浴室水槽与浴缸配件", "canisters": "储物罐",
  "digital": "数字商品", "over-the-toilet storage": "马桶上方收纳", "pull-out organizers": "抽拉式收纳架",
  "reed diffuser sets": "藤条香薰套装", "shower caddies": "淋浴收纳架", "shower curtain liners": "浴帘内衬",
  "table lamps": "台灯", "toilet accessories": "马桶配件", "toilet seats": "马桶座圈",
  "storage rack": "收纳架", "storage box": "收纳盒", "storage drawer": "收纳抽屉",
  "home organizer": "家居收纳用品", "bathroom accessory": "浴室配件", "tray": "托盘",
  "stackable": "可堆叠", "tiered": "分层式", "modern": "现代风", "rustic": "乡村风", "traditional": "传统风",
  "wall mounted": "壁挂式", "freestanding": "独立式", "countertop": "台面式", "corner": "转角式",
  "adjustable": "可调节", "foldable": "可折叠", "portable": "便携式", "non slip": "防滑",
  "waterproof": "防水", "rust resistant": "防锈", "easy to clean": "易清洁", "removable": "可拆卸",
  "wood": "木材", "bamboo": "竹材", "plastic": "塑料", "acrylic": "亚克力", "glass": "玻璃",
  "steel": "钢", "stainless steel": "不锈钢", "metal": "金属", "aluminum": "铝", "iron": "铁",
  "ceramic": "陶瓷", "silicone": "硅胶", "cotton": "棉", "polyester": "聚酯纤维", "resin": "树脂",
  "amazon basics": "亚马逊基础款", "amazonbasics": "亚马逊基础款", "ikea": "宜家", "philips": "飞利浦",
};

export function bilingualCatalogValue(original: string, brand = false): string {
  if (!original) return original;
  const key = original.trim().toLowerCase().replace(/[_-]+/g, " ").replace(/\s+/g, " ");
  const label = Object.hasOwn(translations, key) ? translations[key] :
    Object.hasOwn(translations, original.toLowerCase()) ? translations[original.toLowerCase()] : "";
  const translated = brand && !["amazon basics", "amazonbasics", "ikea", "philips"].includes(key) ? "" : label;
  return translated ? `${translated} · ${original}` : original;
}
