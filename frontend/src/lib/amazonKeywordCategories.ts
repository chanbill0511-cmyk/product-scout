export type CategoryName = { id: string; zh: string | null; en: string; parent_id?: string | null;
  kind?: "browse" | "niche" | "research" };
export type ResearchCategory = {
  parent: CategoryName | null;
  niche: CategoryName;
  path?: CategoryName[];
  basis?: string;
  keyword_zh?: string;
};

export const displayCategory = (name: CategoryName) => `${name.zh || "待补中文"} / ${name.en}`;

export function categoryPath(category: ResearchCategory) {
  return (category.path ?? [category.parent, category.niche].filter(name => name !== null)).map(displayCategory).join(" › ");
}
