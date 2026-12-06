"use client";

import { useState } from "react";
import type { CandidateWrite } from "@/lib/candidateWrite";

type Check = {
  asin: string;
  selling_price: number;
  total_usd: number;
  estimated_at: string;
  request_id?: string;
  components?: { referral_fee: number; fba_fee: number };
  adjusted_profit_usd?: number;
  increase_usd?: number;
  original_pair_usd?: number;
};

const usd = (n: number) => n.toLocaleString("en-US", { style: "currency", currency: "USD" });

export function PlatformFeeCheck({ write, asin, price, disabled }: {
  write: CandidateWrite; asin?: string; price?: number; disabled: boolean;
}) {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Check>();
  const [error, setError] = useState("");
  if (!asin || !price) return null;

  async function check() {
    setBusy(true);
    setResult(undefined);
    setError("");
    try {
      setResult(await write<Check>("/platform-fee-check", { method: "POST" }));
    } catch (e) {
      setError(e instanceof Error ? e.message : "费用查询失败，请稍后重试。");
    } finally {
      setBusy(false);
    }
  }

  return <section className="rounded-xl border border-slate-200 bg-white p-5 text-sm">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div><h3 className="font-semibold">Amazon 美国站费用对照</h3>
        <p className="mt-1 text-slate-600">参考 {asin} · 已保存售价 {usd(price)} · FBA · 买家运费 $0</p></div>
      <button type="button" className="btn-dark disabled:opacity-50" disabled={busy || disabled} onClick={check}>
        {busy ? "正在查询…" : "查询官方费用估算"}
      </button>
    </div>
    <p className="mt-2 text-xs text-slate-600">仅向 Amazon 提交参考 ASIN、售价及配送条件。结果用于压力测试，不覆盖成本、评分或采购依据。实际包装不同会影响费用。</p>
    <div aria-live="polite">
      {error && <p role="alert" className="mt-3 text-amber-800">{error}</p>}
      {result && <div className="mt-4 border-t pt-3 tabular-nums">
        <p className="font-semibold">官方估算合计 {usd(result.total_usd)}</p>
        {result.components && result.adjusted_profit_usd != null && result.increase_usd != null && result.original_pair_usd != null
          ? <><p className="mt-1">佣金 {usd(result.components.referral_fee)} + 配送费 {usd(result.components.fba_fee)}，原试算两项合计 {usd(result.original_pair_usd)}，费用变化 {usd(result.increase_usd)}。</p>
            <p className={result.adjusted_profit_usd < 0 ? "font-semibold text-rose-800" : "font-semibold"}>其他费用不变，对照单件净利润 {usd(result.adjusted_profit_usd)}</p></>
          : <p>明细无法与原试算逐项对齐，仅展示总额。</p>}
        <p className="mt-2 break-all text-xs text-slate-500">估算时间 {new Date(result.estimated_at).toLocaleString()} · 请求编号 {result.request_id || "未返回"}</p>
      </div>}
    </div>
  </section>;
}
