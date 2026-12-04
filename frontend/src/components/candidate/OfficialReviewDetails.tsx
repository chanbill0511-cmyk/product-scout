"use client";

import { useMemo, useState } from "react";
import ProductImage from "@/components/product/ProductImage";
import { formatOfficialTopicMetrics } from "@/lib/officialTopicMetrics";
import { OfficialReviewBrief } from "./OfficialReviewBrief";
import { metricText, summaryReferences } from "./officialReviewPresentation";

export type OfficialTopic = {
  topic: string; collection: string; index: number; topic_id?: string; sentiment?: string;
  entity_id: string; entity_type: string; metrics?: Record<string, unknown>; evidence_id: string;
  observed_at: string; historical: boolean; endpoint?: string; subtopics?: string[];
  review_snippets?: { id: string; text: string; subtopic: string }[];
  report_period?: { label?: string; start_date?: string; end_date?: string }[];
};
export type Trend = { evidence_id: string; topic?: string; label?: string; sentiment?: string; observed_at: string;
  points: { start: string; end: string; value: number }[] };
export type TopicRow = {
  id: string; topic: string; label: string; sentiment: string; insight?: string; hypothesis?: string; action?: string;
  snippet_refs?: string[];
  mentions?: number | null; percentage?: number | null; impact?: number | null; historical: boolean;
  orders: string[]; evidence_level?: string; subtopics?: string[]; sources: OfficialTopic[]; trend?: Trend | null;
};
export type Finding = { title: string; observation?: string; hypothesis?: string; action: string; decision?: string; refs: string[]; snippet_refs?: string[]; status?: string; kind?: string; proposed_test_parameters?: boolean; scenario?: string; task?: string };
export type StudySection = "causes" | "scenarios" | "synthesis";
export type CloudInsights = { model: string; generated_at: string; findings: Finding[]; version?: number; sections?: Partial<Record<StudySection, Finding[]>>; partial?: boolean; rejections?: Record<string, number>; omissions?: Record<string, number> };
type BuyerEvidence = { text: string; refs: string[]; snippet_refs: string[] };
export type BuyerClaim = BuyerEvidence & { sentiment: "positive" | "negative"; excerpt: string };
export type BuyerSummary = BuyerEvidence & { claims?: BuyerClaim[] };
export type ReviewProduct = { asin: string; title?: string; brand?: string; class_name?: string; image?: string;
  parents?: string[]; children?: string[]; observed_at?: string; evidence_id?: string;
  price?: { state: string; price_min_usd?: number; price_max_usd?: number; observed_at?: string; source_evidence_id?: string } };
export type OfficialReport = {
  asin: string; marketplace: string; snapshot_id: string; summary: string; product?: ReviewProduct;
  topics?: TopicRow[]; disagreements?: { positive: TopicRow; negative: TopicRow }[]; trends?: Trend[];
  insights?: { issues: Finding[]; contexts: Finding[]; combined: Finding[]; snippets?: Finding[] }; statuses: Record<string, string>;
  buyer_summary?: BuyerSummary | null;
  snippet_analysis?: { available: number; analyzed: number; pending: boolean };
};
const sign = (value?: string) => value === "negative" ? "负向" : "正向";
const usd = (value: number) => new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(value);
const card = "min-w-0 rounded-xl border border-slate-200 bg-white p-4";
const stateText: Record<string, string> = { observed: "已取得", historical: "历史观察", empty: "官方未返回", unavailable: "待核对" };
export const evidenceLabels: Record<string, string> = { review_topics: "提及量榜", review_impact: "评分影响榜", review_trends: "商品趋势", return_topics: "类目退货" };

export function quoteLabel(product?: ReviewProduct) {
  const price = product?.price;
  if (!price || price.price_min_usd == null || !["observed", "historical"].includes(price.state)) return "待核对";
  return usd(price.price_min_usd) + (price.price_max_usd != null && price.price_max_usd !== price.price_min_usd ? "–" + usd(price.price_max_usd) : "");
}

