"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Search } from "lucide-react";
import OpportunityPoolFilters from "@/components/candidate/OpportunityPoolFilters";
import { validScreeningFilters } from "@/lib/opportunityPoolScreening";
import OpportunityPoolResults from "@/components/candidate/OpportunityPoolResults";
import { apiRequest } from "@/lib/api";
import { safeJourneyReturnPath } from "@/lib/journeyNavigation";
import { jobPath, opportunityError, useDiscoveryJob } from "@/lib/useDiscoveryJob";
import type { PoolResult } from "@/lib/opportunityPoolTypes";
import { emptyPoolFilters, priceBounds, PoolFilters } from "@/lib/opportunityPool";

function OpportunityPool({ initialKeyword, opportunityId, returnTo }: {
  initialKeyword: string; opportunityId: string; returnTo: string | null;
}) {
  const [keyword, setKeyword] = useState(initialKeyword);
  const [result, setResult] = useState<PoolResult | null>(null);
  const [resultError, setResultError] = useState("");
  const [resultRetry, setResultRetry] = useState(0);
  const [reading, setReading] = useState(false);
  const storageKey = `productscout.opportunity-pool.catalog.v1:${opportunityId}:${initialKeyword}`;
  const lookup = useDiscoveryJob<{ keyword: string; asins: string[]; expand_from?: string }>(storageKey);
  const [draftFilters, setDraftFilters] = useState(emptyPoolFilters);
  const [filters, setFilters] = useState(emptyPoolFilters);
  const submittedFilters = useRef(emptyPoolFilters);
  const validPrice = priceBounds(draftFilters).valid && validScreeningFilters(draftFilters);

  useEffect(() => {
    try {
      const saved = JSON.parse(sessionStorage.getItem(`${storageKey}.filters`) || "null") as PoolFilters | null;
      if (saved && typeof saved.min === "string" && typeof saved.max === "string" && typeof saved.repeat === "boolean"
        && priceBounds(saved).valid && validScreeningFilters(saved)) {
        submittedFilters.current = saved;
        setDraftFilters(saved);
        setFilters(saved);
      }
    } catch { /* Filters also work without browser storage. */ }
  }, [storageKey]);

  useEffect(() => {
    const controller = new AbortController();
    let previous = "";
    try { previous = sessionStorage.getItem(`${storageKey}.last-result`) || ""; }
    catch { /* There may be no recoverable result. */ }
    if (!previous) return;
    const query = new URLSearchParams();
    if (opportunityId) query.set("opportunity_id", opportunityId);
    apiRequest<PoolResult>(`${jobPath}/${encodeURIComponent(previous)}/pool?${query}`, { signal: controller.signal })
      .then(data => {
        if (!controller.signal.aborted && data.job_id === previous) setResult(current => current || data);
      }).catch(() => { /* The next submitted or resumed task can still provide results. */ });
    return () => controller.abort();
  }, [storageKey, opportunityId]);

  function rememberFilters(value: PoolFilters) {
    submittedFilters.current = value;
    try { sessionStorage.setItem(`${storageKey}.filters`, JSON.stringify(value)); }
    catch { /* Filters also work without browser storage. */ }
  }
  const { completed, restoredBody } = lookup;
  useEffect(() => {
    if (restoredBody) setKeyword(restoredBody.keyword);
  }, [restoredBody]);

  useEffect(() => {
    if (!completed?.catalog) {
      setReading(false);
      return;
    }
    const controller = new AbortController();
    setReading(true);
    setResultError("");
    const query = new URLSearchParams();
    if (opportunityId) query.set("opportunity_id", opportunityId);
    apiRequest<PoolResult>(`${jobPath}/${encodeURIComponent(completed.job_id)}/pool?${query}`, { signal: controller.signal })
      .then(data => {
        if (controller.signal.aborted) return;
        if (data.job_id !== completed.job_id || data.query.keyword !== completed.scope.keyword) throw new Error("Unexpected catalog result");
        setFilters(submittedFilters.current);
        setResult(data);
        try { sessionStorage.setItem(`${storageKey}.last-result`, data.job_id); }
        catch { /* Current results remain available. */ }
      })
      .catch(error => {
        if (!controller.signal.aborted) setResultError(opportunityError(error, "暂时无法读取目录证据。"));
      })
      .finally(() => { if (!controller.signal.aborted) setReading(false); });
    return () => controller.abort();
  }, [completed, opportunityId, resultRetry, storageKey]);

  return <main className="mx-auto max-w-6xl space-y-5">
    <header className="flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 className="text-3xl font-bold text-slate-900">批量机会池</h1>
        <p className="mt-1 text-sm text-slate-600">用关键词查找 Amazon 美国站商品参考。</p>
      </div>
      {returnTo && <Link className="btn-light" href={returnTo}>返回当前机会</Link>}
    </header>

    <form className="rounded-xl border border-slate-200 bg-white p-4 sm:p-5" onSubmit={event => {
      event.preventDefault();
      if (!keyword.trim() || !validPrice || lookup.busy || reading) return;
      rememberFilters(draftFilters);
      setResultError("");
      void lookup.start({ keyword: keyword.trim(), asins: [] });
    }}>
      <div className="flex flex-wrap items-end gap-3">
        <label className="min-w-0 basis-full text-sm font-medium sm:flex-1 sm:basis-auto">美国站关键词
          <input className="field mt-1 w-full" value={keyword} required maxLength={200} disabled={lookup.busy || reading}
            placeholder="例如 bathroom counter organizer set" onChange={event => setKeyword(event.target.value)} />
        </label>
        <button className="btn-dark inline-flex items-center gap-2" type="submit" disabled={!keyword.trim() || !validPrice || lookup.busy || reading}>
          <Search size={16} aria-hidden />生成选品方向
        </button>
      </div>
      <div className="mt-4 flex flex-wrap items-end gap-3">
        <label className="w-28 text-sm">最低价（USD）
          <input className="field mt-1 w-full" type="number" min="0" max="10000000" step="0.01" value={draftFilters.min}
            onChange={event => setDraftFilters({ ...draftFilters, min: event.target.value })} />
        </label>
        <label className="w-28 text-sm">最高价（USD）
          <input className="field mt-1 w-full" type="number" min="0" max="10000000" step="0.01" value={draftFilters.max}
            onChange={event => setDraftFilters({ ...draftFilters, max: event.target.value })} />
        </label>
        <label className="flex min-h-10 items-center gap-2 text-sm">
          <input type="checkbox" checked={draftFilters.repeat}
            onChange={event => setDraftFilters({ ...draftFilters, repeat: event.target.checked })} />复购偏好
        </label>
      </div>
      {result && <OpportunityPoolFilters filters={draftFilters} groups={result.groups} onChange={setDraftFilters} />}
      {result && <div className="mt-3 flex flex-wrap gap-2">
        <button type="button" className="btn-light" disabled={!validPrice || lookup.busy || reading} onClick={() => {
          rememberFilters(draftFilters); setFilters(draftFilters);
        }}>应用筛选</button>
        {(draftFilters.min || draftFilters.max || filters.min || filters.max) &&
          <button type="button" className="btn-light" disabled={lookup.busy || reading} onClick={() => {
            const cleared = { ...draftFilters, min: "", max: "" };
            setDraftFilters(cleared); rememberFilters(cleared); setFilters(cleared);
          }}>清除价格范围</button>}
        <button type="button" className="btn-light" disabled={lookup.busy || reading} onClick={() => {
          setDraftFilters(emptyPoolFilters); rememberFilters(emptyPoolFilters); setFilters(emptyPoolFilters);
        }}>清除筛选</button>
      </div>}
      {!validPrice && <p role="alert" className="mt-2 text-sm text-red-700">请核对价格范围和其他数值条件。</p>}
      {lookup.job && <div className="mt-3 flex flex-wrap items-center gap-3 text-sm">
        <span role="status">{lookup.pollError ? "任务进度暂不可读" : lookup.status === "queued" ? "等待 Amazon 目录查询…" : "正在查询 Amazon 目录…"}</span>
        {lookup.pollError && <button type="button" className="btn-light" onClick={lookup.resume}>继续读取</button>}
        <button type="button" className="btn-light" onClick={lookup.cancel}>取消查询</button>
      </div>}
      {reading && <p role="status" className="mt-3 text-sm">正在整理目录证据…</p>}
      {lookup.error && <p role="alert" className="mt-3 text-sm text-red-700">{lookup.error}</p>}
      {resultError && <div role="alert" className="mt-3 flex flex-wrap items-center gap-2 text-sm text-red-700">
        {resultError}<button type="button" className="btn-light" onClick={() => setResultRetry(value => value + 1)}>重读结果</button>
      </div>}
    </form>

    {result && <OpportunityPoolResults key={result.catalog_snapshot.root_job_id || result.job_id} initial={result} filters={filters}
      opportunityId={opportunityId} lookingUp={lookup.busy || reading}
      expand={() => {
        setResultError("");
        void lookup.start({ keyword: result.query.keyword, asins: [], expand_from: result.job_id });
      }} /> }
  </main>;
}

function PoolRoute() {
  const query = useSearchParams();
  const keyword = query.get("keyword") || query.get("seed") || "";
  const opportunityId = query.get("opportunity_id") || "";
  return <OpportunityPool key={JSON.stringify([opportunityId, keyword])} initialKeyword={keyword}
    opportunityId={opportunityId} returnTo={safeJourneyReturnPath(query.get("return_to"))} />;
}

export default function OpportunityPoolPage() {
  return <Suspense fallback={<p role="status">正在加载批量机会池…</p>}><PoolRoute /></Suspense>;
}
