import type { ReactNode } from "react";
import ProductImage from "@/components/product/ProductImage";
import CatalogObservationPanel from "@/components/candidate/CatalogObservationPanel";
import { bilingualCatalogValue } from "@/lib/catalogLabels";
import type { PreviewPrice, useCatalogPreviewMetrics } from "@/lib/catalogPreviewMetrics";
import type { ResultRow } from "@/lib/useDiscoveryJob";

const us = "ATVPDKIKX0DER";
const properties = [["length", "长"], ["width", "宽"], ["height", "高"], ["weight", "重"]] as const;
const dollars = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const integer = new Intl.NumberFormat("en-US");
const measurementFormat = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2, useGrouping: false });
const unitLabels: Record<string, string> = { inches: "in", pounds: "lb", centimeters: "cm", grams: "g", kilograms: "kg", ounces: "oz" };
type Metrics = ReturnType<typeof useCatalogPreviewMetrics>;

function Field({ label, children }: { label: string; children: ReactNode }) {
  return <div className="grid grid-cols-[6.25rem_minmax(0,1fr)] gap-2 py-2">
    <dt className="text-slate-500">{label}</dt><dd className="min-w-0 break-words">{children}</dd>
  </div>;
}

export function priceRange(low: number, high: number) {
  const min = dollars.format(low);
  const max = dollars.format(high);
  return min === max ? min : `${min}–${max}`;
}

export function catalogRanks(row: ResultRow) {
  const group = row.sales_ranks?.find(item => item.marketplaceId === us);
  return Array.from(new Set([
    ...(group?.classificationRanks || []), ...(group?.displayGroupRanks || []),
  ].flatMap(item => item?.title && typeof item.rank === "number" && Number.isSafeInteger(item.rank) && item.rank > 0
    ? [`${bilingualCatalogValue(item.title)} #${integer.format(item.rank)}`] : []))).slice(0, 3);
}

export function catalogQuantity(row: ResultRow) {
  return [row.item_count && `${integer.format(row.item_count)} 件`,
    row.package_quantity && `${integer.format(row.package_quantity)} 包`].filter(Boolean).join(" · ");
}

function utcTime(value: string) {
  return <time dateTime={value}>{value.slice(0, 16).replace("T", " ")} UTC</time>;
}

function Quote({ metrics, batchQuote, quantity }: { metrics?: Metrics; batchQuote?: PreviewPrice; quantity?: number | null }) {
  const state = metrics?.quote;
  const price = batchQuote ?? state?.data;
  const low = price?.price_min_usd;
  const high = price?.price_max_usd;
  return <Field label={price?.state === "historical" ? "历史新品报价" : "新品报价区间"}>
    {low != null && high != null ? <>
      <p className="font-semibold tabular-nums text-teal-900">{priceRange(low, high)}</p>
      <p className="mt-1 text-slate-600">
        {price?.offer_count == null ? "报价样本" : `${price.offer_count} 个报价样本`} · 未含运费
        {price?.observed_at && <> · {utcTime(price.observed_at)}</>}
      </p>
      {quantity != null && quantity > 1 && <p className="mt-1 tabular-nums text-slate-600">
        按目录件数折合每件 {priceRange(low / quantity, high / quantity)}
      </p>}
    </> : <div className="flex flex-wrap gap-x-2" aria-live="polite">
      <span>{state?.error || (price?.state === "no_price" ? "暂无可用的新品报价"
        : price?.state === "parent" ? "请选择具体子体查看报价"
        : price?.error_code === "HTTP_403" ? "Amazon 账号暂无报价权限"
        : price?.state === "unavailable" ? "报价暂不可用"
        : price?.state === "unqueried" ? "本批暂未取得报价" : metrics ? "正在查询 Amazon 报价…" : "暂无报价")}</span>
      {metrics?.retryQuote && (state?.error || price?.state === "unavailable") && <button type="button" onClick={metrics.retryQuote}
        className="text-primary-700 underline">重试</button>}
    </div>}
  </Field>;
}

