"use client";

import type { FormEvent } from "react";

export type ScreenSummary = { base: number; pessimistic: number; stale?: boolean };
const usd = new Intl.NumberFormat("en-US", {style: "currency", currency: "USD"});
export function ScreenLine({ summary, estimate = true }: { summary?: ScreenSummary | null; estimate?: boolean }) {
  if (!summary) return <span className="text-slate-600">待做利润试算</span>;
  if (summary.stale) return <span className="text-amber-800">利润试算待更新</span>;
  const label = summary.base < 0 ? "基准亏损" : summary.pessimistic <= 0 ? "悲观情景无利润" : "可继续核验";
  return <span className={summary.base < 0 || summary.pessimistic <= 0 ? "text-amber-800" : "text-primary-700"}>
    {estimate ? "试算 · " : ""}{label} · 基准 {usd.format(summary.base)} · 悲观 {usd.format(summary.pessimistic)}
  </span>;
}

type Screen = {
  package: string;
  fba_estimate?: {amount:number; reference:string} | null;
  result: {
    inputs_snapshot: {selling_price:number;product_cost:number;shipping_cost:number;weight_lb:number;size_tier:string;order_units:number;ad_spend_ratio:number};
    stress_test: {max_purchase_cost_at_10pct_margin:number|null; sensitivity_ranking?: {scenario:string}[]};
    first_order: {capital_required:number};
  };
  benchmark?: {prices: {asin:string;price_min_usd:number}[];fee_reference?:{amount_usd:number;asin:string;expires_at?:string} | null};
};

export default function OpportunityProfitScreen({ screen, summary, versionId, target, fulfillment, busy, onSave }: {
  screen?: Screen; summary?: ScreenSummary | null; versionId?: string; target?: number; fulfillment: string; busy: boolean;
  onSave: (body: Record<string, unknown>) => Promise<unknown>;
}) {
  const inputs = screen?.result.inputs_snapshot;
  const stress = screen?.result.stress_test;
  const prices = screen?.benchmark?.prices || [];
  const proxy = screen?.benchmark?.fee_reference;
  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    const estimate = values.get("fba_estimate");
    void onSave({
      concept_version_id: versionId || null, package: values.get("package"), size_tier: values.get("size_tier"),
      selling_price: Number(values.get("selling_price")), purchase: Number(values.get("purchase")),
      shipping: Number(values.get("shipping")), weight_lb: Number(values.get("weight_lb")),
      units: Number(values.get("units")), advertising_rate: Number(values.get("advertising")) / 100,
      fba_estimate: estimate ? Number(estimate) : null, fba_reference: values.get("fba_reference") || null,
    });
  }
  return <details className="mt-3 rounded-lg border border-slate-200 px-4 py-3">
    <summary className="cursor-pointer text-sm font-medium">利润早筛 <span className="ml-2 font-normal"><ScreenLine summary={summary} /></span></summary>
    <p className="mt-2 text-xs text-slate-600">美国站 FBA 研究试算。默认使用历史参考费率，可输入按本方案包装估出的配送费。采购、头程均按完整销售单位填写，金额为 USD。</p>
    {fulfillment === "FBM" ? <p className="mt-3 text-sm text-slate-600">当前方案为 FBM，可在成本工具中核对自配送费用。</p> :
      <form onSubmit={save} className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <label className="text-xs">目标售价<input className="field mt-1" name="selling_price" type="number" step=".01" min=".01" required defaultValue={inputs?.selling_price ?? target} /></label>
        <label className="text-xs">单套采购<input className="field mt-1" name="purchase" type="number" step=".01" min="0" required defaultValue={inputs?.product_cost} /></label>
        <label className="text-xs">单套头程<input className="field mt-1" name="shipping" type="number" step=".01" min="0" required defaultValue={inputs?.shipping_cost} /></label>
        <label className="text-xs">包装毛重（磅）<input className="field mt-1" name="weight_lb" type="number" step=".01" min=".01" required defaultValue={inputs?.weight_lb} /></label>
        <label className="text-xs">包装尺寸／规格<input className="field mt-1" name="package" maxLength={200} required defaultValue={screen?.package} placeholder="例如 30 × 16 × 4 cm，单套" /></label>
        <label className="text-xs">预计 FBA 尺寸档<select className="field mt-1" name="size_tier" defaultValue={inputs?.size_tier || "standard_large"}><option value="standard_small">小号标准</option><option value="standard_large">大号标准</option><option value="oversize">超尺寸</option></select></label>
        <label className="text-xs">首单套数<input className="field mt-1" name="units" type="number" min="1" required defaultValue={inputs?.order_units ?? 50} /></label>
        <label className="text-xs">广告占比（%）<input className="field mt-1" name="advertising" type="number" step=".1" min="0" max="100" required defaultValue={inputs ? Math.round(inputs.ad_spend_ratio * 1000) / 10 : 18} /></label>
        <label className="text-xs">预计 FBA 配送费（选填）<input className="field mt-1" name="fba_estimate" type="number" step=".01" min="0" defaultValue={screen?.fba_estimate?.amount} /></label>
        <label className="text-xs sm:col-span-2">配送费估算依据<input className="field mt-1" name="fba_reference" maxLength={300} defaultValue={screen?.fba_estimate?.reference} placeholder="填写配送费时必填" /></label>
        <button className="btn-dark w-fit" type="submit" disabled={busy}>试算并保存</button>
      </form>}
    {screen && <div className="mt-3 space-y-1 border-t border-slate-200 pt-3 text-sm">
      <p>首单资金 ${screen.result.first_order.capital_required.toFixed(2)} · 10% 利润率下采购与头程上限 {stress?.max_purchase_cost_at_10pct_margin == null || !inputs ? "当前组合不可达" : `$${(stress.max_purchase_cost_at_10pct_margin + inputs.shipping_cost).toFixed(2)}/套`}</p>
      {!!stress?.sensitivity_ranking?.length && <p className="text-xs text-slate-600">主要敏感项 {stress.sensitivity_ranking.slice(0, 2).map(item => item.scenario).join(" · ")}</p>}
      {screen.fba_estimate && <p className="text-xs text-slate-600">方案包装配送费估算 ${screen.fba_estimate.amount.toFixed(2)} · {screen.fba_estimate.reference}</p>}
      {!!prices.length && <p className="text-xs text-slate-600">已核对可比样本 {prices.length} · {prices.map(row => `${row.asin} $${row.price_min_usd.toFixed(2)}`).join(" · ")}</p>}
      {proxy && <p className="text-xs text-slate-600">竞品 {proxy.asin} 官方费用估算 ${proxy.amount_usd.toFixed(2)} · 供对照</p>}
    </div>}
  </details>;
}
