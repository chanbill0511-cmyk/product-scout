"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { BarChart3, ExternalLink, Search, Target } from "lucide-react";
import MarketImport from "@/components/market/MarketImport";
import OpportunityToolContext from "@/components/research/OpportunityToolContext";
import SearchObservation from "@/components/research/SearchObservation";
import KeywordOutlook from "@/components/research/KeywordOutlook";
import ResearchSave from "@/components/research/ResearchSave";
import AuthenticatedLink from "@/components/ui/AuthenticatedLink";
import { apiRequest } from "@/lib/api";

type ReportSource = { import_id: string; display_name: string; report_date: string; source_reference: string; source_row: number };
type Point = { start: string; end: string; value: number | null; conflict: boolean; gap_before: boolean; sources: (ReportSource & { value: number })[] };
type Trend = { source: string; grain: string; points: Point[] };
type Product = ReportSource & { asin: string; title?: string; rank: number; click_share: number; conversion_share?: number | null };
type Top = { department: string | null; start: string; end: string; grain: string; conflict: boolean; products: Product[] };
type Results = { keyword: string; trend_series: Trend[]; top_periods: Top[] };

const grains: Record<string, string> = { DAY: "日", WEEK: "周", MONTH: "月", QUARTER: "季" };
const number = (value: number) => value.toLocaleString("zh-CN");
const percent = (value: number) => (value * 100).toLocaleString("zh-CN", { maximumFractionDigits: 2 }) + "%";
const period = (start: string, end: string) => start === end ? start : `${start} 至 ${end}`;

function ReportLink({ source }: { source: ReportSource }) {
  return <AuthenticatedLink className="break-words text-primary-700 underline underline-offset-2" href={`/api/v1/import/market/${encodeURIComponent(source.import_id)}/raw`}>
    {source.display_name} · 第 {source.source_row} 条
  </AuthenticatedLink>;
}

