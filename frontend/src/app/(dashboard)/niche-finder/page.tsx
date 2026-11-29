"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Search } from "lucide-react";
import ProductImage from "@/components/product/ProductImage";
import { apiRequest } from "@/lib/api";
import { safeJourneyReturnPath } from "@/lib/journeyNavigation";
import { jobPath, opportunityError, ResultRow, useDiscoveryJob } from "@/lib/useDiscoveryJob";

type PoolReference = ResultRow & { observed_at: string; source_evidence_id: string };
type PoolResult = {
  job_id: string;
  query: { marketplace: "US"; keyword: string };
  search_state: "candidates" | "catalog_empty";
  catalog_snapshot: {
    result_id: string | null; observed_at: string; source_evidence_id: string;
    sample_count: number; page_size: number; has_next_page: boolean; cache_hit: boolean;
  };
  groups: { id: string; title: string; reason: string; references: PoolReference[]; missing: string[] }[];
};

function OpportunityPool({ initialKeyword, opportunityId, returnTo }: {
  initialKeyword: string; opportunityId: string; returnTo: string | null;
}) {
  const [keyword, setKeyword] = useState(initialKeyword);
  const [result, setResult] = useState<PoolResult | null>(null);
  const [resultError, setResultError] = useState("");
  const [resultRetry, setResultRetry] = useState(0);
  const [reading, setReading] = useState(false);
  const lookup = useDiscoveryJob<{ keyword: string; asins: string[] }>(
    `productscout.opportunity-pool.catalog.v1:${opportunityId}:${initialKeyword}`,
  );
  const { completed, restoredBody } = lookup;
  useEffect(() => {
    if (restoredBody) setKeyword(restoredBody.keyword);
  }, [restoredBody]);

  useEffect(() => {
    if (!completed?.catalog) return;
    const controller = new AbortController();
    setReading(true);
    setResultError("");
    apiRequest<PoolResult>(`${jobPath}/${encodeURIComponent(completed.job_id)}/pool`, { signal: controller.signal })
      .then(data => {
        if (controller.signal.aborted) return;
        if (data.job_id !== completed.job_id || data.query.keyword !== completed.scope.keyword) throw new Error("Unexpected catalog result");
        setResult(data);
      })
      .catch(error => {
        if (!controller.signal.aborted) setResultError(opportunityError(error, "暂时无法读取目录证据。"));
      })
      .finally(() => { if (!controller.signal.aborted) setReading(false); });
    return () => controller.abort();
  }, [completed, resultRetry]);

  const legacyQuery = new URLSearchParams();
  if (keyword.trim()) legacyQuery.set("keyword", keyword.trim());
  if (opportunityId) legacyQuery.set("opportunity_id", opportunityId);
  if (returnTo) legacyQuery.set("return_to", returnTo);

  return <main className="mx-auto max-w-6xl space-y-5">
    <header className="flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 className="text-3xl font-bold text-slate-900">批量机会池</h1>
        <p className="mt-1 text-sm text-slate-600">用关键词查找 Amazon 美国站商品参考。</p>
      </div>
      <div className="flex flex-wrap gap-3 text-sm">
        {returnTo && <Link className="btn-light" href={returnTo}>返回当前机会</Link>}
        <Link className="btn-light" href={`/niche-finder/legacy?${legacyQuery}`}>旧版研究与竞品导入</Link>
      </div>
    </header>

    <form className="rounded-xl border border-slate-200 bg-white p-4 sm:p-5" onSubmit={event => {
      event.preventDefault();
      if (!keyword.trim() || lookup.busy || reading) return;
      setResultError("");
      void lookup.start({ keyword: keyword.trim(), asins: [] });
    }}>
      <div className="flex flex-wrap items-end gap-3">
        <label className="min-w-0 basis-full text-sm font-medium sm:flex-1 sm:basis-auto">美国站关键词
          <input className="field mt-1 w-full" value={keyword} required maxLength={200} disabled={lookup.busy || reading}
            placeholder="例如 bathroom counter organizer set" onChange={event => setKeyword(event.target.value)} />
        </label>
        <button className="btn-dark inline-flex items-center gap-2" type="submit" disabled={!keyword.trim() || lookup.busy || reading}>
          <Search size={16} aria-hidden />生成选品方向
        </button>
      </div>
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

    {result && <section aria-label="目录结果" className="space-y-4">
      <div>
        <h2 className="break-words text-xl font-semibold text-slate-900">{result.query.keyword}</h2>
        <p className="mt-1 text-sm text-slate-600">Amazon 美国站目录 · 首批 {result.catalog_snapshot.sample_count} 个 ASIN
          {result.catalog_snapshot.has_next_page ? " · 目录还有后续页" : ""}
          {result.catalog_snapshot.cache_hit ? " · 使用已有目录观测" : ""}
          {lookup.busy ? " · 正在查询下一轮，以下为已取得的结果" : ""}
        </p>
      </div>
      {result.search_state === "catalog_empty" && <p role="status" className="rounded-xl border border-slate-200 bg-white p-4 text-sm">
        Amazon 目录已完成查询，本批未返回匹配商品。可调整关键词后重试。
      </p>}
      <div className="grid gap-4 lg:grid-cols-2">
        {result.groups.map(group => <article key={group.id} className="min-w-0 space-y-3 rounded-xl border border-slate-200 bg-white p-4">
          <h3 className="break-words font-semibold text-slate-900">{group.title}</h3>
          <p className="text-sm text-slate-700">{group.reason}</p>
          <ul className="divide-y divide-slate-100">
            {group.references.map(item => <li key={item.asin} className="flex items-start gap-3 py-2">
              <ProductImage source="amazon" url={item.main_image_url} title={item.title || item.asin} className="h-12 w-12 shrink-0" />
              <div className="min-w-0 text-sm">
                <a className="break-words font-medium text-blue-700 underline" href={`https://www.amazon.com/dp/${item.asin}`}
                  target="_blank" rel="noopener noreferrer">{item.asin}</a>
                <p className="break-words text-slate-700">{item.title}</p>
                <p className="mt-1 text-xs text-slate-600">观察时间 <time dateTime={item.observed_at}>{item.observed_at.slice(0, 16).replace("T", " ")} UTC</time></p>
                <p className="break-all text-xs text-slate-600">目录证据 {item.source_evidence_id}</p>
              </div>
            </li>)}
          </ul>
          <p className="text-xs text-slate-600">待验证 · {group.missing.join("、")}</p>
        </article>)}
      </div>
    </section>}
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
