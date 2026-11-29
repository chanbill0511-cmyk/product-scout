"use client";

import { useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { ApiError, apiRequest } from "@/lib/api";
import type { PoolResult } from "@/lib/opportunityPoolTypes";
import { jobPath, opportunityError } from "@/lib/useDiscoveryJob";

type PendingSave = { key: string; body: string; request_id: string };

export default function OpportunityPoolSave({ result, opportunityId, asins, pricingJobs, quotedCount, hiddenCount, disabled }: {
  result: PoolResult; opportunityId: string; asins: string[]; pricingJobs: string[]; quotedCount: number; hiddenCount: number; disabled: boolean;
}) {
  const router = useRouter();
  const [current, setCurrent] = useState(result.opportunity);
  const [error, setError] = useState("");
  const [conflict, setConflict] = useState(false);
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const pending = useRef<PendingSave | null>(null);
  const target = current?.matches_query && current.status !== "archived" ? current : null;

  async function save() {
    const resultId = result.catalog_snapshot.result_id;
    if (!resultId || !asins.length || conflict || disabled || lock.current) return;
    const selection = {
      discovery_job_id: result.job_id, asins: [...asins].sort(),
      ...(pricingJobs.length === 1 ? { pricing_job_id: pricingJobs[0] } : pricingJobs.length ? { pricing_jobs: pricingJobs } : {}),
    };
    const payload = target ? selection : {
      keyword: result.query.keyword, selection: { kind: "catalog", result_id: resultId, ...selection },
    };
    const body = JSON.stringify(payload);
    const key = `productscout.opportunity-pool.save.v1:${result.job_id}:${target?.opportunity_id || "new"}`;
    let previous = pending.current;
    try {
      const stored = JSON.parse(sessionStorage.getItem(key) || "null") as PendingSave | null;
      if (!previous && stored && typeof stored.request_id === "string") previous = stored;
    } catch { /* A save can proceed without browser storage. */ }
    const request_id = previous?.key === key && previous.body === body ? previous.request_id : crypto.randomUUID();
    pending.current = { key, body, request_id };
    try { sessionStorage.setItem(key, JSON.stringify(pending.current)); }
    catch { /* In-page retries still reuse this request identity. */ }

    lock.current = true;
    setBusy(true);
    setError("");
    let saved = false;
    try {
      const path = target ? `/api/v1/opportunities/${encodeURIComponent(target.opportunity_id)}/catalog-selection` : "/api/v1/opportunities";
      const response = await apiRequest<{ opportunity: { opportunity_id: string } }>(path, {
        method: "POST", headers: target ? { "If-Match": `"${target.revision}"` } : {},
        body: JSON.stringify({ ...payload, request_id }),
      });
      saved = true;
      try { sessionStorage.removeItem(key); } catch { /* The saved opportunity is already durable. */ }
      router.push(`/opportunities/${encodeURIComponent(response.opportunity.opportunity_id)}?workspace=references`);
    } catch (failure) {
      const detail = failure instanceof ApiError ? (failure.detail as { detail?: { code?: string } })?.detail : undefined;
      if (target && ["REVISION_CONFLICT", "OPPORTUNITY_ARCHIVED", "DISCOVERY_SCOPE_MISMATCH", "OPPORTUNITY_NOT_FOUND"].includes(detail?.code || "")) {
        setConflict(true);
      }
      setError(opportunityError(failure, "保存未确认，可使用相同选择重试。"));
    } finally {
      if (!saved) { lock.current = false; setBusy(false); }
    }
  }

  async function refresh() {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError("");
    try {
      const query = new URLSearchParams({ opportunity_id: opportunityId });
      const refreshed = await apiRequest<PoolResult>(`${jobPath}/${encodeURIComponent(result.job_id)}/pool?${query}`);
      if (refreshed.job_id !== result.job_id) throw new Error("Unexpected catalog result");
      setCurrent(refreshed.opportunity);
      setConflict(false);
    } catch (failure) {
      setError(opportunityError(failure, "暂时无法读取当前机会，请稍后重试。"));
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }

  if (!result.catalog_snapshot.result_id) return null;
  return <div className="space-y-2 rounded-xl border border-slate-200 bg-white p-4">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div>
        <p className="font-medium text-slate-900">已选 {asins.length} 个参考 ASIN（最多 20 个）</p>
        {hiddenCount > 0 && <p className="text-xs text-slate-600">有 {hiddenCount} 个已选参考被筛选隐藏，本次只保存可见选择。</p>}
        {quotedCount > 0 && <p className="text-xs text-slate-600">同时归档 {quotedCount} 个所选参考的官方观察报价。</p>}
        {target && <p className="break-words text-xs text-slate-600">将官方目录证据加入「{target.keyword}」的参考区。</p>}
        {!target && opportunityId && <p className="text-xs text-slate-600">{current?.status === "archived" ? "当前机会已归档，可另建机会。" :
          current ? "本批关键词与当前机会不同，可另建机会。" : "当前机会不可用，可另建机会。"}</p>}
      </div>
      <div className="flex flex-wrap gap-2">
        {conflict && <button className="btn-light" type="button" disabled={busy || disabled} onClick={() => void refresh()}>刷新当前机会资料</button>}
        <button className="btn-dark" type="button" disabled={!asins.length || busy || conflict || disabled} onClick={() => void save()}>
          {busy ? "处理中…" : target ? "加入当前机会" : "保存为新机会"}
        </button>
      </div>
    </div>
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
  </div>;
}
