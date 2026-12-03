"use client";

import { useRef, useState, type FormEvent } from "react";
import { apiRequest } from "@/lib/api";
import type { PreviewPrice } from "@/lib/catalogPreviewMetrics";
import { jobPath, opportunityError, type ResultRow } from "@/lib/useDiscoveryJob";
import { catalogQuantity, catalogRanks, priceRange } from "./CatalogPreview";

type Panel = "list" | "compare" | "save";
type Prices = Record<string, PreviewPrice>;

function quoteValue(price?: PreviewPrice, quantity?: number | null) {
  if (price?.price_min_usd != null && price.price_max_usd != null) {
    return priceRange(price.price_min_usd / (quantity || 1), price.price_max_usd / (quantity || 1));
  }
  if (price?.state === "parent") return "请选择子体";
  if (price?.state === "no_price") return "无可用报价";
  if (price?.error_code === "HTTP_403") return "暂无报价权限";
  return price ? "报价暂不可用" : "—";
}

export default function DiscoverySelection({ rows, report, jobId, source, hiddenCount, fromOtherBatch,
  identifierOnly, busy, onRemove, onClear, onSave }: {
  rows: ResultRow[]; report?: string; jobId?: string; source: string; hiddenCount: number;
  fromOtherBatch: boolean; identifierOnly?: boolean; busy: boolean;
  onRemove: (asin: string) => void; onClear: () => void;
  onSave: (name: string, background: string) => Promise<string | undefined>;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [panel, setPanel] = useState<Panel>("list");
  const [name, setName] = useState("");
  const [background, setBackground] = useState("");
  const [error, setError] = useState("");
  const [comparison, setComparison] = useState<{ prices?: Prices; error?: string }>({});
  const [saving, setSaving] = useState(false);
  const comparisonRequest = useRef<AbortController | null>(null);
  const count = report ? "已选 1 项报告指标" : `已选 ${rows.length} 件`;
  const canCompare = !!jobId && rows.length >= 2 && rows.length <= 4;

  async function open(next: Panel) {
    setPanel(next);
    setError("");
    if (next === "compare") setComparison({});
    dialog.current?.showModal();
    if (next !== "compare" || !canCompare) return;
    const controller = new AbortController();
    comparisonRequest.current = controller;
    try {
      const prices = await apiRequest<Prices>(`${jobPath}/${jobId}/preview-prices`, {
        method: "POST", body: JSON.stringify({ asins: rows.map(row => row.asin) }), signal: controller.signal,
      });
      if (!controller.signal.aborted) setComparison({ prices });
    } catch (error) {
      if (!controller.signal.aborted) setComparison({ error: opportunityError(error, "报价查询暂不可用，请稍后重试。") });
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving || busy) return;
    setSaving(true);
    setError("");
    try {
      const message = await onSave(name, background);
      if (message) setError(message);
    } finally {
      setSaving(false);
    }
  }

  return <>
    <div className="h-28 sm:h-20" aria-hidden="true" />
    <div className="fixed inset-x-0 bottom-0 z-30 border-t border-slate-200 bg-white">
      <div className="mx-auto flex max-w-[1440px] flex-wrap items-center gap-x-3 gap-y-2 px-4 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-3">
        <p role="status" className="mr-auto flex min-w-0 flex-wrap gap-x-2 text-sm">
          <strong>{count}</strong>
          {fromOtherBatch ? <span className="text-slate-600">上一批已选，保存或清空后可选本批</span>
            : hiddenCount > 0 && <span className="text-slate-600">当前筛选隐藏 {hiddenCount} 件</span>}
        </p>
        <button className="btn-light" type="button" onClick={() => open("list")}>查看已选</button>
        {canCompare && <button className="btn-light" type="button" onClick={() => open("compare")}>对比报价</button>}
        <button className="btn-dark" type="button" disabled={busy} onClick={() => open("save")}>保存为机会</button>
      </div>
    </div>
    <dialog ref={dialog} aria-labelledby="discovery-selection-title"
      className="max-h-[90dvh] w-[min(94vw,54rem)] overflow-y-auto rounded-xl border border-slate-200 bg-white p-0 shadow-xl backdrop:bg-slate-950/35"
      onClose={() => comparisonRequest.current?.abort()}
      onCancel={event => { if (saving) event.preventDefault(); }}>
      <div className="flex items-start justify-between gap-3 border-b border-slate-200 px-4 py-3 sm:px-5">
        <div>
          <h2 id="discovery-selection-title" className="font-semibold">{panel === "compare" ? "新品报价对比" : panel === "save" ? "保存为机会" : "已选清单"}</h2>
          <p className="mt-1 break-words text-xs text-slate-600">{source} · {count}</p>
        </div>
        <button type="button" className="btn-light" disabled={saving} onClick={() => dialog.current?.close()}>关闭</button>
      </div>
      <div className="p-4 sm:p-5">
        {panel === "list" && <>
          {report && <p className="text-sm">{report}</p>}
          {rows.length > 0 && <ul className="divide-y divide-slate-200">
            {rows.map(row => <li key={row.asin} className="flex items-center justify-between gap-3 py-2 text-sm">
              <span className="min-w-0 break-words">{row.title || row.asin} <span className="block text-xs text-slate-600">{row.asin}</span></span>
              <button className="btn-light" type="button" aria-label={`移除 ${row.title || row.asin} · ${row.asin}`} onClick={() => onRemove(row.asin)}>移除</button>
            </li>)}
          </ul>}
          <button className="mt-3 text-sm text-primary-700 underline" type="button" onClick={onClear}>清空已选</button>
          {rows.length > 4 && <p className="mt-2 text-xs text-slate-600">选 2–4 件可查询报价对比。</p>}
        </>}
        {panel === "compare" && (!comparison.prices
          ? <p role="status" className="text-sm">{comparison.error || "正在查询 Amazon 报价…"}</p>
          : <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="已选商品报价对比表">
            <table className="w-full min-w-[36rem] border-collapse text-left text-xs">
              <caption className="mb-3 text-left text-slate-600">美国站新品报价样本，美元，未含运费</caption>
              <thead><tr className="border-b border-slate-200"><th scope="col" className="p-2">商品</th>
                {rows.map(row => <th scope="col" key={row.asin} className="min-w-32 p-2">{row.title || row.asin}
                  <span className="mt-1 block font-normal text-slate-600">{row.asin}</span></th>)}</tr></thead>
              <tbody className="divide-y divide-slate-100">
                <tr><th scope="row" className="p-2">报价区间</th>{rows.map(row => <td className="p-2 font-semibold tabular-nums text-teal-900" key={row.asin}>
                  {quoteValue(comparison.prices?.[row.asin])}{comparison.prices?.[row.asin]?.state === "historical" && " · 历史"}</td>)}</tr>
                <tr><th scope="row" className="p-2">目录件数</th>{rows.map(row => <td className="p-2" key={row.asin}>{catalogQuantity(row) || "目录未提供"}</td>)}</tr>
                <tr><th scope="row" className="p-2">折合每件</th>{rows.map(row => <td className="p-2 tabular-nums" key={row.asin}>
                  {row.item_count && comparison.prices?.[row.asin]?.price_min_usd != null ? quoteValue(comparison.prices[row.asin], row.item_count) : "—"}</td>)}</tr>
                <tr><th scope="row" className="p-2">类目排名</th>{rows.map(row => <td className="p-2" key={row.asin}>{catalogRanks(row)[0] || "目录未提供"}</td>)}</tr>
                <tr><th scope="row" className="p-2">报价观察</th>{rows.map(row => <td className="p-2" key={row.asin}>
                  {comparison.prices?.[row.asin]?.observed_at ? `${comparison.prices[row.asin].observed_at?.slice(0, 16).replace("T", " ")} UTC` : "—"}</td>)}</tr>
              </tbody>
            </table>
          </div>)}
        {panel === "save" && <form onSubmit={submit} className="space-y-3">
          <label className="block text-sm">产品中文名（选填）
            <input className="field mt-1" value={name} maxLength={200} onChange={event => setName(event.target.value)} />
          </label>
          {identifierOnly && <label className="block text-sm">研究关键词（选填）
            <input className="field mt-1" value={background} maxLength={200} onChange={event => setBackground(event.target.value)}
              placeholder={`留空使用 ${rows[0]?.asin || "所选 ASIN"}`} />
          </label>}
          {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
          <button className="btn-dark" type="submit" disabled={saving || busy}>{saving ? "保存中…" : "确认保存"}</button>
        </form>}
      </div>
    </dialog>
  </>;
}