export default function KeywordResearchPage() {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Results | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [trendIndex, setTrendIndex] = useState(0);
  const [topIndex, setTopIndex] = useState(0);
  const [importing, setImporting] = useState(false);
  const request = useRef<AbortController | null>(null);

  useEffect(() => {
    setQuery(new URLSearchParams(window.location.search).get("keyword") || "");
    return () => request.current?.abort();
  }, []);

  async function search(term: string, refresh = false) {
    if (term.trim().length < 2) return;
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setError("");
    setLoading(true);
    if (!refresh) {
      setResults(null);
      setImporting(false);
    }
    try {
      const next = await apiRequest<Results>("/api/v1/keyword-research/search", {
        method: "POST", body: JSON.stringify({ keyword: term.trim(), marketplace: "US" }), signal: controller.signal,
      });
      if (!controller.signal.aborted) {
        setResults(next);
        setTrendIndex(0);
        setTopIndex(0);
      }
    } catch {
      if (!controller.signal.aborted) setError("暂时无法读取已归档的关键词报告。");
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }

  const trend = results?.trend_series[trendIndex];
  const top = results?.top_periods[topIndex];
  const max = Math.max(1, ...(trend?.points || []).map(point => point.value ?? 0));

  return <div className="mx-auto max-w-6xl">
    <OpportunityToolContext />
    <header className="mb-5">
      <h1 className="text-3xl font-bold tracking-tight text-slate-900">关键词研究</h1>
      <p className="mt-1 text-sm text-slate-600">输入美国站关键词，查看已归档的官方报告、搜索结果观察和两年趋势。</p>
    </header>
    <form className="flex flex-wrap items-end gap-3 rounded-xl border border-slate-200 bg-white p-4" onSubmit={event => { event.preventDefault(); void search(query); }}>
      <label className="min-w-0 flex-1 text-sm font-medium">美国站关键词
        <input className="field mt-1 w-full" value={query} onChange={event => setQuery(event.target.value)} maxLength={200} required placeholder="例如 bathroom counter organizer set" />
      </label>
      <button className="btn-dark inline-flex items-center gap-2" disabled={query.trim().length < 2 || loading}><Search size={16} />{loading ? "读取中…" : "查询证据"}</button>
    </form>
    {error && <p role="alert" className="mt-3 text-sm text-red-700">{error}</p>}

    <SearchObservation keyword={results?.keyword || query} />
    {results && <div className="mt-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="break-all text-lg font-semibold text-slate-900">{results.keyword}</h2>
        <div className="flex flex-wrap gap-2">
          <Link href={`/opportunities?keyword=${encodeURIComponent(results.keyword)}`} className="btn-light">带词去发现商品</Link>
          <button type="button" className="btn-dark" aria-expanded={importing} onClick={() => setImporting(value => !value)}>{importing ? "收起报告导入" : "导入官方报告"}</button>
        </div>
      </div>

      <p className="text-xs leading-5 text-slate-600">没有品牌备案也可以先发现商品，或在卖家后台查看<a className="underline" href="https://sell.amazon.com/tools/product-opportunity-explorer" target="_blank" rel="noreferrer">商品机会探测器（POE）</a>的账号权限。搜索查询绩效（SQP）需要相应的品牌分析权限。</p>
      {importing && <MarketImport key={results.keyword} keyword={results.keyword} officialKeyword onImported={() => void search(results.keyword, true)} />}

      <div className="grid min-w-0 items-start gap-4 lg:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
        <section className="min-w-0 rounded-xl border border-slate-200 bg-white p-5">
          <h3 className="flex items-center gap-2 font-semibold"><BarChart3 size={17} className="text-teal-700" />搜索量趋势</h3>
          {!trend ? <p className="mt-3 text-sm text-slate-600">暂无同词同站点的分期搜索量。可导入 Search Query Performance 或 POE 报告。</p> : <>
            <label className="mt-3 block text-xs text-slate-600">统计口径
              <select className="field mt-1 w-full" value={trendIndex} onChange={event => setTrendIndex(Number(event.target.value))}>
                {results.trend_series.map((series, index) => <option key={`${series.source}:${series.grain}`} value={index}>{series.source} · 按{grains[series.grain]}</option>)}
              </select>
            </label>
            {trend.points.filter(point => point.value != null).length < 2 && <p className="mt-2 text-xs text-slate-600">至少两期可用观察才能判断变化。</p>}
            <ul className="mt-3 divide-y divide-slate-100">
              {trend.points.map(point => <li key={point.start} className="py-2.5">
                {point.gap_before && <p className="mb-2 text-xs text-amber-800">与上期之间有缺期</p>}
                <div className="flex flex-wrap justify-between gap-x-4 gap-y-1 text-xs">
                  <time dateTime={point.start} className="font-medium">{period(point.start, point.end)}</time>
                  <span className={point.conflict ? "text-amber-800" : "font-semibold tabular-nums text-teal-900"}>{point.value == null ? "同周期报告冲突" : `${number(point.value)} 次`}</span>
                </div>
                {point.value != null && <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-slate-100" aria-hidden><div className="h-full bg-teal-600" style={{ width: `${point.value / max * 100}%` }} /></div>}
                <details className="mt-1 text-xs text-slate-600">
                  <summary className="cursor-pointer">观察出处</summary>
                  {point.sources.map(source => <p key={`${source.import_id}:${source.source_row}`} className="mt-1"><ReportLink source={source} /> · 截止 {source.report_date.slice(0, 10)} · {source.source_reference}{point.conflict ? ` · ${number(source.value)} 次` : ""}</p>)}
                </details>
              </li>)}
            </ul>
          </>}
        </section>

        <section className="min-w-0 rounded-xl border border-slate-200 bg-white p-5">
          <h3 className="flex items-center gap-2 font-semibold"><Target size={17} className="text-teal-700" />头部产品</h3>
          <p className="mt-2 text-xs text-slate-600">Amazon Search Terms · 同词、同周期的点击份额名次</p>
          {!top ? <p className="mt-3 text-sm text-slate-600">暂无带 ASIN 和点击名次的报告。目录检索结果可在「发现商品」中查看。</p> : <>
            <label className="mt-3 block text-xs text-slate-600">排行范围
              <select className="field mt-1 w-full" value={topIndex} onChange={event => setTopIndex(Number(event.target.value))}>
                {results.top_periods.map((group, index) => <option key={`${group.department}:${group.start}:${group.grain}`} value={index}>{group.department || "报告未提供类目"} · {period(group.start, group.end)}</option>)}
              </select>
            </label>
            {top.conflict && <p className="mt-3 text-sm text-amber-800">此范围的报告排名有冲突，请核对重复来源。</p>}
            <ul className="mt-3 divide-y divide-slate-100">
              {top.products.map(product => <li className="flex items-start gap-3 py-3" key={product.asin}>
                <span className="mt-0.5 shrink-0 rounded bg-teal-50 px-2 py-1 text-xs font-semibold text-teal-900">#{product.rank}</span>
                <div className="min-w-0 text-xs">
                  <a href={`https://www.amazon.com/dp/${product.asin}`} target="_blank" rel="noreferrer" className="inline-flex items-baseline gap-1 break-words text-sm font-medium text-primary-700">{product.title || product.asin}<ExternalLink size={12} className="shrink-0" /></a>
                  <p className="mt-1 text-slate-600">{product.title && `${product.asin} · `}点击 {percent(product.click_share)}{product.conversion_share != null && ` · 转化份额 ${percent(product.conversion_share)}`}</p>
                  <p className="mt-1"><ReportLink source={product} /></p>
                </div>
              </li>)}
            </ul>
          </>}
        </section>
      </div>
      <KeywordOutlook keyword={results.keyword} key={results.keyword + JSON.stringify(results.trend_series.map(s=>s.points.at(-1)?.sources[0]?.import_id))} />
      <ResearchSave entrypoint="keyword_research" keyword={results.keyword} title={results.keyword} summary={`关键词 ${results.keyword} 的研究线索。`} />
    </div>}
  </div>;
}