export function ProductOverview({ product, asin, image, evidence }: { product?: ReviewProduct; asin: string; image?: string | null; evidence?: () => void }) {
  const price = product?.price;
  const picture = product?.image || image;
  const quote = quoteLabel(product);
  return <section className={`${card} flex flex-wrap items-center gap-4`} aria-label="商品概况">
    {picture && <ProductImage url={picture} source="amazon" title="Amazon 目录商品主图" className="h-20 w-20" />}
    <div className="min-w-0 flex-1 basis-64">
      <h3 className="break-words text-base font-semibold">{product?.title || `ASIN ${asin}`}</h3>
      <p className="mt-1 text-xs text-slate-600">{[product?.brand, product?.class_name, "Amazon 美国站", asin].filter(Boolean).join(" · ")}</p>
      {product?.parents?.length ? <p className="mt-1 break-words text-xs text-slate-600">父 ASIN　{product.parents.join("、")}</p> : null}
    </div>
    <dl className="grid flex-1 basis-72 grid-cols-2 gap-3 text-sm">
      <div><dt className="text-xs text-slate-600">美国站新品观察报价</dt><dd className="font-semibold">{quote}</dd>
        {quote !== "待核对" && <dd className="text-xs text-slate-500">{price?.state === "historical" && "历史 · "}{price?.observed_at?.slice(0, 10)} · 不含运费</dd>}</div>
      <div><dt className="text-xs text-slate-600">目录已确认子体</dt><dd className="font-semibold">{product?.children?.length ? `${product.children.length} 个` : "待核对"}</dd></div>
      {product?.observed_at && <div><dt className="text-xs text-slate-600">目录观察日期</dt><dd>{product.observed_at.slice(0, 10)}</dd></div>}
    </dl>
    {evidence && <button className="text-xs font-medium text-teal-800 underline" type="button" onClick={evidence}>查看商品依据</button>}
  </section>;
}

function Source({ item, selected }: { item: OfficialTopic; selected?: string[] }) {
  const snippets = item.review_snippets || [];
  const linked = selected?.length ? snippets.filter(snippet => selected.includes(snippet.id)) : [];
  const type = item.endpoint === "item_review_topics_impact" ? "评分影响榜" : item.collection === "return_topics" ? "类目退货" : "提及量榜";
  return <div className="break-words border-t border-slate-100 py-2 text-xs text-slate-700">
    <p>{type} · {item.entity_type === "asin" ? "商品" : "类目节点"} {item.entity_id} · 记录 {item.index + 1} · {item.observed_at.slice(0, 10)}{item.historical && " · 历史"}</p>
    {item.report_period?.map((period, index) => <p key={index}>{period.label || [period.start_date, period.end_date].map(day => day?.slice(0, 10)).filter(Boolean).join(" 至 ")}</p>)}
    {Object.entries(item.metrics || {}).flatMap(([entity, value]) => formatOfficialTopicMetrics(entity, value)).map((line, index) => <p key={index}>{line}</p>)}
    {!!item.subtopics?.length && <p>官方子主题 · {item.subtopics.join(" · ")}</p>}
    <p>证据 {item.evidence_id}</p>
    {!!snippets.length && <details className="mt-2" open={linked.length > 0 || undefined}>
      <summary className="cursor-pointer text-teal-800">
        {linked.length ? `本判断引用 ${linked.length} 段` : `Amazon 返回的评论片段 · ${snippets.length} 段`}
      </summary>
      <ul className="mt-2 space-y-2">{(linked.length ? linked : snippets).map(snippet => <li key={snippet.id} className="border-l-2 border-teal-100 pl-2">
        {snippet.subtopic && <p className="font-medium">{snippet.subtopic}</p>}
        <p lang="en">{snippet.text}</p>
      </li>)}</ul>
    </details>}
  </div>;
}