export default function CatalogPreview({ row, observedAt, selected, onSelect, onReviews, metrics, batchQuote }: {
  row: ResultRow; observedAt: string; selected?: boolean; onSelect?: () => void; onReviews?: () => void;
  metrics?: Metrics; batchQuote?: PreviewPrice;
}) {
  const dimensions = row.dimensions?.find(item => item?.marketplaceId === us);
  const classification = row.catalog_classification?.displayName ||
    row.browse_nodes?.find(item => item?.marketplaceId === us)?.classifications?.find(item => item?.displayName)?.displayName;
  const format = (scope: "item" | "package") => {
    const entries = properties.map(([key, label]) => {
      const measurement = dimensions?.[scope]?.[key];
      if (typeof measurement?.value !== "number" || !Number.isFinite(measurement.value) || !measurement.unit) return null;
      const value = measurement.value > 0 && measurement.value < 0.005 ? "<0.01" : measurementFormat.format(measurement.value);
      return { label, value, unit: unitLabels[measurement.unit.toLowerCase()] || measurement.unit };
    });
    const [length, width, height, weight] = entries;
    const sizes = length && width?.unit === length.unit && height?.unit === length.unit
      ? [`${length.value} × ${width.value} × ${height.value} ${length.unit}`]
      : entries.slice(0, 3).flatMap(entry => entry ? [`${entry.label} ${entry.value} ${entry.unit}`] : []);
    if (weight) sizes.push(`重 ${weight.value} ${weight.unit}`);
    return sizes.join(" · ") || "目录未提供";
  };
  const time = row.observed_at || observedAt;
  const ranks = catalogRanks(row);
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
      <Quote metrics={metrics} batchQuote={batchQuote} quantity={row.item_count} />
      <Field label="类目畅销排名">{ranks.length ? <ul className="space-y-0.5">
        {ranks.map(rank => <li key={rank}>{rank}</li>)}
      </ul> : "目录未提供"}</Field>
      <Field label="套装件数">
        {catalogQuantity(row) || "目录未提供"}{row.package_quantity && !row.item_count ? " · 内含件数未提供" : ""}
      </Field>
    </dl>
    <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1 border-b border-slate-100 py-2 text-xs">
      <a className="font-medium text-primary-700 underline" href={`https://www.amazon.com/dp/${row.asin}`} target="_blank" rel="noreferrer">
        查看 Amazon 价格历史 ↗
      </a>
      <span className="text-slate-600">支持的商品可在价格旁选择 Price History</span>
    </div>
    {metrics && <CatalogObservationPanel key={row.asin} row={row} metrics={metrics} />}
    <dl className="mt-3 divide-y divide-slate-100 border-y border-slate-100 text-xs">
      {[["品牌", row.brand && bilingualCatalogValue(row.brand, true)], ["类目", classification && bilingualCatalogValue(classification)],
        ["商品类型", row.product_type && bilingualCatalogValue(row.product_type)], ["商品规格", format("item")], ["包装规格", format("package")],
        ["变体", row.variation_role === "parent" ? "父体" : row.variation_role === "child" ? "子体" : null],
      ].map(([label, value]) => <Field key={label} label={label}>{value || "目录未提供"}</Field>)}
    </dl>
    <p className="mt-2 break-words text-xs text-slate-500">目录观察 {time ? utcTime(time) : "时间未提供"}</p>
    {row.source_evidence_id && <details className="mt-1 break-all text-xs text-slate-500"><summary className="cursor-pointer">目录证据</summary>{row.source_evidence_id}</details>}
    {(onSelect || onReviews) && <div className="mt-3 flex flex-wrap gap-2">
      {onSelect && <button type="button" className={selected ? "btn-light" : "btn-dark"} onClick={onSelect}>{selected ? "取消选入" : "选入机会"}</button>}
      {onReviews && <button type="button" className="btn-light" onClick={onReviews}>看官方评论</button>}
    </div>}
  </section>;
}
