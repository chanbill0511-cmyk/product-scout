"use client";

import { useEffect, useState } from "react";
import OpportunityPoolComparison, { describeSpec } from "@/components/candidate/OpportunityPoolComparison";
import OpportunityPoolSave from "@/components/candidate/OpportunityPoolSave";
import ProductImage from "@/components/product/ProductImage";
import { apiRequest } from "@/lib/api";
import { currentPrice, filterPool, matchesPrice, priceBounds, representativeReferences, PoolFilters, PoolPrice } from "@/lib/opportunityPool";
import type { PoolResult } from "@/lib/opportunityPoolTypes";
import { jobPath, opportunityError, useDiscoveryJob } from "@/lib/useDiscoveryJob";

const quoteError: Record<string, string> = {
  HTTP_403: "Amazon 拒绝该报价查询",
  HTTP_429: "Amazon 报价查询限流",
  HTTP_404: "Amazon 未找到该报价对象",
  TIMEOUT: "报价查询超时",
  INTEGRATION_BUDGET_EXHAUSTED: "Amazon 调用额度已用完",
};
const demandMetric: Record<string, string> = { SEARCH_VOLUME: "搜索量", UNITS_SOLD: "销量", CONVERSION_RATE: "转化率" };
const priceText: Record<PoolPrice["state"], string> = {
  unqueried: "价格待核验 · 尚未查询",
  observed: "当前观察报价",
  historical: "价格待核验 · 历史报价",
  no_price: "价格待核验 · Amazon 本次未返回可比较报价",
  unavailable: "价格待核验 · 查询失败",
};
const usd = (value: number) => `$${value.toFixed(2)}`;

function QuoteEvidence({ price, bounds }: { price: PoolPrice; bounds: ReturnType<typeof priceBounds> }) {
  const offers = price.offer_points_usd || [];
  return <div className="mt-2 text-xs text-slate-700">
    <p>{priceText[price.state]}{price.error_code && quoteError[price.error_code] ? ` · ${quoteError[price.error_code]}` : ""}
      {offers.length ? ` · ${offers.map(usd).join("、")}` : ""}
      {bounds.active && price.state === "observed" && matchesPrice(offers, bounds) ? " · 命中价格范围" : ""}</p>
    {price.observed_at && <p>报价时间 <time dateTime={price.observed_at}>{price.observed_at.slice(0, 16).replace("T", " ")} UTC</time></p>}
    {price.source_evidence_id && <p className="break-all">报价证据 {price.source_evidence_id}</p>}
  </div>;
}

