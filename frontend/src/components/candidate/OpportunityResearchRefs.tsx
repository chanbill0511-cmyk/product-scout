"use client";

import { useState } from "react";
import { formatOfficialFeeSummary, formatOfficialPricingSummary } from "@/lib/officialPricingSummary";

type Props = {
  status: "idle" | "loading" | "ready" | "error";
  refs: any[];
  missingSnapshotIds: string[];
  hydratedLegacy: boolean;
  error?: string;
  onRetry: () => void;
};

const statusLabels: Record<string, string> = {
  available: "已取得",
  complete: "已完成",
  partial: "部分取得",
  empty: "响应为空",
  unavailable: "未取得",
  failed: "请求失败",
  forbidden: "访问受限",
  blocked: "已阻止",
  not_attempted: "尚未尝试",
};
const operationLabels: Record<string, string> = {
  pricing: "Amazon 价格参考",
  fees: "平台费用估算",
  restrictions: "上架限制查询",
};
function restrictionLines(payload: any, targetAsin: string): string[] {
  const restrictions = payload?.restrictions;
  if (!Array.isArray(restrictions)) return [];
  if (restrictions.length === 0) return [`${targetAsin} · 本次响应未列出限制；这不代表其他合规要求已满足。`];
  return restrictions.flatMap((item: any) => (item?.reasons || []).map((reason: any) => {
    const code = reason?.reasonCode || reason?.code;
    const label = code === "APPROVAL_REQUIRED" ? "需要审批" : code || "限制原因未提供";
    return `${targetAsin} · ${label}${reason?.message ? ` · ${reason.message}` : ""}`;
  }));
}

