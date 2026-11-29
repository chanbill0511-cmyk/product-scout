import ProductImage from "@/components/product/ProductImage";
import { bilingualCatalogValue } from "@/lib/catalogLabels";
import type { ResultRow } from "@/lib/useDiscoveryJob";

const us = "ATVPDKIKX0DER";
const properties = [["length", "长"], ["width", "宽"], ["height", "高"], ["weight", "重"]] as const;

export default function CatalogPreview({ row, observedAt, selected, onSelect, onReviews }: {
  row: ResultRow; observedAt: string; selected: boolean; onSelect: () => void; onReviews?: () => void;
}) {
  const dimensions = row.dimensions?.find(item => item?.marketplaceId === us);
  const classification = row.catalog_classification?.displayName ||
    row.browse_nodes?.find(item => item?.marketplaceId === us)?.classifications?.find(item => item?.displayName)?.displayName;
  const format = (scope: "item" | "package") => properties.flatMap(([key, label]) => {
    const measurement = dimensions?.[scope]?.[key];
    return measurement && Number.isFinite(measurement.value) && measurement.unit
      ? [`${label} ${measurement.value} ${measurement.unit}`] : [];
  }).join(" · ") || "目录未提供";
  const time = row.observed_at || observedAt;
  return <section aria-label="商品概况" className="min-w-0 rounded-xl border border-teal-200 bg-white p-4">
    <div className="flex items-start gap-3">
      <ProductImage source="amazon" url={row.main_image_url} title={row.title || row.asin} className="h-20 w-20 shrink-0 sm:h-24 sm:w-24" detail />
      <div className="min-w-0">
        <h3 className="text-xs font-semibold text-teal-800">Amazon 美国站 · 商品概况</h3>
        <p className="mt-1 break-words text-sm font-semibold leading-snug">{row.title || row.asin}</p>
        <a className="mt-1 inline-block text-xs text-primary-700 underline" href={`https://www.amazon.com/dp/${row.asin}`} target="_blank" rel="noreferrer">{row.asin} ↗</a>
      </div>
    </div>
    <dl className="mt-3 divide-y divide-slate-100 border-y border-slate-100 text-xs">
      {[["品牌", row.brand && bilingualCatalogValue(row.brand, true)], ["类目", classification && bilingualCatalogValue(classification)],
        ["商品类型", row.product_type && bilingualCatalogValue(row.product_type)], ["商品规格", format("item")], ["包装规格", format("package")],
        ["变体", row.variation_role === "parent" ? "父体" : row.variation_role === "child" ? "子体" : null],
      ].map(([label, value]) => <div key={label} className="grid grid-cols-[4rem_minmax(0,1fr)] gap-2 py-2"><dt className="text-slate-500">{label}</dt><dd className="break-words">{value || "目录未提供"}</dd></div>)}
    </dl>
    <p className="mt-2 break-words text-xs text-slate-500">目录观察 {time ? <time dateTime={time}>{time.slice(0, 16).replace("T", " ")} UTC</time> : "时间未提供"}</p>
    {row.source_evidence_id && <details className="mt-1 break-all text-xs text-slate-500"><summary className="cursor-pointer">目录证据</summary>{row.source_evidence_id}</details>}
    <div className="mt-3 flex flex-wrap gap-2">
      <button type="button" className={selected ? "btn-light" : "btn-dark"} onClick={onSelect}>{selected ? "取消选入" : "选入机会"}</button>
      {onReviews && <button type="button" className="btn-light" onClick={onReviews}>看官方评论</button>}
    </div>
  </section>;
}
