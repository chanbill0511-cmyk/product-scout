export interface CategoryOption {
  id: string;
  label: string;
  label_zh?: string;
  path?: string[];
  path_zh?: string[];
  risk_category?: string;
  level?: number;
  parent_id?: string | null;
  selection_tags?: string[];
}

export interface CategoryContext {
  amazon_category_id?: string;
  amazon_category_label?: string;
  amazon_category_label_zh?: string;
  amazon_category_path?: string[];
  amazon_category_path_zh?: string[];
  risk_category?: string;
  selection_tags?: string[];
  match_type?: string;
}

export interface SelectionDimension {
  id: string;
  label: string;
  label_en: string;
}

export const FALLBACK_CATEGORY_OPTIONS: CategoryOption[] = [
  { id: "electronics", label: "Electronics", label_zh: "电子产品", path: ["Electronics"], path_zh: ["电子产品"], level: 1 },
  { id: "home_kitchen", label: "Home & Kitchen", label_zh: "家居与厨房", path: ["Home & Kitchen"], path_zh: ["家居与厨房"], level: 1 },
  { id: "kitchen_dining", label: "Kitchen & Dining", label_zh: "厨房与餐厨", path: ["Home & Kitchen", "Kitchen & Dining"], path_zh: ["家居与厨房", "厨房与餐厨"], level: 2 },
  { id: "pet_supplies", label: "Pet Supplies", label_zh: "宠物用品", path: ["Pet Supplies"], path_zh: ["宠物用品"], level: 1 },
  { id: "sports_outdoors", label: "Sports & Outdoors", label_zh: "运动与户外", path: ["Sports & Outdoors"], path_zh: ["运动与户外"], level: 1 },
  { id: "baby", label: "Baby Products", label_zh: "母婴用品", path: ["Baby Products"], path_zh: ["母婴用品"], level: 1 },
  { id: "office_products", label: "Office Products", label_zh: "办公用品", path: ["Office Products"], path_zh: ["办公用品"], level: 1 },
];

export const FALLBACK_SELECTION_DIMENSIONS: SelectionDimension[] = [
  { id: "repeat_purchase", label: "复购属性", label_en: "Repeat Purchase" },
  { id: "certification", label: "认证要求", label_en: "Certification" },
  { id: "design", label: "设计差异化", label_en: "Design Differentiation" },
  { id: "low_risk", label: "低准入风险", label_en: "Lower Entry Risk" },
];

export const CATEGORY_LABELS: Record<string, string> = {
  general: "通用商品",
  kitchen: "厨房",
  kitchen_dining: "厨房与餐厨",
  office: "办公",
  office_products: "办公用品",
  pet: "宠物",
  pet_supplies: "宠物用品",
  sports: "运动",
  sports_outdoors: "运动与户外",
  baby: "母婴用品",
  electronics: "电子产品",
  home: "家居",
  home_kitchen: "家居与厨房",
  beauty: "美妆",
  beauty_health: "美妆与健康",
  clothing: "服装",
  automotive: "汽车用品",
  tools: "工具与家装",
};

export function categoryPathLabel(ctx?: CategoryContext, fallback?: string) {
  const en = ctx?.amazon_category_path?.join(" › ");
  const zh = ctx?.amazon_category_path_zh?.join(" › ");
  if (en && zh) return `${en} / ${zh}`;
  if (zh) return zh;
  if (en) return en;
  return CATEGORY_LABELS[fallback || ""] || fallback || "未分类";
}

export function categoryOptionLabel(option: CategoryOption) {
  const en = option.path?.join(" › ") || option.label;
  const zh = option.path_zh?.join(" › ") || option.label_zh || "";
  const prefix = option.level && option.level > 1 ? "  " : "";
  return `${prefix}${en}${zh ? `（${zh}）` : ""}`;
}

export function selectionTagLabel(tag: string, dimensions: SelectionDimension[] = []) {
  const found = dimensions.find(item => item.id === tag);
  if (found) return found.label;
  return tag.replace(/_/g, " ");
}
