export type CategoryName = { id: string; zh: string; en: string };
export type ResearchCategory = {
  parent: CategoryName | null;
  niche: CategoryName;
  basis?: string;
  keyword_zh?: string;
};

export const displayCategory = (name: CategoryName) => `${name.zh} / ${name.en}`;

export function categoryPath(category: ResearchCategory) {
  return [category.parent, category.niche].filter(name => name !== null).map(displayCategory).join(" › ");
}
