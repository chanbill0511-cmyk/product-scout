"use client";

import { useEffect, useId, useRef, useState } from "react";
import { ArrowRight, MessageSquare, Sparkles } from "lucide-react";
import CloudReviewAnalysis from "@/components/candidate/CloudReviewAnalysis";
import type { FindingSelection } from "@/components/candidate/CloudReviewReportView";
import OfficialReviewCloud from "./OfficialReviewCloud";
import { BuyerSummarySources, DeepFindings, OfficialSources, ProductOverview, TopicBoards, TrendsAndReturns, evidenceLabels,
  type BuyerClaim, type CloudInsights, type OfficialReport, type OfficialTopic } from "./OfficialReviewDetails";
import { BuyerFeedbackOverview } from "./OfficialReviewBrief";
import { officialReviewMarkdown } from "./officialReviewExport";
import { cloudLead } from "./officialReviewPresentation";
import { apiFetch, apiRequest } from "@/lib/api";
import { formatOfficialTopicMetrics } from "@/lib/officialTopicMetrics";
import { jobPath, opportunityError, useDiscoveryJob } from "@/lib/useDiscoveryJob";

const path = "/api/v1/review-analyzer/official";
type Topic = OfficialTopic;
type Review = { snapshot_id: string; archived: boolean; topics: Topic[]; statuses: Record<string, string>; errors: Record<string, string> };
type TopicSelection = { snapshot_id: string; component_key: string; collection: string; index: number; topic_id?: string };
type ReportRow = {
  id: string; label: string; topic: string; insight?: string; hypothesis?: string; action?: string;
  mentions?: number | null; percentage?: number | null; impact?: number | null; historical: boolean;
  priority: string[]; orders: string[]; sources: Topic[]; selection: TopicSelection;
  evidence_level?: "observed" | "limited" | "unknown" | "historical";
  trend?: { evidence_id: string; observed_at: string; points: { start: string; end: string; value: number }[] } | null;
};
type Report = OfficialReport & {
  local_running?: boolean;
  snippet_coverage?: { returned?: number | null; cloud_signals?: number; entries: { id: string; topic_id: string; status: "cited" | "read" | "waiting" | "excluded" }[] };
  snapshot_id: string; report_id: string; mode: "rules" | "ai"; model?: string; model_state?: string;
  generated_at?: string; summary: string; strengths: ReportRow[]; pain_points: ReportRow[];
  listing_schema_status?: string; statuses: Record<string, string>; can_generate: boolean; available_topics: number;
};
type ResearchJob = { job_id: string; status: string; phase?: string; result_available?: boolean; operation?: string; parameters?: { asins?: string[] }; error_code?: string; binding_status?: string };
type Scope = { asin: string; opportunity_id?: string; catalog_job_id?: string; job_id?: string };
type Common = { asin: string; onClose?: () => void };
const sections = { overview: "买家反馈", dimensions: "评价主题", insights: "验证建议与洞察", trends: "趋势与类目", evidence: "证据依据" } as const;
type Section = keyof typeof sections;
const sectionKeys = Object.keys(sections) as Section[];
type Adopt = (topic: TopicSelection, hypothesis?: string) => void;
const checking = (job?: ResearchJob) => Boolean(job && (["queued", "running"].includes(job.status) ||
  job.phase === "binding" || job.phase === "collected" && job.result_available && ["succeeded", "partial"].includes(job.status)));