export function TopicBoards({ report, evidence, printing }: { report: OfficialReport; evidence?: (ids: string[]) => void; printing?: boolean }) {
  const [order, setOrder] = useState<"mentions" | "impact">("mentions");
  const rows = report.topics || [];
  const byMetric = (row: TopicRow) => order === "mentions" ? row.mentions : row.impact == null ? undefined : Math.abs(row.impact);
  const active = rows.filter(row => !row.historical);
  const max = Math.max(1, ...active.map(row => byMetric(row) ?? 0));
  return <section className="space-y-3">
    <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="text-lg font-semibold">用户反馈分布</h3>
      {!printing && <label className="flex items-center gap-2 text-xs">排序<select className="field" value={order} onChange={event => setOrder(event.target.value === "impact" ? "impact" : "mentions")}>
        <option value="mentions">提及量</option><option value="impact">评分影响绝对值</option>
      </select></label>}</div>
    <p className="text-xs text-slate-600">条长使用同一{order === "mentions" ? "提及量" : "评分影响绝对值"}尺度。占比为 Amazon 返回的主题口径。</p>
    <div className="grid gap-4 lg:grid-cols-2">
      {["positive", "negative"].map(direction => <section className={card} key={direction}>
        <h4 className="mb-2 font-semibold">{direction === "positive" ? "正向主题" : "负向主题"}</h4>
        <ul className="divide-y divide-slate-100">
          {rows.filter(row => row.sentiment === direction).sort((a, b) => Number(a.historical) - Number(b.historical) ||
            (byMetric(b) ?? -1) - (byMetric(a) ?? -1)).map(row => <li key={row.id} className="space-y-1 py-2">
              <div className="flex flex-wrap items-start justify-between gap-1">
                <span className="text-sm font-medium">{row.label}{row.historical && <small className="ml-1 text-amber-800">历史</small>}</span>
                {evidence && <button type="button" onClick={() => evidence([row.id])} className="text-xs text-teal-800 underline">查看依据</button>}
              </div>
              <p className="text-xs text-slate-600">{metricText(row)}</p>
              {row.subtopics?.length ? <p className="break-words text-xs text-slate-500">官方子主题 · {row.subtopics.slice(0, 3).join(" · ")}</p> : null}
              {!row.historical && byMetric(row) != null && <div aria-hidden="true" className="h-1 rounded bg-slate-100">
                <div className={`h-full rounded ${direction === "positive" ? "bg-teal-600" : "bg-rose-400"}`} style={{ width: `${Math.min(100, (byMetric(row) || 0) / max * 100)}%` }} />
              </div>}
            </li>)}
        </ul>
        {!rows.some(row => row.sentiment === direction) && <p className="text-sm text-slate-500">官方未返回该方向的主题。</p>}
      </section>)}
    </div>
  </section>;
}

