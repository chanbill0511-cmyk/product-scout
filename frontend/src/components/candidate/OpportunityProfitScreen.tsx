"use client";

import SearchEvidence, { type SearchEvidenceRow } from "@/components/research/SearchEvidence";
import { useRef, useState, type FormEvent } from "react";
import { apiRequest } from "@/lib/api";
import { opportunityError } from "@/lib/useDiscoveryJob";
import type { referencePackage } from "@/lib/multiKeywordScreen";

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
  supplier_moq?: number; quote_basis?: string; duty_rate?: number;
  fba_estimate?: {amount:number; reference:string} | null;
  result: {
    inputs_snapshot: {selling_price:number;product_cost:number;shipping_cost:number;weight_lb:number;size_tier:string;order_units:number;ad_spend_ratio:number};
    stress_test: {max_purchase_cost_at_10pct_margin:number|null; max_landed_cost_at_10pct_margin?:number|null; landed_cost_per_unit?:number; sensitivity_ranking?: {scenario:string}[]};
    first_order: {capital_required:number};
    fees?: {fba_fee?: number};
  };
  benchmark?: {search_page_observations?:SearchEvidenceRow[];prices: {asin:string;price_min_usd:number}[];fee_reference?:{amount_usd:number;asin:string;expires_at?:string} | null};
};

export type Threshold = {
  at: string; selling_price: number; fba_fee: number; limit: number | null; fee_verification: string;
  package: string; weight_lb: number; size_tier: string; units: number; advertising_rate: number;
  fee_version: string; missing: string[]; duty_rate?: number | null;
  fee_estimate?: {amount: number; reference: string} | null; stale?: boolean;
};

export function ThresholdLine({ value }: { value: Pick<Threshold, "limit" | "stale"> }) {
  return value.stale ? <span className="text-amber-800">成本上限待更新</span> :
    <span className="text-slate-700">10% 净利到岸上限 · {value.limit == null ? "当前假设下不可达" : `${usd.format(value.limit)}/套`}</span>;
}

export function ThresholdDetails({ value }: { value: Threshold }) {
  return <p className="mt-1 text-xs text-slate-600">
    {new Date(value.at).toLocaleString("zh-CN")} · 包装 {value.package} · {value.weight_lb} lb · 费率 {value.fee_version}
    {value.fee_estimate && ` · 配送费依据 ${value.fee_estimate.reference}`}
    {!!value.missing.length && ` · 待核对 ${value.missing.join("、")}`}
  </p>;
}