const errors: Record<string, string> = {
  HTTP_401: "Amazon 授权失效", HTTP_403: "Amazon 未授权此研究", HTTP_429: "Amazon 查询限流",
  HTTP_400: "Amazon 无法查询此 ASIN，请核对美国站子体 ASIN",
  HTTP_404: "Amazon 未找到商品反馈，请核对美国站 ASIN",
  INTEGRATION_BUDGET_EXHAUSTED: "当日 Amazon 调用额度已用完", CANCELLED: "查询已取消",
  PROCESS_INTERRUPTED: "任务因服务重启中断", REVISION_CONFLICT: "机会有更新，所取主题尚未归档",
};
function isSelected(first: TopicSelection, second: TopicSelection) {
  return first.snapshot_id === second.snapshot_id && first.component_key === second.component_key &&
    first.collection === second.collection && first.index === second.index;
}
function Evidence({ topic, scoped = false }: { topic: Topic; scoped?: boolean }) {
  const metrics = Object.entries(topic.metrics || {}).filter(([entity]) => !scoped || entity === topic.entity_type);
  return <div className="min-w-0 space-y-1 border-t border-slate-100 py-2 text-xs text-slate-600">
    <p className="break-words font-medium text-slate-800">{topic.topic} · {topic.entity_type === "asin" ? "商品" : "类目节点"} {topic.entity_id}</p>
    <p>{topic.endpoint === "item_review_topics_impact" ? "评分影响排序" : topic.collection === "review_topics" ? "提及量排序" : "类目退货"} · {topic.observed_at.slice(0, 10)}{topic.historical && " · 历史"}</p>
    {Array.isArray(topic.report_period) && topic.report_period.map((period, index) => <p key={index}>{period.label || [period.start_date, period.end_date].filter(Boolean).join(" 至 ")}</p>)}
    {metrics.flatMap(([entity, value]) => formatOfficialTopicMetrics(entity, value)).map((line, index) => <p key={index}>{line}</p>)}
    <p className="break-all">证据 {topic.evidence_id}</p>
  </div>;
}

function ReportGroup({ title, rows, adopt, selected }: { title: string; rows: ReportRow[]; adopt?: Adopt; selected: TopicSelection[] }) {
  return <section className="review-topic-group min-w-0 overflow-hidden rounded-xl border border-slate-200 bg-white">
    <h4 className="border-b border-slate-100 px-4 py-3 text-base font-semibold text-slate-900">{title}</h4>
    {!rows.length && <p className="p-4 text-xs text-slate-600">当前证据未覆盖此项。</p>}
    <ul className="divide-y divide-slate-100">
      {rows.map(row => <li key={row.id} className="space-y-2 p-4 text-xs">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <p className="break-words text-sm font-semibold text-slate-900">{row.label}</p>
          {row.historical && <span className="text-amber-800">历史观察</span>}
          {row.evidence_level === "limited" && <span className="rounded bg-amber-50 px-1.5 py-0.5 text-amber-900">少量提及 · 待观察</span>}
          {row.evidence_level === "unknown" && <span className="text-amber-800">提及量待核对</span>}
          {row.priority.map(label => <span className="rounded bg-teal-50 px-1.5 py-0.5 text-teal-900" key={label}>{label}</span>)}
        </div>
        <p className="text-slate-600">
          {[row.mentions != null && `提及 ${row.mentions} 次`, row.percentage != null && `占比 ${row.percentage}%`,
            row.impact != null && `评分影响 ${row.impact}`].filter(Boolean).join(" · ") || "官方未提供此主题的商品指标"}
        </p>
        {row.action && <p className="rounded-lg bg-slate-50 p-2.5 leading-relaxed text-slate-700"><b>样品核验</b>　{row.action}</p>}
        {(row.insight || row.hypothesis) && row.evidence_level !== "limited" && row.evidence_level !== "unknown" &&
          <details className="text-slate-700"><summary className="cursor-pointer">{row.insight ? "展开买家原文" : "查看待验证方向"}</summary>
            {row.insight && <p className="mt-1 leading-relaxed">{row.insight}</p>}
            {row.hypothesis && <p className="mt-1 leading-relaxed">待验证方向　{row.hypothesis}</p>}
          </details>}
        {!!row.trend?.points.length && <details className="text-teal-800">
          <summary className="cursor-pointer">查看已返回的 {row.trend.points.length} 期主题趋势</summary>
          <ul className="mt-1 space-y-1 text-slate-600">{row.trend.points.map(point => <li key={point.start}>{point.start} 至 {point.end} · {point.value}%</li>)}</ul>
          <p className="mt-1 break-all text-slate-600">证据 {row.trend.evidence_id}</p>
        </details>}
        <details className="text-primary-700"><summary className="cursor-pointer">展开官方证据{row.orders.length > 1 && " · 两种排序"}</summary>
          {row.sources.map(source => <Evidence key={source.evidence_id} topic={source} scoped />)}
        </details>
        {adopt && !row.historical && (selected.some(item => isSelected(item, row.selection)) ?
          <p className="text-teal-800">已加入方案草稿</p> :
          <button type="button" className="inline-flex items-center gap-1 font-medium text-primary-700 underline" onClick={() => adopt(row.selection, row.action || row.hypothesis)}>加入方案草稿 <ArrowRight size={12} /></button>)}
      </li>)}
    </ul>
  </section>;
}

