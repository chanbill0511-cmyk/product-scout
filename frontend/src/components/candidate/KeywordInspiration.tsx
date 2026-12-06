"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { apiRequest } from "@/lib/api";
import { opportunityError } from "@/lib/useDiscoveryJob";
import { categoryPath, hasUntranslatedPoeCategories, type CategoryName, type ResearchCategory } from "@/lib/amazonKeywordCategories";
import AmazonCategoryPicker from "@/components/market/AmazonCategoryPicker";

type Source = { asin: string; title?: string; brand?: string; observed_at: string };
type Evidence = { topic: string; kind: "review" | "return"; entity_id: string;
  report_period: { start_date?: string; end_date?: string }[] };
type Term = { keyword: string; kind: "base" | "feature" | "history" | "poe" | "search_terms"; brands: number; families: number;
  observed_at: string; sources: Source[]; feedback?: Evidence;
  category?: ResearchCategory;
  trend?: {status: keyof typeof trendLabels; prior_rank?: number; recent_rank?: number; prior_weeks: number; recent_weeks: number;
    weeks: {end: string; rank: number | null; report_id?: string; row?: number}[]};
  report?: {id: string; row: number; period_end: string; search_volume?: number; frequency_rank?: number; clicked_category?: string} };
type Group = { label: string; terms: Term[] };
type Category = "storage_organization" | "recent";

export const inspirationPanelId = "discovery-keyword-inspiration";
const day = new Intl.DateTimeFormat("zh-CN", {year: "numeric", month: "2-digit", day: "2-digit", timeZone: "Asia/Shanghai"});
const trendLabels = {rising: "排名上升", falling: "排名下降", stable: "排名持平", insufficient: "样本不足"};

function sources(term: Term) {
  if (term.report) {
    const metric = term.report.search_volume != null ? `360 天 ${term.report.search_volume.toLocaleString()} 次` :
      term.report.frequency_rank != null ? `搜索频率排名 #${term.report.frequency_rank}` : "";
    return [metric, `截止 ${term.report.period_end}`].filter(Boolean).join(" · ");
  }
  const date = new Date(term.observed_at);
  return [term.brands > 0 ? `${term.brands} 个品牌` : "", `${term.families} 个商品族`,
    Number.isNaN(date.getTime()) ? "" : `最近观测 ${day.format(date)}`].filter(Boolean).join(" · ");
}

function reportHref(id: string, keyword: string) {
  return `/data-import?${new URLSearchParams({amazon_report:id, amazon_keyword:keyword})}#amazon-reports`;
}

type Props = {
  initialSeed: string; revision: string; disabled: boolean; canAppend: boolean;
  onSingle: (keyword: string, keepOpen?: boolean) => void;
  onGroup: (words: string[], append?: boolean) => void;
  onDraft: (words: string[]) => boolean;
};