export default function OpportunityProfitScreen({ screen, summary, threshold, versionId, target, referencePrice, referencePack, opportunityId, fulfillment, busy, onSave, onSaveThreshold }: {
  screen?: Screen; summary?: ScreenSummary | null; threshold?: Threshold; versionId?: string; target?: number; fulfillment: string; busy: boolean;
  opportunityId?: string; referencePrice?: number; referencePack?: ReturnType<typeof referencePackage>;
  onSave: (body: Record<string, unknown>) => Promise<unknown>;
  onSaveThreshold: (body: Record<string, unknown>) => Promise<unknown>;
}) {
  const inputs = screen?.result.inputs_snapshot;
  const stress = screen?.result.stress_test;
  const prices = screen?.benchmark?.prices || [];
  const proxy = screen?.benchmark?.fee_reference;
  const [preview, setPreview] = useState<Threshold>();
  const [calculating, setCalculating] = useState(false);
  const [error, setError] = useState("");
  const formVersion = useRef(0);
  const baseline = threshold?.stale ? undefined : threshold;

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    const optionalNumber = (name: string) => values.get(name) === "" ? null : Number(values.get(name));
    const common = {
      concept_version_id: versionId || null, package: values.get("package"), size_tier: values.get("size_tier"),
      selling_price: Number(values.get("selling_price")), weight_lb: Number(values.get("weight_lb")),
      units: Number(values.get("units")), advertising_rate: Number(values.get("advertising")) / 100,
      fba_estimate: optionalNumber("fba_estimate"), fba_reference: values.get("fba_reference") || null,
      supplier_moq: optionalNumber("moq"), quote_basis: values.get("quote_basis") || null,
      duty_rate: values.get("duty_rate") === "" ? null : Number(values.get("duty_rate")) / 100,
    };
    const submitter = (event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null;
    setError("");
    if (common.fba_estimate != null && !String(common.fba_reference || "").trim()) {
      setError("填写预计 FBA 配送费时，请同时填写费用依据。");
      return;
    }
    if (submitter?.value === "save_threshold") {
      if (await onSaveThreshold(common)) setPreview(undefined);
      return;
    }
    if (submitter?.value === "threshold" && opportunityId) {
      const version = formVersion.current;
      setCalculating(true);
      try {
        const result = await apiRequest<Threshold>(`/api/v1/opportunities/${encodeURIComponent(opportunityId)}/profit-screen/threshold`,
          { method: "POST", body: JSON.stringify(common) });
        if (version === formVersion.current) setPreview(result);
      } catch (failure) {
        if (version === formVersion.current) setError(opportunityError(failure, "暂时无法计算成本上限，请检查售价、包装及费用资料。"));
      } finally { setCalculating(false); }
      return;
    }
    const purchase = optionalNumber("purchase"), shipping = optionalNumber("shipping");
    if (purchase == null || shipping == null) { setError("保存利润试算前，请补齐单套采购和单套头程报价。"); return; }
    if (common.supplier_moq != null && common.units < common.supplier_moq) { setError("首单套数不能低于供应商 MOQ。"); return; }
    if (await onSave({...common, purchase, shipping})) setPreview(undefined);
  }
  return <details className="mt-3 rounded-lg border border-slate-200 px-4 py-3">
    <summary className="cursor-pointer text-sm font-medium">利润早筛 <span className="ml-2 font-normal">
      {threshold && (!summary || summary.stale) ? <ThresholdLine value={threshold} /> : <ScreenLine summary={summary} />}
    </span></summary>
    <p className="mt-2 text-xs text-slate-600">美国站 FBA 研究试算。默认使用历史参考费率，可输入按本方案包装估出的配送费。采购、头程均按完整销售单位填写，金额为 USD。</p>
    {referencePrice != null && <p className="mt-1 text-xs text-slate-600">Amazon 原页普通价 {usd.format(referencePrice)} · 人工页面观测</p>}
    {referencePack && <p className="mt-1 text-xs text-slate-600">已提供参照包装 {referencePack.label}，用实际供货包装复核后再归档。</p>}
    {fulfillment === "FBM" ? <p className="mt-3 text-sm text-slate-600">当前方案为 FBM，可在成本工具中核对自配送费用。</p> :
      <form onSubmit={save} onChange={() => { formVersion.current++; setPreview(undefined); setError(""); }} className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <label className="text-xs">目标售价<input className="field mt-1" name="selling_price" type="number" step=".01" min=".01" required defaultValue={inputs?.selling_price ?? baseline?.selling_price ?? target ?? referencePrice} /></label>
        <label className="text-xs">单套采购<input className="field mt-1" name="purchase" type="number" step=".01" min="0" defaultValue={inputs?.product_cost} placeholder="待补报价" /></label>
        <label className="text-xs">单套头程<input className="field mt-1" name="shipping" type="number" step=".01" min="0" defaultValue={inputs?.shipping_cost} placeholder="待补报价" /></label>
        <label className="text-xs">预估计费重量（磅）<input className="field mt-1" name="weight_lb" type="number" step=".01" min=".01" required defaultValue={inputs?.weight_lb ?? baseline?.weight_lb ?? referencePack?.weight} /></label>
        <label className="text-xs">包装尺寸／规格<input className="field mt-1" name="package" maxLength={200} required defaultValue={screen?.package ?? baseline?.package ?? referencePack?.label} placeholder="例如 30 × 16 × 4 cm，单套" /></label>
        <label className="text-xs">预计 FBA 尺寸档<select className="field mt-1" name="size_tier" defaultValue={inputs?.size_tier || baseline?.size_tier || (referencePack?.tier === "unknown" ? undefined : referencePack?.tier) || "standard_large"}><option value="standard_small">小号标准</option><option value="standard_large">大号标准</option><option value="oversize">超尺寸</option></select></label>
        <label className="text-xs">首单套数<input className="field mt-1" name="units" type="number" min="1" required defaultValue={inputs?.order_units ?? baseline?.units ?? 50} /></label>
        <label className="text-xs">广告占比（%）<input className="field mt-1" name="advertising" type="number" step=".1" min="0" max="100" required defaultValue={Math.round((inputs?.ad_spend_ratio ?? baseline?.advertising_rate ?? 0.18) * 1000) / 10} /></label>
        <label className="text-xs">预计 FBA 配送费（选填）<input className="field mt-1" name="fba_estimate" type="number" step=".01" min="0" defaultValue={screen?.fba_estimate?.amount ?? baseline?.fee_estimate?.amount} /></label>
        <label className="text-xs sm:col-span-2">配送费估算依据<input className="field mt-1" name="fba_reference" maxLength={300} defaultValue={screen?.fba_estimate?.reference ?? baseline?.fee_estimate?.reference} placeholder="填写配送费时必填" /></label>
        <label className="text-xs">供应商 MOQ（套）<input className="field mt-1" name="moq" type="number" min="1" max="100000" defaultValue={screen?.supplier_moq} /></label>
        <label className="text-xs">关税估算（%）<input className="field mt-1" name="duty_rate" type="number" min="0" max="100" step=".1" defaultValue={screen?.duty_rate != null ? screen.duty_rate * 100 : baseline?.duty_rate != null ? baseline.duty_rate * 100 : undefined} placeholder="待核对" /></label>
        <label className="text-xs sm:col-span-2">手工报价依据<input className="field mt-1" name="quote_basis" maxLength={500} defaultValue={screen?.quote_basis} placeholder="例如供应商、报价日期和数量档" /></label>
        <div className="flex flex-wrap gap-2 sm:col-span-2">
          <button className="btn-dark" type="submit" value="save" disabled={busy || calculating}>试算并保存</button>
          {opportunityId && <button className="btn-light" type="submit" value="threshold" disabled={busy || calculating}>{calculating ? "计算中…" : "先算成本上限"}</button>}
          {preview && <button className="btn-light" type="submit" value="save_threshold" disabled={busy || calculating}>保存成本上限</button>}
        </div>
        <p className="text-xs text-slate-600 sm:col-span-2">采购和头程报价可等供应商回复。填写据实取得的报价后再保存利润试算。</p>
      </form>}
    {error && <p role="alert" className="mt-2 text-sm text-red-700">{error}</p>}
    {preview && <div role="status" className="mt-3 rounded-lg bg-slate-50 p-3 text-sm">
      售价 {usd.format(preview.selling_price)} · 预估 FBA 配送 {usd.format(preview.fba_fee)} · 10% 净利到岸上限 {preview.limit == null ? "当前假设下不可达" : `${usd.format(preview.limit)}/套`}
      <p className="mt-1 text-xs text-slate-600">{preview.fee_verification === "packaging_estimate" ? "采用填写的包装配送费" : "采用工具内历史参考费率"} · 核对采购、头程、税费和入库杂费后再判断打样。</p>
    </div>}
    {threshold && <div className="mt-3 rounded-lg bg-slate-50 p-3 text-sm">
      <p className="font-medium">{threshold.stale ? "已保存的成本上限 · 待更新" : "已保存的成本上限"}
        {" · "}{threshold.limit == null ? "当前假设下不可达" : `${usd.format(threshold.limit)}/套`}</p>
      <p className="text-xs text-slate-600">目标售价 {usd.format(threshold.selling_price)} · 预估 FBA 配送 {usd.format(threshold.fba_fee)}</p>
      <ThresholdDetails value={threshold} />
    </div>}
    {screen && <div className="mt-3 space-y-1 border-t border-slate-200 pt-3 text-sm">
      <p>售价 {inputs ? usd.format(inputs.selling_price) : "待核对"} · FBA 配送 {screen.result.fees?.fba_fee == null ? "待核对" : usd.format(screen.result.fees.fba_fee)} · 10% 净利到岸上限 {stress?.max_landed_cost_at_10pct_margin == null ? "待更新或当前组合不可达" : `${usd.format(stress.max_landed_cost_at_10pct_margin)}/套`}</p>
      {stress?.landed_cost_per_unit != null && <p className="text-xs text-slate-600">按所填费用估算到岸 {usd.format(stress.landed_cost_per_unit)}/套{screen.supplier_moq ? ` · MOQ ${screen.supplier_moq} 套` : ""}{screen.duty_rate == null ? " · 关税待核对" : ""}</p>}
      <p>首单资金 ${screen.result.first_order.capital_required.toFixed(2)} · 10% 利润率下采购与头程上限 {stress?.max_purchase_cost_at_10pct_margin == null || !inputs ? "当前组合不可达" : `$${(stress.max_purchase_cost_at_10pct_margin + inputs.shipping_cost).toFixed(2)}/套`}</p>
      {!!stress?.sensitivity_ranking?.length && <p className="text-xs text-slate-600">主要敏感项 {stress.sensitivity_ranking.slice(0, 2).map(item => item.scenario).join(" · ")}</p>}
      {screen.fba_estimate && <p className="text-xs text-slate-600">方案包装配送费估算 ${screen.fba_estimate.amount.toFixed(2)} · {screen.fba_estimate.reference}</p>}
      <SearchEvidence rows={screen.benchmark?.search_page_observations}/>
      {!!prices.length && <p className="text-xs text-slate-600">已核对可比样本 {prices.length} · {prices.map(row => `${row.asin} $${row.price_min_usd.toFixed(2)}`).join(" · ")}</p>}
      {proxy && <p className="text-xs text-slate-600">竞品 {proxy.asin} 官方费用估算 ${proxy.amount_usd.toFixed(2)} · 供对照</p>}
    </div>}
  </details>;
}