function ReviewPanel({ asin, onClose, scope, pending, actionError, actions, collect, intentKey, kickoff = 0, onAdopt, selectedTopics = [], productImage, inOpportunity = false, onCloudAdopt, selectedCloud }: Common & {
  productImage?: string | null; inOpportunity?: boolean;
  onCloudAdopt?: (item: FindingSelection) => void; selectedCloud?: FindingSelection[];
  scope: Scope | null; pending: boolean; actionError?: string; actions?: React.ReactNode; collect: () => Promise<void>;
  intentKey: string; kickoff?: number; onAdopt?: Adopt; selectedTopics?: TopicSelection[];
}) {
  const [review, setReview] = useState<Review | null>(null);
  const [report, setReport] = useState<Report | null>(null);
  const [cloud, setCloud] = useState<CloudInsights | null>(null);
  const [sourceFilter, setSourceFilter] = useState<string[]>([]);
  const [snippetFilter, setSnippetFilter] = useState<string[]>([]);
  const [summaryClaims, setSummaryClaims] = useState<BuyerClaim[]>([]);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState("");
  const [readError, setReadError] = useState("");
  const [reading, setReading] = useState(Boolean(scope));
  const [generating, setGenerating] = useState(false);
  const [intent, setIntent] = useState<{ after: string } | null>(null);
  const [retry, setRetry] = useState(0);
  const [section, setSection] = useState<Section>("overview");
  const tabId = useId();
  const localAI = useRef<AbortController | null>(null);
  const seenKickoff = useRef(0);
  const currentIntent = useRef(intent);
  currentIntent.current = intent;
  const scopeKey = scope ? JSON.stringify(scope) : "";

  const remember = (value: { after: string } | null) => {
    setIntent(value);
    try {
      if (value) sessionStorage.setItem(intentKey, JSON.stringify(value));
      else sessionStorage.removeItem(intentKey);
    } catch { /* Current page can retain the request in memory. */ }
  };
  useEffect(() => {
    try {
      const value = JSON.parse(sessionStorage.getItem(intentKey) || "null");
      if (value && typeof value.after === "string") setIntent(value);
    } catch { /* Ignore an older session. */ }
  }, [intentKey]);
  useEffect(() => {
    const abort = new AbortController();
    setReadError("");
    setReading(Boolean(scopeKey));
    if (!scopeKey) return;
    const params = new URLSearchParams(JSON.parse(scopeKey));
    apiRequest<{ review: Review | null; report: Report | null; insights?: CloudInsights | null }>(`${path}?${params}`, { signal: abort.signal })
      .then(result => {
        if (!abort.signal.aborted) {
          setReview(result.review);
          setReport(result.report);
          setCloud(result.insights || null);
          setSourceFilter([]);
          setSnippetFilter([]);
          setSummaryClaims([]);
        }
      })
      .catch(error => { if (!abort.signal.aborted) setReadError(opportunityError(error, "暂时无法读取此 ASIN 的证据与报告。")); })
      .finally(() => { if (!abort.signal.aborted) setReading(false); });
    return () => abort.abort();
  }, [scopeKey, retry]);
  useEffect(() => () => localAI.current?.abort(), []);

  const localRunning = report?.local_running;
  useEffect(() => {
    if (!scopeKey || !localRunning) return;
    const abort = new AbortController();
    const params = new URLSearchParams(JSON.parse(scopeKey));
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const data = await apiRequest<{ report: Report }>(`${path}?${params}`, { signal: abort.signal });
        if (abort.signal.aborted) return;
        setReport(data.report);
        if (data.report?.local_running) timer = setTimeout(poll, 2600);
        else if (data.report?.snippet_analysis?.pending) setReadError("仍有未读取的片段，可继续分析当前归档。");
      } catch {
        if (!abort.signal.aborted) {
          setReport(previous => previous && { ...previous, local_running: false });
          setReadError("暂时无法读取本地分析进度。可重读证据确认后台结果。");
        }
      }
    }
    timer = setTimeout(poll, 1500);
    return () => { abort.abort(); clearTimeout(timer); };
  }, [scopeKey, localRunning]);

  async function generate(activeReport: Report) {
    if (!scope || localAI.current || activeReport.local_running) return;
    if (activeReport.mode === "ai" && !activeReport.snippet_analysis?.pending) { remember(null); return; }
    const controller = new AbortController();
    localAI.current = controller;
    setGenerating(true);
    setReadError("");
    try {
      const data = await apiRequest<Report>(`${path}/report?background=true`, {
        method: "POST", body: JSON.stringify({ ...scope, snapshot_id: activeReport.snapshot_id }), signal: controller.signal,
      });
      if (!controller.signal.aborted) {
        setReport(data);
      }
    } catch {
      if (!controller.signal.aborted) setReadError("AI 报告暂未完成，仍可查看已取得的证据并从同一快照重试。");
    } finally {
      if (localAI.current === controller) localAI.current = null;
      if (!controller.signal.aborted) { setGenerating(false); remember(null); }
    }
  }

  async function begin(recheck = false) {
    if (reading || pending || localAI.current) return;
    if (!recheck && report?.mode === "ai" && !report.snippet_analysis?.pending) return;
    if (scope && report?.can_generate && !recheck) {
      remember({ after: "" });
      void generate(report);
      return;
    }
    remember({ after: report?.snapshot_id || "" });
    try { await collect(); }
    catch { remember(null); }
  }

  useEffect(() => {
    if (!kickoff || kickoff === seenKickoff.current || pending || reading || generating) return;
    seenKickoff.current = kickoff;
    if (!currentIntent.current) void begin();
  }, [kickoff, pending, reading, generating, scopeKey, report]);
  useEffect(() => {
    if (!intent || pending || reading || generating) return;
    if (actionError && (!report || report.snapshot_id === intent.after)) { remember(null); return; }
    if (report?.can_generate && report.snapshot_id !== intent.after && report.snapshot_id === review?.snapshot_id) {
      void generate(report);
    } else if (review?.snapshot_id && report?.snapshot_id === review.snapshot_id && review.snapshot_id !== intent.after) {
      remember(null);
    }
  }, [intent, pending, reading, generating, report, review, actionError, scopeKey]);

  const returnTopics = review?.topics.filter(item => item.collection === "return_topics") || [];
  const busy = pending || reading || generating;
  const dates = review?.topics.filter(topic => topic.entity_type === "asin" && topic.entity_id === asin)
    .map(topic => topic.observed_at.slice(0, 10)).sort() || [];
  const observed = dates[0] === dates[dates.length - 1] ? dates[0] : `${dates[0]} 至 ${dates[dates.length - 1]}`;
  const strengths = report?.strengths || [];
  const issues = report?.pain_points || [];
  const cloudPriority = cloudLead(cloud);
  const leadDecision = cloudPriority || report?.insights?.combined?.find(item => item.decision);
  const adoption = review?.archived ? onAdopt : undefined;
  const changeSection = (next: Section) => {
    setSection(next);
    document.getElementById(`${tabId}-tab-${next}`)?.focus();
  };
  const showEvidence = (ids: string[] = [], snippets: string[] = [], claims: BuyerClaim[] = []) => {
    setSourceFilter(ids);
    setSnippetFilter(snippets);
    setSummaryClaims(claims);
    changeSection("evidence");
  };
  async function download(format: "md" | "pdf") {
    if (!report || exporting) return;
    const markdown = officialReviewMarkdown(report, returnTopics, cloud);
    const analyzed = cloud?.version === 2 || cloud?.version === 3;
    setExportError("");
    if (format === "pdf") setExporting(true);
    try {
      const file = format === "md" ? new Blob([markdown], { type: "text/markdown;charset=utf-8" }) :
        await apiFetch(path + "/export/pdf", {
          method: "POST", body: JSON.stringify({ asin, cloud: analyzed, markdown }),
        }).then(response => response.blob());
      if (format === "pdf" && file.type !== "application/pdf") throw new Error("Unexpected PDF response");
      const url = URL.createObjectURL(file);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `ProductScout-${analyzed ? "deepseek" : "official"}-review-${asin}.${format}`;
      document.body.append(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch {
      setExportError("导出失败，稍后可再次下载。");
    } finally {
      if (format === "pdf") setExporting(false);
    }
  }
  return <section id="opportunity-feedback" tabIndex={-1} className="review-reader min-w-0" aria-label={`官方评论分析 ${asin}`}>
    <header className="space-y-3">
      {!inOpportunity && <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="flex items-center gap-2 text-lg font-semibold"><MessageSquare size={17} className="text-teal-700" />官方评论深度报告</h3>
        {onClose && <button type="button" onClick={onClose} className="btn-light">收起评论分析</button>}
      </div>}
      <div className="review-meta">
        <p>ASIN {asin} · Amazon 美国站{review?.archived && " · 已归档至此机会"}</p>
        {observed && <p>商品主题观察于 {observed}</p>}
      </div>
      {report && <div className="text-xs text-slate-600">
        <p>商品评论主题 {report.statuses.review_topics === "observed" ? "已取得" : "暂无当前证据"} · 片段为 Amazon 节选，不能推算全部评论。</p>
        {report.listing_schema_status === "unresolved" && <p className="mt-1 text-amber-800">上架条件尚未全部解析，请在卖家后台核对。已取得的买家反馈仍可查看。</p>}
      </div>}
      <ProductOverview product={report?.product} asin={asin} image={productImage} evidence={report ? () => showEvidence() : undefined} />
      <div className="review-tools">
        {report && <div role="tablist" aria-label="评论报告内容" className="review-tabs">
          {sectionKeys.map((key, index) => <button key={key} type="button" role="tab" id={`${tabId}-tab-${key}`}
            aria-selected={section === key} aria-controls={`${tabId}-panel-${key}`} tabIndex={section === key ? 0 : -1}
            onClick={() => { if (key === "evidence") showEvidence(); else setSection(key); }} onKeyDown={event => {
              let target: Section;
              if (event.key === "ArrowLeft") target = sectionKeys[(index + sectionKeys.length - 1) % sectionKeys.length];
              else if (event.key === "ArrowRight") target = sectionKeys[(index + 1) % sectionKeys.length];
              else if (event.key === "Home") target = sectionKeys[0];
              else if (event.key === "End") target = sectionKeys[sectionKeys.length - 1];
              else return;
              event.preventDefault();
              if (target === "evidence") showEvidence(); else changeSection(target);
            }}>{sections[key]}</button>)}
        </div>}
        {report && scope && <div className="review-cloud"><OfficialReviewCloud key={report.snapshot_id} scope={scope}
          snapshot={report.snapshot_id} cloud={cloud} onLocal={() => changeSection("insights")}
          onResult={data => { setCloud(data); changeSection("insights"); }} /></div>}
      </div>
      <div className="review-model-actions">
        {report && <span className="flex items-center gap-2 text-xs font-medium text-teal-800">
          {report.mode === "ai" && <Sparkles size={14} />}{report.mode === "ai" ? "本机分析 · 官方证据" : "官方证据快览"}
          {report.model && ` · ${report.model}`}{report.model_state === "partial" && " · 已保留可核对的内容"}
        </span>}
        <div className="flex flex-wrap items-center gap-2">
          {(report?.mode !== "ai" || report.snippet_analysis?.pending && report.can_generate || localRunning) && <button type="button" className="btn-dark" disabled={busy || localRunning} onClick={() => void begin()}>
            {generating || localRunning ? "正在整理本地分析…" : report?.snippet_analysis?.pending ? "用已归档片段生成本地分析" :
              report?.model_state === "unavailable" ? "重试 AI 分析" : "生成评论分析"}
          </button>}
          {report && <button type="button" className="review-recheck" disabled={busy} onClick={() => void begin(true)}>重新核对官方证据</button>}
          {report && <><button type="button" className="btn-light" disabled={reading || exporting} onClick={() => void download("md")}>
            {cloud?.version === 2 || cloud?.version === 3 ? "导出 DeepSeek 报告" : "导出本机报告"} · Markdown</button>
            <button type="button" className="btn-light" disabled={reading || exporting} onClick={() => void download("pdf")}>
              {exporting ? "正在生成 PDF…" : "下载 PDF"}</button></>}
          {actions}
        </div>
      </div>
      {!!report?.snippet_analysis?.available && <details className="text-xs text-slate-600">
        <summary className="cursor-pointer">评论证据覆盖 · {report.snippet_coverage?.returned != null && `官方返回 ${report.snippet_coverage.returned} 次 · `}去重 {report.snippet_analysis.available} 段 · 本机读取 {report.snippet_analysis.analyzed} 段
          {report.snippet_coverage?.cloud_signals != null && ` · 云端预览 ${report.snippet_coverage.cloud_signals} 条线索`}</summary>
        <ul className="mt-2 flex max-h-40 flex-wrap gap-2 overflow-auto">{report.snippet_coverage?.entries.map((entry, index) =>
          <li key={entry.id}><button type="button" className="rounded border border-slate-200 px-2 py-1 underline" onClick={() => showEvidence([entry.topic_id], [entry.id])}>
            片段 {index + 1} · {entry.status === "cited" ? "已引用" : entry.status === "read" ? "已读取" : entry.status === "excluded" ? "无可分析正文" : "待读取"}
          </button></li>)}</ul>
      </details>}
      {(pending || reading || generating || localRunning) && <p role="status" className="text-xs text-slate-600">
        {pending ? "后台正在核对商品评价。完成后会继续生成报告。" : generating || localRunning ? "本地模型正在分批读取评论片段。离开页面后仍会继续。" : "正在读取已归档证据…"}
      </p>}
      {actionError && <p role="alert" className="text-xs text-amber-800">{actionError}</p>}
      {exportError && <p role="alert" className="text-xs text-amber-800">{exportError}</p>}
      {readError && <p role="alert" className="text-xs text-amber-800">{readError} <button className="underline" type="button" onClick={() => setRetry(value => value + 1)}>重读证据</button></p>}
      {!report && !busy && !actionError && <p className="text-xs text-slate-600">生成后可查看商品卖点、主要痛点和验证方向。</p>}
      {report?.model_state === "unavailable" && <p role="status" className="text-xs text-amber-800">本地模型暂未返回可核对的分析，可用同一份证据重试。</p>}
    </header>

    {report && <>
      <div role="tabpanel" id={`${tabId}-panel-overview`} aria-labelledby={`${tabId}-tab-overview`} hidden={section !== "overview"}>
        {section === "overview" && <BuyerFeedbackOverview report={report}
          evidence={summary => showEvidence(summary.refs, summary.snippet_refs, summary.claims)} />}
        <div className="review-deeper">
          {leadDecision && <button type="button" onClick={() => changeSection("insights")}>查看{cloudPriority ? "云端" : "本机"}验证建议与洞察 <ArrowRight size={14}/></button>}
          <button type="button" onClick={() => changeSection("dimensions")}>查看正负主题双榜 <ArrowRight size={14}/></button>
          <button type="button" onClick={() => showEvidence()}>核对官方证据 <ArrowRight size={14}/></button>
        </div>
      </div>
      <div role="tabpanel" id={`${tabId}-panel-dimensions`} aria-labelledby={`${tabId}-tab-dimensions`} hidden={section !== "dimensions"}>
        {section === "dimensions" && <div className="space-y-4">
          <TopicBoards report={report} evidence={showEvidence} />
          <details className="review-evidence-group"><summary>本地主题解读及方案引用</summary>
            <div className="review-pair">
              <ReportGroup title="值得保留的卖点" rows={strengths} adopt={adoption} selected={selectedTopics} />
              <ReportGroup title="优先核对的痛点" rows={issues} adopt={adoption} selected={selectedTopics} />
            </div>
          </details>
        </div>}
      </div>
      <div role="tabpanel" id={`${tabId}-panel-insights`} aria-labelledby={`${tabId}-tab-insights`} hidden={section !== "insights"}>
        {section === "insights" && <DeepFindings report={report} cloud={cloud} evidence={showEvidence} />}
      </div>
      <div role="tabpanel" id={`${tabId}-panel-trends`} aria-labelledby={`${tabId}-tab-trends`} hidden={section !== "trends"}>
        {section === "trends" && <TrendsAndReturns report={report} returns={returnTopics} />}
      </div>
      <div role="tabpanel" id={`${tabId}-panel-evidence`} aria-labelledby={`${tabId}-tab-evidence`} hidden={section !== "evidence"}>
        {section === "evidence" && <div className="space-y-3">
          {review && Object.entries(review.errors).filter(([key, code]) => key in evidenceLabels && code !== "PARTIAL_RESULT")
            .map(([key, code]) => <p key={key} className="text-xs text-amber-800">{evidenceLabels[key]} · {errors[code] || code}</p>)}
          {summaryClaims.length ? <BuyerSummarySources report={report} claims={summaryClaims} showAll={() => showEvidence()} /> :
            <OfficialSources report={report} filter={sourceFilter} snippets={snippetFilter} clearFilter={() => showEvidence()} />}
        </div>}
      </div>
    </>}
    <div className="mt-4"><CloudReviewAnalysis key={`${scope?.opportunity_id || ""}:${asin}`} asin={asin} opportunityId={scope?.opportunity_id} onAdopt={onCloudAdopt} selected={selectedCloud} /></div>
  </section>;
}

function DiscoveryReview({ asin, onClose, catalogJob, kickoff }: Common & { catalogJob?: string; kickoff?: number }) {
  const [submitting, setSubmitting] = useState(false);
  const task = useDiscoveryJob<{ asin: string } | { operation: "reference_enrichment"; asins: string[]; include_review_impact: true }>(
    `productscout.review-report.job:${catalogJob || "standalone"}:${asin}`, catalogJob ? `${jobPath}/${catalogJob}/evidence` : `${path}/jobs`);
  const finished = task.completed && ["succeeded", "partial", "failed"].includes(task.completed.status);
  const scope = catalogJob ? finished ? { asin, catalog_job_id: catalogJob, job_id: task.completed!.job_id } : null
    : { asin, ...(finished ? { job_id: task.completed!.job_id } : {}) };
  return <ReviewPanel asin={asin} onClose={onClose} scope={scope} pending={task.busy || submitting}
    kickoff={kickoff} intentKey={`productscout.review-report.intent:${catalogJob || "standalone"}:${asin}`}
    actionError={task.error || (task.completed?.error_code ? errors[task.completed.error_code] : undefined)}
    collect={async () => {
      setSubmitting(true);
      try { await task.start(catalogJob ? { operation: "reference_enrichment", asins: [asin], include_review_impact: true } : { asin }); }
      finally { setSubmitting(false); }
    }}
    actions={<>
      {task.job && <button type="button" className="btn-light" onClick={() => void task.cancel()}>取消核对</button>}
      {task.pollError && <button type="button" className="btn-light" onClick={task.resume}>继续读取</button>}
    </>} />;
}

export function CatalogOfficialReview(props: Common & { catalogJob: string }) {
  return <DiscoveryReview {...props} />;
}

export function StandaloneOfficialReview(props: { asin: string; kickoff: number }) {
  return <DiscoveryReview {...props} />;
}

export function OpportunityOfficialReview({ asin, onClose, opportunityId, busy, write, onReload, onAdopt, selectedTopics, kickoff, productImage, onCloudAdopt, selectedCloud }: Common & {
  onCloudAdopt?: (item: FindingSelection) => void; selectedCloud?: FindingSelection[];
  productImage?: string | null; opportunityId: string; busy: boolean; write: (path: string, data: object) => Promise<{ job?: ResearchJob } | null>;
  onReload: () => Promise<void>; onAdopt?: Adopt; selectedTopics?: TopicSelection[]; kickoff?: number;
}) {
  const [job, setJob] = useState<ResearchJob>();
  const [error, setError] = useState("");
  const [pollRevision, setPollRevision] = useState(0);
  const submitPending = useRef(false);
  const base = `/api/v1/opportunities/${opportunityId}/research-jobs`;
  const jobId = job?.job_id;
  const isActive = checking(job);
  useEffect(() => {
    const controller = new AbortController();
    apiRequest<{ jobs: ResearchJob[] }>(base, { signal: controller.signal }).then(data => {
      if (!controller.signal.aborted) setJob(current => current || data.jobs.find(item => checking(item) && item.operation === "reference_enrichment" && item.parameters?.asins?.includes(asin)));
    }).catch(() => {});
    return () => controller.abort();
  }, [base, asin]);
  useEffect(() => {
    if (!jobId || !isActive) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const result = await apiRequest<{ job: ResearchJob }>(`${base}/${jobId}`, { signal: controller.signal });
        if (controller.signal.aborted) return;
        if (!checking(result.job) && result.job.binding_status === "bound") await onReload().catch(() => {});
        if (controller.signal.aborted) return;
        setJob(result.job);
        if (checking(result.job)) timer = setTimeout(poll, 1200);
      } catch {
        if (!controller.signal.aborted) setError("暂时无法读取任务状态，可继续读取。");
      }
    }
    void poll();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [base, jobId, isActive, pollRevision]);

  const resultJob = jobId && !isActive && !["cancelled", "interrupted"].includes(job?.status || "") ? jobId : undefined;
  return <ReviewPanel asin={asin} onClose={onClose} inOpportunity productImage={productImage} scope={{ asin, opportunity_id: opportunityId, ...(resultJob ? { job_id: resultJob } : {}) }}
    intentKey={`productscout.review-report.intent:${opportunityId}:${asin}`}
    kickoff={kickoff}
    pending={isActive || busy} actionError={error || (job?.error_code ? errors[job.error_code] || job.error_code : undefined)}
    onAdopt={onAdopt} selectedTopics={selectedTopics} onCloudAdopt={onCloudAdopt} selectedCloud={selectedCloud}
    collect={async () => {
      if (submitPending.current) return;
      submitPending.current = true;
      setError("");
      try {
        const result = await write("/research-jobs", { operation: "reference_enrichment", parameters: { asins: [asin], include_review_impact: true } });
        if (result?.job) setJob(result.job);
        else { setError("查询未提交，请核对机会状态后再试。"); throw new Error("Submission unavailable"); }
      } finally { submitPending.current = false; }
    }}
    actions={<>
      {isActive && <button className="btn-light" type="button" onClick={async () => {
        try {
          const result = await apiRequest<{ job: ResearchJob }>(`${base}/${jobId}/cancel`, { method: "POST" });
          setJob(result.job);
        } catch { setError("取消未确认，请继续读取任务。"); }
      }}>取消核对</button>}
      {isActive && error && <button className="btn-light" type="button" onClick={() => { setError(""); setPollRevision(value => value + 1); }}>继续读取</button>}
      {job?.binding_status === "conflict" && <button type="button" className="btn-light" disabled={busy} onClick={async () => {
        const result = await write(`/research-jobs/${jobId}/bind`, {});
        if (result?.job) setJob(result.job);
      }}>核对并归档主题</button>}
    </>} />;
}