export default function KeywordInspiration({initialSeed, revision, disabled, canAppend, onSingle, onGroup, onDraft}: Props) {
  const [scope, setScope] = useState("");
  const category: Category = scope ? "storage_organization" : "recent";
  const [trend, setTrend] = useState("");
  const [scopes, setScopes] = useState<CategoryName[]>([]);
  const taxonomyRevision = useRef(0);
  const hasPendingLabels = hasUntranslatedPoeCategories(scopes);
  const [seed, setSeed] = useState(initialSeed);
  const [groups, setGroups] = useState<Group[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const next = new URLSearchParams(window.location.search).get("category_scope");
    if (next) setScope(next.slice(0, 80));
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const query = new URLSearchParams({category, keyword: seed, category_scope: scope, trend});
    const currentTaxonomyRevision = taxonomyRevision.current;
    setLoading(true);
    setError("");
    apiRequest<{groups: Group[]; scopes: CategoryName[]}>(`/api/v1/opportunities/discover/inspiration?${query}`, {signal: controller.signal})
      .then(value => {
        if (controller.signal.aborted) return;
        setGroups(value.groups);
        if (taxonomyRevision.current === currentTaxonomyRevision) setScopes(value.scopes ?? []);
      })
      .catch(failure => { if (!controller.signal.aborted) setError(opportunityError(failure, "暂时无法读取目录样本。")); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [category, seed, scope, trend, revision, retry]);

  useEffect(() => {
    if (!hasPendingLabels) return;
    const controller = new AbortController();
    let timeout = window.setTimeout(refresh, 4000);

    async function refresh() {
      try {
        const nextScopes = await apiRequest<CategoryName[]>("/api/v1/amazon-reports/taxonomy", {signal: controller.signal});
        if (controller.signal.aborted) return;
        taxonomyRevision.current += 1;
        setScopes(nextScopes);
        if (!hasUntranslatedPoeCategories(nextScopes)) return;
      } catch {
        // Keep the current options and retry when background reads fail.
      }
      if (!controller.signal.aborted) timeout = window.setTimeout(refresh, 4000);
    }

    return () => {
      controller.abort();
      window.clearTimeout(timeout);
    };
  }, [hasPendingLabels]);

  return <section id={inspirationPanelId} aria-label="关键词灵感" className="my-4 rounded-xl border border-teal-200 bg-teal-50/40">
    <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
      <div>
        <h2 className="text-sm font-semibold text-slate-900">关键词灵感</h2>
        <p className="mt-0.5 text-xs text-slate-600">来自美国站报表与目录样本</p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Link className="btn-light" href={`/data-import?${new URLSearchParams({category_scope:scope})}#amazon-reports`}>类目汇总与报表</Link>
        {seed && <button type="button" className="btn-light" onClick={() => { setSeed(""); setSelected([]); }}>查看整个范围</button>}
        <label className="flex items-center gap-2 text-sm">趋势
          <select className="field w-auto" value={trend} onChange={event => { setTrend(event.target.value); setSelected([]); }}>
            <option value="">全部</option>
            {Object.entries(trendLabels).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
          </select>
        </label>
      </div>
    </div>
    <div className="px-4 pb-3">
      <AmazonCategoryPicker options={scopes} value={scope} label="Amazon 类目"
        onChange={value => { setScope(value); setSelected([]); }} />
      {hasPendingLabels && <p className="mt-1 text-xs text-slate-600">本机模型分批补齐中文名称，保存后自动显示。也可在「类目汇总与报表」中手工调整。</p>}
    </div>
    <label className="flex flex-wrap items-center gap-2 px-4 pb-2 text-sm">筛选关键词
      <input type="search" className="field max-w-72" value={seed} maxLength={200}
        placeholder="买家原词或中文释义" onChange={event => { setSeed(event.target.value); setSelected([]); }} />
    </label>
    {loading ? <p role="status" className="border-t border-teal-100 px-4 py-3 text-sm text-slate-600">读取目录样本…</p>
      : error ? <div className="flex flex-wrap items-center gap-2 border-t border-teal-100 px-4 py-3">
        <p role="alert" className="text-sm text-red-700">{error}</p>
        <button type="button" className="btn-light" onClick={() => setRetry(value => value + 1)}>重试</button>
      </div> : !groups.length ? <div className="flex flex-wrap items-center gap-2 border-t border-teal-100 px-4 py-3">
        <p className="text-sm text-slate-600">{trend || scope ? "当前类目和趋势条件下没有匹配关键词。" : seed ? "当前词缺少可用的样本。" : "当前范围还没有足够的数据样本。"}</p>
        {seed && <button className="btn-light" type="button" disabled={disabled} onClick={() => onSingle(seed, true)}>
          查基础词并找相关词
        </button>}
      </div> : <>
        {selected.length > 0 && <div className="flex flex-wrap items-center gap-2 border-t border-teal-100 px-4 py-2">
          <span role="status" className="text-sm text-slate-600">已选 {selected.length}/6 个词</span>
          <button type="button" className="btn-light" disabled={disabled}
            onClick={() => { if (onDraft(selected)) setSelected([]); }}>加入待查</button>
          <button type="button" className="btn-dark" disabled={disabled}
            onClick={() => selected.length === 1 ? onSingle(selected[0]) : onGroup(selected)}>
            {selected.length === 1 ? "查所选商品" : "查询并核价"}
          </button>
        </div>}
        <ul className="max-h-[28rem] divide-y divide-slate-200 overflow-y-auto border-t border-teal-100 bg-white rounded-b-xl">
          {groups.map(group => <li key={group.label} className="px-4 py-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="break-words text-sm font-medium text-slate-900">{group.label}</h3>
              {group.terms.length > 1 && <button type="button" className="btn-light" disabled={disabled}
                onClick={() => onGroup(group.terms.slice(0, 6).map(term => term.keyword))}>
                {group.terms.length > 6 ? "查前 6 个词" : `查这组 · ${group.terms.length} 个词`}</button>}
            </div>
            <ul className="mt-2 space-y-2">
              {group.terms.map(term => {
                const checked = selected.includes(term.keyword);
                return <li key={term.keyword} className="flex flex-wrap items-start gap-x-3 gap-y-1">
                  <label className="flex min-w-0 flex-1 basis-52 items-start gap-2">
                    <input className="mt-1" type="checkbox" checked={checked} disabled={!checked && selected.length >= 6}
                      onChange={event => setSelected(previous => event.target.checked ? [...previous, term.keyword]
                        : previous.filter(word => word !== term.keyword))} />
                    <span className="min-w-0">
                      <span className="block break-words text-sm text-slate-900">{term.keyword}</span>
                      {term.category && <span className="mt-0.5 block break-words text-xs font-medium text-teal-900">{categoryPath(term.category)}</span>}
                      <span className="block text-xs text-slate-600">{term.category?.keyword_zh && `${term.category.keyword_zh} · `}{sources(term)}
                        {term.trend && ` · ${trendLabels[term.trend.status]}`}</span>
                    </span>
                  </label>
                  <div className="flex flex-wrap gap-2">
                    <button type="button" className="btn-light" disabled={disabled} onClick={() => onSingle(term.keyword)}>查商品</button>
                    {canAppend && <button type="button" className="btn-light" disabled={disabled}
                      onClick={() => onGroup([term.keyword], true)}>加到本轮</button>}
                  </div>
                  {(term.sources.length > 0 || term.report) && <details className="basis-full pl-6 text-xs text-slate-600">
                    <summary className="w-fit cursor-pointer">查看依据</summary>
                    {term.report && <Link className="underline" href={reportHref(term.report.id, term.keyword)}>来源报表第 {term.report.row} 行</Link>}
                    {term.category?.basis && <p className="mt-1">{term.category.basis}{term.report?.clicked_category && ` · Amazon 最高点击分类 ${term.report.clicked_category}`}</p>}
                    {term.trend && <div className="mt-1.5">
                      <p>{term.trend.prior_rank != null && term.trend.recent_rank != null
                        ? `前 4 周中位排名 #${term.trend.prior_rank.toLocaleString()} → 近 4 周 #${term.trend.recent_rank.toLocaleString()}`
                        : `有效记录 · 前 4 周 ${term.trend.prior_weeks} 周 · 近 4 周 ${term.trend.recent_weeks} 周`}</p>
                      <ul className="mt-1 flex flex-wrap gap-x-3 gap-y-1">{term.trend.weeks.map(week =>
                        <li key={week.end}>{week.report_id && week.rank != null
                          ? <Link className="underline" title={`来源第 ${week.row} 行`} href={reportHref(week.report_id, term.keyword)}>{week.end.slice(5)} #{week.rank.toLocaleString()}</Link>
                          : `${week.end.slice(5)} 缺数据`}</li>)}</ul>
                    </div>}
                    <ul className="mt-1 space-y-1">
                      {term.sources.map(item => <li key={item.asin}>
                        <a className="break-words underline" href={`https://www.amazon.com/dp/${item.asin}`} target="_blank" rel="noreferrer">
                          {item.brand ? `${item.brand} · ` : ""}{item.asin} {item.title || ""}
                        </a>
                      </li>)}
                    </ul>
                    {term.feedback && <p className="mt-1">{term.feedback.kind === "review" ? "同商品官方评论主题" : "同类目官方退货主题"}
                      {" · "}{term.feedback.topic}{" · "}{term.feedback.entity_id}
                    </p>}
                  </details>}
                </li>;
              })}
            </ul>
          </li>)}
        </ul>
      </>}
  </section>;
}
