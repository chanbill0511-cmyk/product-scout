"use client";

import { useState } from "react";
import type { useDiscoveryJob } from "@/lib/useDiscoveryJob";
import type { EvidenceRequest, useOpportunityPoolResearch } from "@/lib/useOpportunityPoolResearch";

export function PoolJobProgress({ task, name }: {
  task: ReturnType<typeof useDiscoveryJob<object>>; name: string;
}) {
  return <>
    {task.job && <div className="flex flex-wrap items-center gap-2 text-sm">
      <span role="status">{task.pollError ? `${name}进度暂不可读` : task.status === "queued" ? `${name}排队中…` : `正在读取${name}…`}</span>
      {task.pollError && <button type="button" className="btn-light" onClick={task.resume}>继续读取{name}</button>}
      <button type="button" className="btn-light" onClick={task.cancel}>取消{name}</button>
    </div>}
    {task.error && <p role="alert" className="text-sm text-red-700">{name} · {task.error}</p>}
  </>;
}

export default function OpportunityPoolResearch({ research, asins, disabled }: {
  research: ReturnType<typeof useOpportunityPoolResearch>; asins: string[]; disabled: boolean;
}) {
  const [price, setPrice] = useState("");
  const [shipping, setShipping] = useState("");
  const [fulfillment, setFulfillment] = useState<EvidenceRequest["fulfillment"]>("FBA");
  const useableScenario = !!price && !!shipping && Number.isFinite(Number(price)) && Number(price) > 0
    && Number(price) <= 1e7 && Number.isFinite(Number(shipping)) && Number(shipping) >= 0 && Number(shipping) <= 1e7;
  const canRun = !disabled && asins.length > 0;
  return <details className="rounded-xl border border-slate-200 bg-white p-4">
    <summary className="cursor-pointer font-medium">核对评价、费用与上架限制</summary>
    <div className="mt-3 space-y-3 text-sm">
      <p>本次核对最多 3 个 ASIN。优先使用已勾选的可见参考，筛选为空时可核对本批目录代表。</p>
      <p className="break-words text-xs text-slate-600">{asins.length ? asins.join("、") : "当前没有可核对参考。"}</p>
      <div className="flex flex-wrap gap-2">
        <button type="button" className="btn-light" disabled={!canRun || research.feedback.busy}
          onClick={() => void research.feedback.start({ operation: "reference_enrichment", asins })}>核对评价与退货主题</button>
        <button type="button" className="btn-light" disabled={!canRun || research.restrictions.busy}
          onClick={() => void research.restrictions.start({ operation: "restrictions", asins })}>核对当前卖家上架限制</button>
      </div>
      <div className="flex flex-wrap items-end gap-2">
        <label className="min-w-28 flex-1">预计售价（USD）
          <input className="field mt-1 w-full" type="number" min=".01" step=".01" value={price} onChange={e => setPrice(e.target.value)} />
        </label>
        <label className="min-w-28 flex-1">买家运费（USD）
          <input className="field mt-1 w-full" type="number" min="0" step=".01" value={shipping} onChange={e => setShipping(e.target.value)} />
        </label>
        <label className="min-w-24 flex-1">履约方式
          <select className="field mt-1 w-full" value={fulfillment} onChange={e => setFulfillment(e.target.value === "FBM" ? "FBM" : "FBA")}>
            <option value="FBA">FBA</option><option value="FBM">FBM</option>
          </select>
        </label>
        <button type="button" className="btn-light" disabled={!canRun || !useableScenario || research.fees.busy}
          onClick={() => void research.fees.start({ operation: "fees", asins, selling_price: Number(price),
            shipping_price: Number(shipping), fulfillment })}>获取平台费用估算</button>
      </div>
      <PoolJobProgress task={research.feedback} name="评价和退货" />
      <PoolJobProgress task={research.fees} name="费用估算" />
      <PoolJobProgress task={research.restrictions} name="上架限制" />
      {Object.values(research.result.research_status || {}).some(task => task.status === "partial") &&
        <p role="status">部分研究请求失败，已展示可核验的观察。</p>}
    </div>
  </details>;
}