export default function OpportunityPoolResults({ initial, filters, opportunityId, lookingUp }: {
  initial: PoolResult; filters: PoolFilters; opportunityId: string; lookingUp: boolean;
}) {
  const [selected, setSelected] = useState<string[]>([]);
  const [compared, setCompared] = useState<string[]>([]);
  const [quoteResult, setQuoteResult] = useState<PoolResult | null>(null);
  const [quoteReadError, setQuoteReadError] = useState("");
  const [quoteReadRetry, setQuoteReadRetry] = useState(0);
  const [readingQuotes, setReadingQuotes] = useState(false);
  const [clock, setClock] = useState(Date.now);
  const result = quoteResult || initial;
  const catalogUrl = `${jobPath}/${encodeURIComponent(initial.job_id)}`;
  const quotes = useDiscoveryJob<{ asins: string[] }>(
    `productscout.opportunity-pool.pricing.v1:${initial.job_id}`, `${catalogUrl}/pricing`,
  );
  const { completed } = quotes;
  const keyword = initial.query.keyword;
  useEffect(() => {
    if (!completed || !["succeeded", "partial", "failed"].includes(completed.status)) {
      setReadingQuotes(false);
      return;
    }
    const controller = new AbortController();
    const params = new URLSearchParams({ pricing_job_id: completed.job_id });
    if (opportunityId) params.set("opportunity_id", opportunityId);
    setReadingQuotes(true);
    setQuoteReadError("");
    apiRequest<PoolResult>(`${catalogUrl}/pool?${params}`, { signal: controller.signal })
      .then(data => {
        if (controller.signal.aborted) return;
        if (data.job_id !== initial.job_id || data.pricing_job_id !== completed.job_id || data.query.keyword !== keyword) throw new Error("Unexpected quote result");
        setClock(Date.now());
        setQuoteResult(data);
      })
      .catch(error => {
        if (!controller.signal.aborted) setQuoteReadError(opportunityError(error, "报价结果暂时无法读取，目录参考仍可查看。"));
      })
      .finally(() => { if (!controller.signal.aborted) setReadingQuotes(false); });
    return () => controller.abort();
  }, [catalogUrl, completed, initial.job_id, keyword, opportunityId, quoteReadRetry]);

  const nextExpiry = Math.min(...result.groups.flatMap(group => group.references
    .map(item => Date.parse(item.price.expires_at || ""))
    .filter(at => at > clock)));
  useEffect(() => {
    if (!Number.isFinite(nextExpiry)) return;
    const timer = window.setTimeout(() => setClock(Date.now()), Math.max(0, nextExpiry - Date.now()));
    return () => window.clearTimeout(timer);
  }, [nextExpiry]);

  const time = Math.max(clock, Date.now());
  const { groups, summary } = filterPool(result.groups, filters, time);
  const bounds = priceBounds(filters);
  const visible = new Set(groups.flatMap(group => group.references.map(item => item.asin)));
  const selection = selected.filter(asin => visible.has(asin));
  const comparedGroups = groups.filter(group => compared.includes(group.id));
  const quoteTargets = [...new Set([...selection, ...initial.groups.flatMap(group =>
    representativeReferences(group, 2).map(item => item.asin))])];
  const quotedSelection = groups.flatMap(group => group.references).filter(item =>
    selection.includes(item.asin) && !!item.price.offer_points_usd?.length);
  const savedPricingJobId = quotedSelection.length ? result.pricing_job_id : null;
  const quoteBusy = quotes.busy || readingQuotes;

  return <section aria-label="目录结果" className="space-y-4">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div>
        <h2 className="break-words text-xl font-semibold text-slate-900">{keyword}</h2>
        <p className="mt-1 text-sm text-slate-600">Amazon 美国站目录 · 首批 {result.catalog_snapshot.sample_count} 个 ASIN
          {result.catalog_snapshot.has_next_page ? " · 目录还有后续页" : ""}
          {result.catalog_snapshot.cache_hit ? " · 使用已有目录观测" : ""}
          {lookingUp ? " · 正在查询下一轮，以下为已取得的结果" : ""}
        </p>
      </div>
      {quoteTargets.length > 0 && <button type="button" className="btn-light" disabled={quoteBusy || lookingUp}
        onClick={() => void quotes.start({ asins: quoteTargets })}>核对官方报价</button>}
    </div>
    {result.catalog_snapshot.sample_count > 0 && <div className="space-y-2 text-sm text-slate-700">
      <p>价格口径为美国站新品消费者商品报价（USD）。每个方向核对最多两个去重代表及已勾选参考，运费另核。</p>
      {bounds.active && <p role="status">当前价格范围 {bounds.min === null ? "不限下限" : usd(bounds.min)} – {bounds.max === null ? "不限上限" : usd(bounds.max)}
        {filters.repeat ? " · 复购偏好（待验证）" : ""} · 参考 ASIN 命中 {summary.matching} · 价格待核验 {summary.pending} · 按已知报价排除 {summary.excluded}</p>}
      {!bounds.active && filters.repeat && <p>复购偏好已记录，商品真实复购仍待验证。</p>}
      {quotes.job && <div className="flex flex-wrap items-center gap-2">
        <span role="status">{quotes.pollError ? "报价任务进度暂不可读" : quotes.status === "queued" ? "等待 Amazon 报价查询…" : "正在读取 Amazon 报价…"}</span>
        {quotes.pollError && <button type="button" className="btn-light" onClick={quotes.resume}>继续读取报价</button>}
        <button type="button" className="btn-light" onClick={quotes.cancel}>取消报价查询</button>
      </div>}
      {readingQuotes && <p role="status">正在整理报价证据…</p>}
      {quotes.error && <p role="alert" className="text-red-700">{quotes.error}</p>}
      {quoteReadError && <div role="alert" className="flex flex-wrap items-center gap-2 text-red-700">
        {quoteReadError}<button type="button" className="btn-light" onClick={() => setQuoteReadRetry(value => value + 1)}>重读报价</button>
      </div>}
      {completed?.status === "partial" && quoteResult && <p role="status">部分 ASIN 的报价查询失败，已展示可用的观察。</p>}
    </div>}
    {result.search_state === "catalog_empty" && <p role="status" className="rounded-xl border border-slate-200 bg-white p-4 text-sm">
      Amazon 目录已完成查询，本批未返回匹配商品。可调整关键词后重试。
    </p>}
    {result.search_state === "candidates" && <section aria-labelledby="pool-demand" className="rounded-xl border border-slate-200 bg-white p-4">
      <h3 id="pool-demand" className="font-semibold">整词需求观察</h3>
      {result.demand.length === 0 ? <p className="mt-1 text-sm text-slate-600">暂无同词、同站点且可追溯的需求观察。</p> :
        <ul className="mt-2 space-y-2 text-sm text-slate-700">
          {result.demand.map(item => <li key={item.evidence_id} className="break-words">
            <p>{demandMetric[item.metric]} {item.metric === "CONVERSION_RATE" ? `${(item.value * 100).toFixed(1)}%` : item.value.toLocaleString()}
              {" · "}{item.state === "historical" ? "历史观察" : item.state === "zero" ? "该观测未见需求" : "近期观察到需求"}</p>
            <p className="text-xs">周期 {item.period} · 数据截止 {item.data_cutoff.slice(0, 10)} · {item.source_reference}（用户声明）</p>
            <p className="break-all text-xs">需求证据 {item.evidence_id}</p>
          </li>)}
        </ul>}
    </section>}
    {result.search_state === "candidates" && !groups.length && <p role="status" className="rounded-xl border border-slate-200 bg-white p-4 text-sm">
      本批目录有参考，当前价格筛选已排除全部参考。可调整或清除价格范围。
    </p>}
    <OpportunityPoolComparison groups={comparedGroups} time={time} onClear={() => setCompared([])} />
    <div className="grid gap-4 lg:grid-cols-2">
      {groups.map(group => <article key={group.id} className="min-w-0 space-y-3 rounded-xl border border-slate-200 bg-white p-4">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <h3 className="min-w-0 break-words font-semibold text-slate-900">{group.kind === "form" || group.references.some(item => item.asin === group.lead_asin) ? group.title : group.references[0].title || group.references[0].asin}</h3>
          <button type="button" className="btn-light" aria-pressed={compared.includes(group.id)}
            disabled={!compared.includes(group.id) && comparedGroups.length >= 3} onClick={() => {
              const active = comparedGroups.map(item => item.id);
              setCompared(active.includes(group.id) ? active.filter(id => id !== group.id) : [...active, group.id]);
            }}>{compared.includes(group.id) ? "移出对比" : "加入对比"}</button>
        </div>
        <p className="text-xs text-slate-600">{group.independent_samples} 个目录样本（已合并明确变体）</p>
        <p className="text-sm text-slate-700">{group.reason}</p>
        <ul className="divide-y divide-slate-100">
          {group.references.map(item => <li key={item.asin} className="flex items-start gap-3 py-2">
            <input className="mt-1.5 size-4 shrink-0" type="checkbox" aria-label={`选择参考 ${item.asin}`}
              checked={selected.includes(item.asin)} disabled={lookingUp}
              onChange={() => setSelected(values => values.includes(item.asin) ? values.filter(asin => asin !== item.asin) : [...values, item.asin])} />
            <ProductImage source="amazon" url={item.main_image_url} title={item.title || item.asin} className="h-12 w-12 shrink-0" />
            <div className="min-w-0 text-sm">
              <a className="break-words font-medium text-blue-700 underline" href={`https://www.amazon.com/dp/${item.asin}`}
                target="_blank" rel="noopener noreferrer">{item.asin}</a>
              <p className="break-words text-slate-700">{item.title}</p>
              <p className="mt-1 text-xs text-slate-600">观察时间 <time dateTime={item.observed_at}>{item.observed_at.slice(0, 16).replace("T", " ")} UTC</time></p>
              <p className="break-all text-xs text-slate-600">目录证据 {item.source_evidence_id}</p>
              <p className="mt-1 text-xs text-slate-600">{describeSpec(item.spec)}</p>
              <QuoteEvidence price={currentPrice(item.price, time)} bounds={bounds} />
            </div>
          </li>)}
        </ul>
        <p className="text-xs text-slate-600">待验证 · {group.missing.join("、")}</p>
      </article>)}
    </div>
    <OpportunityPoolSave result={initial} opportunityId={opportunityId} asins={selection}
      pricingJobId={savedPricingJobId} quotedCount={quotedSelection.length}
      hiddenCount={selected.length - selection.length} disabled={lookingUp || quoteBusy} />
  </section>;
}
