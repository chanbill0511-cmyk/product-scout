import { displayCategory, type CategoryName } from "@/lib/amazonKeywordCategories";

export default function AmazonCategoryPicker({options, value, onChange, label, emptyLabel = "全部类目"}: {
  options: CategoryName[]; value: string; onChange: (value: string) => void; label: string; emptyLabel?: string;
}) {
  const index = new Map(options.map(node => [node.id,node]));
  const path: CategoryName[] = [];
  for (let current = index.get(value); current && path.length < 10; current = index.get(current.parent_id ?? "")) {
    path.unshift(current);
  }
  const levels = [null, ...path.map(node => node.id)].map((parent, depth) => ({
    parent, selected: path[depth]?.id || "", choices: options.filter(node => (node.parent_id ?? null) === parent), depth,
  })).filter(level => level.choices.length);
  if (!levels.length) return null;
  return <fieldset className="min-w-0">
    <legend className="mb-1 text-sm font-medium">{label}</legend>
    <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
      {levels.map(({parent, selected, choices, depth}) => {
        const tier = depth === 0 ? "大类目" : depth === 1 ? "子类目" : `第 ${depth + 1} 级 / 细分市场`;
        return <label className="min-w-0 text-xs text-slate-600" key={parent ?? "root"}>{tier}
          <select className="field mt-1 w-full" value={selected} onChange={event => onChange(event.target.value || parent || "")}>
            <option value="">{parent ? "查看此级汇总" : emptyLabel}</option>
            {choices.map(node => <option key={node.id} value={node.id}>{displayCategory(node)}{node.kind === "niche" ? " · POE" : ""}</option>)}
          </select>
        </label>;
      })}
    </div>
  </fieldset>;
}
