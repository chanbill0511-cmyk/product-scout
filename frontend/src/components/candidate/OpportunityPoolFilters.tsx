import type { PoolFilters } from "@/lib/opportunityPool";
import type { PoolGroup } from "@/lib/opportunityPoolTypes";

type Choice = { value: string; label: string };
type Props = { filters: PoolFilters; groups: PoolGroup[]; onChange: (next: PoolFilters) => void };

export default function OpportunityPoolFilters({ filters, groups, onChange }: Props) {
  const refs = groups.flatMap(group => group.references);
  const choices = (read: (item: typeof refs[number]) => [string | null | undefined, string | null | undefined]) => {
    const values = new Map<string, string>();
    for (const item of refs) {
      const [value, label] = read(item);
      if (value) values.set(value, label || value);
    }
    return [...values].map(([value, label]) => ({ value, label })).sort((a, b) => a.label.localeCompare(b.label));
  };
  const attributes = (key: "materials" | "features") => [...new Set(refs.flatMap(item => item.spec[key] || []))]
    .sort().map(value => ({ value, label: value }));
  const select = (key: keyof PoolFilters, label: string, values: Choice[], placeholder = "全部") =>
    <label className="min-w-0 text-sm">{label}
      <select className="field mt-1 w-full" value={String(filters[key] || "")} onChange={e => onChange({ ...filters, [key]: e.target.value })}>
        <option value="">{placeholder}</option>
        {filters[key] && !values.some(item => item.value === filters[key]) &&
          <option value={String(filters[key])}>{String(filters[key])}</option>}
        {values.map(item => <option key={item.value} value={item.value}>{item.label}</option>)}
      </select>
    </label>;
  const field = (key: keyof PoolFilters, label: string, unit = "", step = "any") =>
    <label className="min-w-0 text-sm">{label}{unit ? `（${unit}）` : ""}
      <input className="field mt-1 w-full" type="number" value={String(filters[key] || "")} min="0" step={step}
        onChange={e => onChange({ ...filters, [key]: e.target.value })} />
    </label>;
  const flag = (key: keyof PoolFilters, label: string) =>
    <label className="flex min-h-9 items-center gap-2 text-sm">
      <input type="checkbox" checked={Boolean(filters[key])} onChange={e => onChange({ ...filters, [key]: e.target.checked })} />{label}
    </label>;
  const term = (key: keyof PoolFilters, label: string) =>
    <label className="min-w-0 text-sm">{label}
      <input className="field mt-1 w-full" maxLength={120} value={String(filters[key] || "")}
        onChange={e => onChange({ ...filters, [key]: e.target.value })} />
    </label>;
  return <details className="mt-4 rounded-lg border border-slate-200 p-3">
    <summary className="cursor-pointer text-sm font-semibold">更多筛选</summary>
    <div className="mt-3 grid gap-4 lg:grid-cols-2">
      <fieldset className="space-y-2"><legend className="text-sm font-medium">目录与包装</legend>
        <div className="grid grid-cols-2 gap-2">
          {select("category", "目录分类", choices(item => [item.spec.classification_id, item.spec.classification]))}
          {select("productType", "商品类型", choices(item => [item.product_type, item.product_type]))}
          {select("style", "款式", choices(item => [item.spec.style, item.spec.style]))}
          {select("brand", "品牌", choices(item => [item.brand, item.brand]))}
          {select("material", "目录材质", attributes("materials"))}
          {select("feature", "目录功能属性", attributes("features"))}
          {field("packageCount", "目录包装件数", "", "1")}
          {field("maxLength", "商品最大长度", "cm")}
          {field("maxWidth", "商品最大宽度", "cm")}
          {field("maxHeight", "商品最大高度", "cm")}
          {field("maxWeight", "商品最大重量", "g")}
          {field("maxPackageLength", "包装最大长度", "cm")}
          {field("maxPackageWidth", "包装最大宽度", "cm")}
          {field("maxPackageHeight", "包装最大高度", "cm")}
          {field("maxPackageWeight", "包装最大重量", "g")}
        </div>
      </fieldset>
      <fieldset className="space-y-2"><legend className="text-sm font-medium">样本和报价</legend>
        <div className="grid grid-cols-2 gap-2">
          {field("sampleCount", "最少去重参考", "", "1")}
          {field("pricedCount", "最少有报价样本", "", "1")}
          {select("priceUnit", "价格筛选口径", [{ value: "each", label: "按已确认销售单位折算每件" }], "商品观察报价")}
          {select("quoteState", "报价状态", [{ value: "observed", label: "当前已观察" }, { value: "pending", label: "待核验" }])}
        </div>
        {flag("confirmedFamily", "要求明确变体家族")}
        {flag("comparableOnly", "至少两个独立样本有同件数、同尺寸的当前报价")}
      </fieldset>
      <fieldset className="space-y-2"><legend className="text-sm font-medium">需求与体验</legend>
        <div className="grid grid-cols-2 gap-2">
          {select("demandScope", "需求范围", [{ value: "keyword", label: "整词" }], "方向关联的 ASIN")}
          {select("demandMetric", "需求指标", [{ value: "UNITS_SOLD", label: "销量" }, { value: "CONVERSION_RATE", label: "转化率" }], "搜索量")}
          {field("demandMin", "最低需求值", filters.demandMetric === "CONVERSION_RATE" ? "%" : "")}
          {field("demandPeriods", "最少连续月期", "", "1")}
          {term("reviewTopic", "评价主题")}
          {select("reviewSentiment", "评价类型", [{ value: "positive", label: "正面" }, { value: "negative", label: "负面" }])}
          {term("returnTopic", "类目退货主题")}
        </div>
        {flag("recentDemand", "要求近 30 天内的需求观察")}
        {flag("recurringTopic", "要求至少两个已证家族出现同类负评")}
      </fieldset>
      <fieldset className="space-y-2"><legend className="text-sm font-medium">进入门槛</legend>
        <div className="grid grid-cols-2 gap-2">
          {field("maxFee", "最高平台费用估算", "USD")}
          {select("listingStatus", "上架限制", [
            { value: "no_reported_restriction", label: "未返回限制" }, { value: "restricted", label: "返回限制" },
            { value: "pending", label: "待核验" },
          ])}
        </div>
        {flag("hideUnknown", "只看已确认匹配")}
      </fieldset>
    </div>
  </details>;
}