export default function OpportunityResearchRefs({ status, refs, missingSnapshotIds, hydratedLegacy, error, onRetry }: Props) {
  return <section className="rounded-2xl border border-slate-200 bg-white p-5" aria-label="机会来源官方研究引用">
    <div>
      <h2 className="text-lg font-semibold">Amazon 官方研究引用</h2>
      <p className="mt-1 text-sm text-slate-500">只读研究情景，供核对参考；不作为本商品的确认成本或风险放行结论。</p>
    </div>
    {status === "loading" && <p role="status" className="mt-3 text-sm text-slate-500">正在读取来源机会的官方研究引用…</p>}
    {status === "error" && <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900"><p role="alert">{error || "研究引用读取失败；不能据此判断没有费用或限制记录。"}</p><button type="button" className="mt-2 underline" onClick={onRetry}>重试读取</button></div>}
    {status === "ready" && <>
      {hydratedLegacy && <p className="mt-3 text-xs text-blue-800">此候选引用由原转换时冻结的研究快照只读还原；没有修改候选。</p>}
      {missingSnapshotIds.length > 0 && <div role="status" className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">原始研究快照缺失，以下引用未能还原：{missingSnapshotIds.join("、")}</div>}
      {refs.length === 0 && missingSnapshotIds.length === 0 ? <p className="mt-3 rounded-lg border border-dashed border-slate-300 p-3 text-sm text-slate-500">来源机会没有与所选参考商品关联的价格、费用或上架限制结果；未知不表示零费用或已放行。</p> : null}
      <div className="mt-4 space-y-3">{refs.map((item, index) => {
        const payload = item.payload;
        const priceSummary = item.operation === "pricing" ? formatOfficialPricingSummary(payload, item.asin) : null;
        const scopedSummary = priceSummary || (item.operation === "fees" ? formatOfficialFeeSummary(payload, item.asin) : { lines: restrictionLines(payload, item.asin), unidentified: 0 });
        const lines = scopedSummary.lines;
        const feeSellerIds = "sellers" in scopedSummary ? scopedSummary.sellers || [] : [];
        const inputs = item.inputs || {};
        const feeQuote = (inputs.quotes || []).find((quote: any) => quote.asin === item.asin);
        const account = item.account_scope && typeof item.account_scope === "object" ? `${item.account_scope.seller_id || "卖家身份未知"} · ${item.account_scope.marketplace || "站点未知"}` : item.account_scope || "未知";
        return <article key={`${item.snapshot_id}:${item.component_key}:${index}`} className="rounded-xl border border-slate-200 p-4">
          <div className="flex flex-wrap items-start justify-between gap-2"><h3 className="text-sm font-semibold">{operationLabels[item.operation] || item.operation} · {statusLabels[item.status] || "状态未知"}</h3><span className="text-xs text-slate-500">{item.marketplace || "站点未知"} · {item.asin || "ASIN 未提供"}</span></div>
          <p className="mt-2 text-xs text-slate-600">观察时间：{item.observed_at || "未知"} · 调用账号范围元数据：{account}</p>
          {item.operation === "fees" && <p className="mt-1 text-xs text-slate-600">费用回包卖家标识：{feeSellerIds.length ? feeSellerIds.join("、") : "未提供"} · 仅对应该参考 ASIN 的费用估算；调用账号范围以已归档信息为准</p>}
          {feeQuote && <p className="mt-2 rounded-lg bg-slate-50 p-2 text-xs text-slate-700">费用情景输入：售价 {feeQuote.selling_price ?? "未知"} {feeQuote.currency || "USD"} · 运费 {feeQuote.shipping_price ?? "未知"} {feeQuote.currency || "USD"} · 配送 {feeQuote.fulfillment || "未知"} · 仅适用该 ASIN 情景</p>}
          {item.operation === "pricing" && <p className="mt-2 text-xs text-slate-600">价格和报价仅适用于该参考 ASIN 与所示观察条件，不代表本方案售价或销量。</p>}
          {item.operation === "restrictions" && <p className="mt-2 text-xs text-slate-600">限制信息仅适用于所示卖家、站点和参考 ASIN，不代表本方案已经受限或获准。</p>}
          {lines.length > 0 ? <ul className="mt-2 space-y-1 text-xs text-slate-700">{lines.map((line, lineIndex) => <li key={lineIndex}>{line}</li>)}</ul> : <p className="mt-2 text-xs text-slate-500">原始响应中没有可识别为该 ASIN 的明细；未据此显示金额。请核对完整原件。</p>}
          {scopedSummary.unidentified > 0 && <p className="mt-2 rounded-lg bg-amber-50 p-2 text-xs text-amber-900">有 {scopedSummary.unidentified} 条响应未标明 ASIN，未推断适用对象；请在原件中核对。</p>}
          {priceSummary?.warnings?.map((warning, warningIndex) => <p key={warningIndex} className="mt-2 rounded-lg bg-amber-50 p-2 text-xs text-amber-900">{warning}</p>)}
          {item.limitations?.length > 0 && <ul className="mt-2 space-y-1 text-xs text-amber-800">{item.limitations.map((limitation: string, limitationIndex: number) => <li key={limitationIndex}>{limitation}</li>)}</ul>}
          <RawPayloadDetails payload={payload} snapshotId={item.snapshot_id} componentKey={item.component_key} sourceEvidenceId={item.source_evidence_id} payloadHash={item.payload_hash} />
        </article>;
      })}</div>
    </>}
  </section>;
}

function RawPayloadDetails({ payload, snapshotId, componentKey, sourceEvidenceId, payloadHash }: { payload: unknown; snapshotId: string; componentKey: string; sourceEvidenceId?: string; payloadHash?: string }) {
  const [open, setOpen] = useState(false);
  return <details className="mt-3 border-t border-slate-100 pt-2 text-xs" onToggle={(event) => setOpen(event.currentTarget.open)}>
    <summary className="cursor-pointer text-blue-700">研究原始回包与来源摘要</summary>
    {open && <><p className="mt-2 break-all text-slate-500">快照 {snapshotId} · 组件 {componentKey} · 证据 {sourceEvidenceId || "未提供"} · 哈希 {payloadHash || "未提供"}</p><pre className="mt-2 max-h-72 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-slate-50 p-3">{JSON.stringify(payload ?? null, null, 2)}</pre></>}
  </details>;
}
