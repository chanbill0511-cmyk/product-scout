import type { ReactNode } from "react";
import ProductImage from "@/components/product/ProductImage";
import { bilingualCatalogValue } from "@/lib/catalogLabels";
import type { useCatalogPreviewMetrics } from "@/lib/catalogPreviewMetrics";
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

function Quote({ metrics, quantity }: { metrics?: Metrics; quantity?: number | null }) {
  const state = metrics?.quote;
  const price = state?.data;
  const low = price?.price_min_usd;
  const high = price?.price_max_usd;
  return <Field label={price?.state === "historical" ? "历史新品报价" : "新品报价区间"}>
    {low != null && high != null ? <>
      <p className="font-semibold tabular-nums text-teal-900">{priceRange(low, high)}</p>
      <p className="mt-1 text-slate-600">
        {price?.offer_count} 个报价样本 · 未含运费{price?.observed_at && <> · {utcTime(price.observed_at)}</>}
      </p>
      {quantity != null && quantity > 1 && <p className="mt-1 tabular-nums text-slate-600">
        按目录件数折合每件 {priceRange(low / quantity, high / quantity)}
      </p>}
    </> : <div className="flex flex-wrap gap-x-2" aria-live="polite">
      <span>{state?.error || (price?.state === "no_price" ? "暂无可用的新品报价"
        : price?.state === "parent" ? "请选择具体子体查看报价"
        : price?.error_code === "HTTP_403" ? "Amazon 账号暂无报价权限"
        : price?.state === "unavailable" ? "报价暂不可用" : metrics ? "正在查询 Amazon 报价…" : "暂无报价")}</span>
      {(state?.error || price?.state === "unavailable") && <button type="button" onClick={metrics?.retryQuote}
        className="text-primary-700 underline">重试</button>}
    </div>}
  </Field>;
}

function MarketDetails({ metrics }: { metrics: Metrics }) {
  const { market, loadMarket } = metrics;
  const data = market?.data;
  const keepa = data?.keepa;
  const sprite = data?.sellersprite;
  const loading = !!market && !market.data && !market.error;
  const configurable = data?.keepa_status === "unconfigured" || data?.sellersprite_status === "unconfigured";
  const unavailable = data?.keepa_status === "unavailable" || data?.sellersprite_status === "unavailable";
  const empty = (provider?: string) => loading ? "查询中…" : !market ? "待查询" : market.error || provider === "unavailable"
    ? "查询失败，可重试" : provider === "unconfigured" ? "未配置数据源" : "已查询，暂无记录";
  const dateStatus = data?.keepa_status === "unconfigured" ? data.sellersprite_status
    : data?.keepa_status === "unavailable" && data.sellersprite_status === "available" ? "available" : data?.keepa_status;
  const date = keepa?.listed_on || sprite?.listed_on || keepa?.tracked_on;
  const dateLabel = keepa?.listed_on ? "首次上架日期" : sprite?.listed_on ? "上架日期参考"
    : keepa?.tracked_on ? "最早跟踪记录" : "首次上架日期";

  return <div className="mt-3 text-xs">
    <dl className="divide-y divide-slate-100">
      <Field label={dateLabel}>{date ? <><time dateTime={date}>{date}</time>
        <span className="text-slate-500"> · {keepa?.listed_on || !sprite?.listed_on ? "Keepa" : "卖家精灵"}</span></> : empty(dateStatus)}</Field>
      <Field label="星级／评分数">{sprite && (sprite.rating != null || sprite.rating_count != null)
        ? <>{[sprite.rating != null && `${sprite.rating.toFixed(1)} 星`,
          sprite.rating_count != null && `${integer.format(sprite.rating_count)} 个评分`].filter(Boolean).join(" · ")}
          <span className="text-slate-500"> · 商品页汇总 · 卖家精灵</span></> : empty(data?.sellersprite_status)}</Field>
      <Field label="预估月销售额">{sprite?.revenue_usd != null ? <>
        <span className="font-semibold tabular-nums">{dollars.format(sprite.revenue_usd)}</span>
        <span className="text-slate-500"> · {sprite.revenue_month} · {sprite.revenue_scope === "parent" ? "父体" : "所选 ASIN"} · 卖家精灵估算</span>
      </> : data?.sellersprite_status === "partial" ? "销量趋势暂不可用"
        : sprite?.revenue_month ? `${sprite.revenue_month} 暂无估算` : empty(data?.sellersprite_status)}</Field>
    </dl>
    {keepa?.weeks.length ? <details className="mt-2 rounded-md border border-slate-200 px-2.5 py-2">
      <summary className="cursor-pointer font-medium text-primary-700">近 90 天价格与 BSR</summary>
      <p className="my-2 text-slate-600">Keepa · 每周最后一条记录{keepa.rank_category && ` · BSR 类目 ${keepa.rank_category}`}</p>
      <table className="w-full text-left tabular-nums">
        <thead><tr><th scope="col">周起始</th><th scope="col">新品最低价</th><th scope="col">BSR</th></tr></thead>
        <tbody className="divide-y divide-slate-100">
          {keepa.weeks.map(point => <tr key={point.week}>
            <th className="py-1.5 font-normal" scope="row">{point.week}</th>
            <td>{point.price_usd == null ? "—" : dollars.format(point.price_usd)}</td>
            <td>{point.rank == null ? "—" : `#${integer.format(point.rank)}`}</td>
          </tr>)}
        </tbody>
      </table>
    </details> : keepa && <p className="my-2 text-slate-500">Keepa 暂无近 90 天价格与 BSR 记录</p>}
    <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1">
      <button type="button" onClick={loadMarket} disabled={loading}
        className="text-primary-700 underline disabled:text-slate-500">
        {loading ? "正在查询补充数据…" : market ? "重新查询补充数据" : "查询上架、销售与趋势"}
      </button>
      {configurable && <a href="/settings" className="text-primary-700 underline">
        配置 {[data.keepa_status === "unconfigured" && "Keepa",
          data.sellersprite_status === "unconfigured" && "卖家精灵"].filter(Boolean).join("／")}
      </a>}
    </div>
    {(market?.error || unavailable || data?.sellersprite_status === "partial") && <p role="status" className="mt-1 text-slate-600">
      {market?.error || [
        data?.keepa_status === "unavailable" && "Keepa 暂不可用",
        data?.sellersprite_status === "unavailable" && "卖家精灵暂不可用",
        data?.sellersprite_status === "partial" && "卖家精灵已返回商品资料，销量趋势暂不可用",
      ].filter(Boolean).join(" · ")}
    </p>}
  </div>;
}

