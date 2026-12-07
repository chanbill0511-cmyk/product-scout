import SearchEvidence, { type SearchEvidenceRow } from "@/components/research/SearchEvidence";
import Link from "next/link";

export type ConceptEconomicsData = {
  state: "current" | "historical";
  opportunity_id?: string;
  version?: number;
  target_price_usd?: number | null;
  sales_unit?: { label: string; units_per_sale: number };
  search_page_observations?: SearchEvidenceRow[];
  prices?: { asin: string; state: string; price_min_usd?: number; price_max_usd?: number; snapshot_id?: string; observed_at?: string }[];
  fee_reference?: { amount_usd: number; asin: string; snapshot_id: string; selling_price_usd: number; fulfillment: string; historical: boolean; observed_at?: string } | null;
  quote?: { quote_id: string; quoted_price: number; quote_currency: string; supplier_name: string; moq: number; quantity_min?: number; quantity_max?: number; historical: boolean };
  scenario?: { state: string; purchase_limit_usd?: number | null; target_margin_unreachable?: boolean; quote_cost_usd?: number | null; quote_over_limit?: boolean | null; pessimistic_margin_pct?: number | null; capital_required_usd?: number | null };
  reference_scenario?: { purchase_limit_usd: number | null; net_profit_per_unit_usd: number };
};

const formatUSD = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const usd = (value?: number | null) => value == null ? "待核对" : formatUSD.format(value);

export default function ConceptEconomics({ data, onProfit }: { data: ConceptEconomicsData; onProfit: () => void }) {
  if (data.state === "historical") return <p className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-950">候选的规格、售价或来源范围已变化。原方案对照保留在来源记录中。</p>;
  const { fee_reference: fee, quote, scenario, reference_scenario: reference } = data;
  const priceRows = (data.prices || []).filter((item) => item.price_min_usd != null);
  const original = (snapshot: string) => `/opportunities/${encodeURIComponent(data.opportunity_id || "")}?workspace=references&anchor=opportunity-research&decision_research=${encodeURIComponent(snapshot)}`;
  const limit = scenario?.target_margin_unreachable ? "当前假设下达不到" : usd(scenario?.purchase_limit_usd);
  return <section id="concept-economics" tabIndex={-1} className="rounded-xl border border-slate-200 bg-white p-4" aria-labelledby="concept-economics-title">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div><h2 id="concept-economics-title" className="font-semibold">当前方案与报价</h2><p className="text-xs text-slate-600">方案版本 {data.version ?? "未知"} · {data.sales_unit?.label || "销售单位未知"}（{data.sales_unit?.units_per_sale ?? "未知"}件）</p></div>
      <button type="button" onClick={onProfit} className="text-sm text-blue-700 underline">核对利润与首单预算</button>
    </div>
    <dl className="mt-3 grid gap-3 text-sm sm:grid-cols-3">
      <div><dt className="text-slate-600">目标售价</dt><dd className="font-medium">{usd(data.target_price_usd)}</dd></div>
      <div><dt className="text-slate-600">1688 报价 / 销售单位</dt><dd className="font-medium">{quote ? `${quote.quote_currency} ${quote.quoted_price}` : "待确认"}</dd>{quote && <dd className="text-xs text-slate-600">有效起订 {quote.moq} · 档位 {quote.quantity_min ?? "未记"}–{quote.quantity_max ?? "未记"}{quote.historical ? " · 报价待更新" : ""}</dd>}</div>
      <div><dt className="text-slate-600">10% 目标利润率采购上限</dt><dd className="font-medium">{limit}</dd>{scenario?.quote_over_limit != null && <dd className={scenario.quote_over_limit ? "text-xs font-medium text-amber-800" : "text-xs text-slate-600"}>折算 {usd(scenario.quote_cost_usd)} · {scenario.quote_over_limit ? "报价高于上限" : "报价在上限内"}</dd>}</div>
    </dl>
    <p className="mt-2 text-xs text-slate-600">{scenario?.state === "current" ? `悲观情景利润率 ${scenario.pessimistic_margin_pct == null ? "待定" : `${scenario.pessimistic_margin_pct}%`} · 首单资金 ${usd(scenario.capital_required_usd)}` : "采购上限随当前售价、报价、汇率和费用假设计算。请到利润区填写或复算。"}</p>
    <details className="mt-3 border-t border-slate-200 pt-2 text-sm">
      <summary className="cursor-pointer font-medium text-blue-700">查看方案转入时的市场和费用依据</summary>
      <p className="mt-2 text-xs text-slate-600">价格来自已核对规格与件数的直接竞品，按商品页面计且不含运费。</p>
      <SearchEvidence rows={data.search_page_observations}/>
      {priceRows.length ? <ul className="mt-1 space-y-1 text-xs">{priceRows.map((item) => <li key={item.asin}>{item.asin} · {usd(item.price_min_usd)}{item.price_min_usd !== item.price_max_usd ? `–${usd(item.price_max_usd)}` : ""}{item.state === "historical" ? " · 历史报价" : ""} · {item.observed_at ? new Date(item.observed_at).toLocaleString("zh-CN") : "时间待核对"}{item.snapshot_id && <> · <Link className="text-blue-700 underline" href={original(item.snapshot_id)}>查看出处</Link></>}</li>)}</ul> : <p className="mt-1 text-xs text-slate-600">暂无该方案已核对的竞品报价。</p>}
      {fee && <div className="mt-3 text-xs">
        <p>参考 ASIN {fee.asin} · 售价 {usd(fee.selling_price_usd)} · {fee.fulfillment} · 买家运费 $0 · 估算 {usd(fee.amount_usd)}{fee.historical ? " · 历史估算" : ""} · <Link className="text-blue-700 underline" href={original(fee.snapshot_id)}>查看出处</Link></p>
        {reference && <p className="mt-1 text-slate-600">用参考佣金和配送费替换本次对应费用后，单销售单位利润 {usd(reference.net_profit_per_unit_usd)}，采购上限 {reference.purchase_limit_usd == null ? "当前假设下达不到" : usd(reference.purchase_limit_usd)}。此情景仅供对照。</p>}
      </div>}
    </details>
  </section>;
}