export function DeepFindings({ report, cloud, evidence }: { report: OfficialReport; cloud?: CloudInsights | null; evidence?: (ids: string[], snippets?: string[]) => void }) {
  const hasCloudBrief = (cloud?.version === 2 || cloud?.version === 3) && cloud.findings.length > 0;
  const blocks: [string, Finding[]][] = [
    ...(report.insights?.snippets?.length ? [["本机片段分析", report.insights.snippets] as [string, Finding[]]] : []),
    ["跨主题选品判断", report.insights?.combined || []],
    ["常见问题与验样推论", report.insights?.issues || []],
    ["使用情境与阶段线索", report.insights?.contexts || []],
  ];
  if (cloud && !hasCloudBrief) blocks.push([`历史云端验样建议 · ${cloud.model}`, cloud.findings]);
  const localFindings = <div className="space-y-4">
    {blocks.map(([title, list]) => <section key={title} className={card}>
      <h3 className="font-semibold">{title}</h3>
      {!list.length && <p className="mt-1 text-sm text-slate-500">当前证据不足以生成这部分判断。</p>}
      <ul className="mt-2 divide-y divide-slate-100">{list.map((item, index) => <li key={index} className="space-y-1 break-words py-2 text-sm">
        <p className="font-medium">{item.title}{(item.status || item.kind) && <span className="ml-2 text-xs font-normal text-amber-800">{item.status || item.kind}</span>}</p>
        {item.observation && <p>{item.observation}</p>}
        {item.hypothesis && <p className="text-slate-600">待验证解释　{item.hypothesis}</p>}
        {item.action && <p className="text-teal-900">怎么验　{item.action}</p>}
        {item.decision && <p className="font-medium">验完怎么决定　{item.decision}</p>}
        {item.proposed_test_parameters && <p className="text-xs text-slate-600">以上数值为 AI 建议的验样条件。</p>}
        {evidence ? <button type="button" className="text-xs text-teal-800 underline" onClick={() => evidence(item.refs, item.snippet_refs)}>
          {item.snippet_refs?.length ? "查看引用片段" : "查看依据"}</button> :
          <p className="text-xs text-slate-600">依据　{item.refs.flatMap(id => {
            const row = report.topics?.find(topic => topic.id === id);
            return row ? row.sources.map(source => `${row.label}（${sign(row.sentiment)}） ${source.evidence_id}#${source.index + 1}`) : [];
          }).join("；") || "待核对"}</p>}
      </li>)}</ul>
    </section>)}
    <section className={card}><h3 className="font-semibold">正负分歧</h3>
      {report.disagreements?.length ? <ul className="mt-2 divide-y divide-slate-100">{report.disagreements.map(({ positive, negative }) =>
        <li className="py-2 text-sm" key={positive.id}>
          <p className="font-medium">{positive.label}</p>
          <p className="mt-1 text-xs text-teal-800">正向 · {metricText(positive)}</p>
          <p className="mt-1 text-xs text-rose-800">负向 · {metricText(negative)}</p>
          {evidence && <button type="button" className="mt-2 text-xs text-teal-800 underline" onClick={() => evidence([positive.id, negative.id])}>核对正反依据</button>}
        </li>)}</ul> : <p className="mt-1 text-sm text-slate-500">当前未观察到同名主题的正负记录。</p>}
    </section>
  </div>;
  return <section className="space-y-4">
    {hasCloudBrief && <OfficialReviewBrief report={report} cloud={cloud} evidence={evidence} />}
    {hasCloudBrief ? <details className="review-evidence-group">
      <summary>本机分析与正负分歧</summary>
      <div className="mt-3">{localFindings}</div>
    </details> : localFindings}
  </section>;
}

export function trendPeriods(series: Trend) {
  const dateValue = (date: string) => {
    const parts = date.slice(0, 7).split("-").map(Number);
    return parts[0] * 12 + parts[1] - 1;
  };
  const points = series.points;
  if (!points.length) return [];
  const first = dateValue(points[0].start), last = dateValue(points[points.length - 1].start);
  if (!Number.isInteger(first) || !Number.isInteger(last) || last - first > 11 || last < first ||
      new Set(points.map(point => dateValue(point.start))).size !== points.length)
    return points.map(point => ({ month: point.start, ...point }));
  const byMonth = new Map(points.map(point => [dateValue(point.start), point]));
  return Array.from({ length: last - first + 1 }, (_, index) => {
    const value = first + index;
    const month = `${Math.floor(value / 12)}-${String(value % 12 + 1).padStart(2, "0")}`;
    return { month, ...byMonth.get(value) };
  });
}

export function TrendsAndReturns({ report, returns, printing = false }: { report: OfficialReport; returns: OfficialTopic[]; printing?: boolean }) {
  const [selected, setSelected] = useState(0);
  const series = report.trends || [];
  return <section className="space-y-4">
    <div className={card}>
      <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="font-semibold">商品主题趋势</h3>
        {!printing && series.length > 1 && <label className="flex items-center gap-2 text-xs">主题<select className="field" value={selected}
          onChange={event => setSelected(Number(event.target.value))}>{series.map((row, index) =>
            <option key={index} value={index}>{row.label || row.topic} · {sign(row.sentiment)}</option>)}</select></label>}</div>
      {!series.length && <p className="mt-2 text-sm text-slate-600">{stateText[report.statuses.review_trends] || "待核对"}。</p>}
      {(printing ? series : series.slice(Math.min(selected, Math.max(0, series.length - 1)), Math.min(selected, Math.max(0, series.length - 1)) + 1))
        .map(row => <div className="mt-3 break-inside-avoid border-t border-slate-100 pt-2" key={`${row.evidence_id}:${row.topic}:${row.sentiment}`}>
          <p className="text-sm font-medium">{row.label || row.topic} · {sign(row.sentiment)} · 官方主题出现占比</p>
          <ul className="mt-2 flex flex-wrap gap-2">{trendPeriods(row).map((point, index) => <li className="min-w-[94px] flex-1 rounded bg-slate-50 p-2 text-xs" key={index}>
            <p>{point.month}</p>
            <p className="my-1 font-semibold">{point.value != null ? `${point.value}%` : "本期未返回"}</p>
            {point.value != null && <><div className="h-1 rounded bg-slate-200"><div className="h-full rounded bg-teal-600" style={{ width: `${point.value}%` }} /></div>
              <p className="mt-1 text-slate-600">{point.start} 至 {point.end}</p></>}
          </li>)}</ul>
          <p className="mt-2 break-words text-xs text-slate-600">证据 {row.evidence_id}</p>
        </div>)}
    </div>
    <section className={card}><h3 className="font-semibold">类目退货线索</h3>
      <p className="mt-1 text-xs text-slate-600">适用范围为类目节点。用于补充样品核验清单。</p>
      {returns.length ? returns.map(row => <div className="mt-2" key={`${row.evidence_id}:${row.index}`}><p className="text-sm font-medium">{row.topic}</p><Source item={row} /></div>) :
        <p className="mt-2 text-sm text-slate-600">{stateText[report.statuses.return_topics] || "待核对"}。</p>}
    </section>
  </section>;
}