export default function CatalogPreview({ row, observedAt, selected, onSelect, onReviews, metrics }: {
  row: ResultRow; observedAt: string; selected: boolean; onSelect: () => void; onReviews?: () => void;
  metrics?: Metrics;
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
      <Quote metrics={metrics} quantity={row.item_count} />
      <Field label="类目畅销排名">{ranks.length ? <ul className="space-y-0.5">
        {ranks.map(rank => <li key={rank}>{rank}</li>)}
      </ul> : "目录未提供"}</Field>
      <Field label="套装件数">
        {catalogQuantity(row) || "目录未提供"}{row.package_quantity && !row.item_count ? " · 内含件数未提供" : ""}
      </Field>
    </dl>
    {metrics && <MarketDetails metrics={metrics} />}
    <dl className="mt-3 divide-y divide-slate-100 border-y border-slate-100 text-xs">
      {[["品牌", row.brand && bilingualCatalogValue(row.brand, true)], ["类目", classification && bilingualCatalogValue(classification)],
        ["商品类型", row.product_type && bilingualCatalogValue(row.product_type)], ["商品规格", format("item")], ["包装规格", format("package")],
        ["变体", row.variation_role === "parent" ? "父体" : row.variation_role === "child" ? "子体" : null],
      ].map(([label, value]) => <Field key={label} label={label}>{value || "目录未提供"}</Field>)}
    </dl>
    <p className="mt-2 break-words text-xs text-slate-500">目录观察 {time ? utcTime(time) : "时间未提供"}</p>
    {row.source_evidence_id && <details className="mt-1 break-all text-xs text-slate-500"><summary className="cursor-pointer">目录证据</summary>{row.source_evidence_id}</details>}
    <div className="mt-3 flex flex-wrap gap-2">
      <button type="button" className={selected ? "btn-light" : "btn-dark"} onClick={onSelect}>{selected ? "取消选入" : "选入机会"}</button>
      {onReviews && <button type="button" className="btn-light" onClick={onReviews}>看官方评论</button>}
    </div>
  </section>;
}