export function OfficialSources({ report, filter, snippets, clearFilter }: { report: OfficialReport; filter: string[]; snippets: string[]; clearFilter?: () => void }) {
  const active = useMemo(() => (report.topics || []).filter(row => !filter.length || filter.includes(row.id)), [report.topics, filter]);
  return <section className="space-y-3">
    <div className="flex flex-wrap gap-3 text-xs text-slate-600" aria-label="证据覆盖">{Object.entries(evidenceLabels).map(([key, label]) =>
      <span key={key}>{label} · {stateText[report.statuses[key]] || "待核对"}</span>)}</div>
    {!filter.length && <section className={card}><h4 className="font-semibold">商品概况来源</h4>
      {report.product?.evidence_id ? <p className="break-words text-sm">Amazon 目录 · {report.product.observed_at?.slice(0, 10)} · 证据 {report.product.evidence_id}</p> :
        <p className="text-sm text-slate-600">当前未取得目录依据。</p>}
      {report.product?.price?.source_evidence_id && <p className="break-words text-sm">新品报价 · {report.product.price.observed_at?.slice(0, 10)} · 证据 {report.product.price.source_evidence_id}</p>}
    </section>}
    {filter.length > 0 && clearFilter && <button type="button" className="text-xs text-teal-800 underline" onClick={clearFilter}>查看全部依据</button>}
    <div className="grid gap-3 lg:grid-cols-2">
      {active.map(row => <section key={row.id} className={card}>
        <h4 className="font-semibold">{row.label} · {sign(row.sentiment)}</h4>
        <p className="mt-1 text-xs">{row.topic} · {metricText(row)}</p>
        {row.sources.map(item => <Source item={item} selected={snippets} key={`${item.evidence_id}:${item.index}`} />)}
      </section>)}
    </div>
  </section>;
}

export function BuyerSummarySources({ report, claims, showAll }: { report: OfficialReport; claims: BuyerClaim[]; showAll: () => void }) {
  return <section className="space-y-3" aria-label="摘要原文依据">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h3 className="font-semibold">摘要原文依据</h3>
      <button type="button" className="text-xs text-teal-800 underline" onClick={showAll}>查看全部官方依据</button>
    </div>
    {claims.map(claim => <section key={claim.sentiment} className={card}>
      <h4 className="mb-2 text-sm font-semibold">{claim.text}</h4>
      {summaryReferences(report, claim).map(({ topic, source, snippet }) =>
        <div key={snippet.id} className="break-words border-t border-slate-100 py-2 text-sm">
          <blockquote lang="en">{snippet.text}</blockquote>
          <p className="mt-1 text-xs text-slate-600">
            {topic.label} · {sign(topic.sentiment)} · {source.observed_at.slice(0, 10)} · 证据 {source.evidence_id}#{source.index + 1}
          </p>
        </div>)}
    </section>)}
  </section>;
}
