"use client";

import { useEffect, useRef, useState } from "react";
import { MessageSquare } from "lucide-react";
import { apiRequest } from "@/lib/api";
import { formatOfficialTopicMetrics } from "@/lib/officialTopicMetrics";
import { jobPath, opportunityError, useDiscoveryJob } from "@/lib/useDiscoveryJob";

const path = "/api/v1/review-analyzer/official";
type Topic = { topic: string; collection: string; index: number; topic_id?: string; sentiment?: string; entity_id: string; entity_type: string; metrics?: Record<string, unknown>; evidence_id: string; observed_at: string; historical: boolean; report_period?: {label?: string; start_date?: string; end_date?: string}[] };
type Review = { snapshot_id: string; component_key: string; archived: boolean; topics: Topic[]; statuses: Record<string, string>; errors: Record<string, string>; partial: boolean };
type Suggestion = { topic: string; evidence_id: string; note: string };
type ResearchJob = { job_id: string; status: string; phase?: string; result_available?: boolean; operation?: string; parameters?: { asins?: string[] }; error_code?: string; binding_status?: string };
type TopicSelection = { snapshot_id: string; component_key: string; collection: string; index: number; topic_id?: string };
type Scope = { asin: string; opportunity_id?: string; catalog_job_id?: string; job_id?: string };
type CommonProps = { asin: string; onClose: () => void };
const active = (status?: string) => status === "queued" || status === "running";
const checking = (job?: ResearchJob) => Boolean(job && (active(job.status) || job.phase === "binding" || job.phase === "collected" && job.result_available && ["succeeded", "partial"].includes(job.status)));
const errors: Record<string, string> = {
  HTTP_401: "Amazon 授权失效", HTTP_403: "Amazon 未授权此研究", HTTP_429: "Amazon 查询限流",
  INTEGRATION_BUDGET_EXHAUSTED: "当日 Amazon 调用额度已用完", CANCELLED: "查询已取消",
  PROCESS_INTERRUPTED: "任务因服务重启中断", REVISION_CONFLICT: "机会有更新，所取主题尚未归档",
};
const states: Record<string, string> = { observed: "当前观察", historical: "历史观察", empty: "本次未返回主题", unavailable: "未取得" };

function ReviewPanel({ asin, onClose, scope, pending, actionError, actions, onAdopt, selectedTopics = [] }: CommonProps & {
  scope: Scope | null; pending: boolean; actionError?: string; actions: React.ReactNode;
  onAdopt?: (topic: TopicSelection) => void; selectedTopics?: TopicSelection[];
}) {
  const [review, setReview] = useState<Review | null>(null);
  const [readError, setReadError] = useState("");
  const [reading, setReading] = useState(false);
  const [retry, setRetry] = useState(0);
  const [summary, setSummary] = useState<{ snapshot: string; state: string; suggestions: Suggestion[] }>();
  const localAI = useRef<AbortController | null>(null);
  const scopeKey = scope ? JSON.stringify(scope) : "";
  useEffect(() => {
    const abort = new AbortController();
    setReview(null);
    setReadError("");
    setReading(Boolean(scopeKey));
    if (!scopeKey) return;
    const params = new URLSearchParams(JSON.parse(scopeKey));
    apiRequest<{ review: Review | null }>(`${path}?${params}`, { signal: abort.signal })
      .then(result => { if (!abort.signal.aborted) setReview(result.review); })
      .catch(error => { if (!abort.signal.aborted) setReadError(opportunityError(error, "当前 ASIN 的官方主题暂时无法读取。")); })
      .finally(() => { if (!abort.signal.aborted) setReading(false); });
    return () => abort.abort();
  }, [scopeKey, retry]);
  useEffect(() => () => localAI.current?.abort(), [scopeKey]);

  async function summarize() {
    if (!review || !scope || summary?.snapshot === review.snapshot_id && summary.state === "working") return;
    const snapshot = review.snapshot_id;
    const controller = new AbortController();
    localAI.current?.abort();
    localAI.current = controller;
    setSummary({ snapshot, state: "working", suggestions: [] });
    try {
      const result = await apiRequest<{ status: string; suggestions: Suggestion[] }>(`${path}/summary`, {
        method: "POST", body: JSON.stringify({ ...scope, snapshot_id: snapshot }), signal: controller.signal,
      }, 30_000);
      if (!controller.signal.aborted) setSummary({ snapshot, state: result.status, suggestions: result.suggestions });
    } catch {
      if (!controller.signal.aborted) setSummary({ snapshot, state: "unavailable", suggestions: [] });
    }
  }

  const groups = [
    { title: "商品好评", collection: "review_topics", topics: review?.topics.filter(item => item.collection === "review_topics" && item.sentiment === "positive") },
    { title: "商品痛点", collection: "review_topics", topics: review?.topics.filter(item => item.collection === "review_topics" && item.sentiment === "negative") },
    { title: "其他评价主题", collection: "review_topics", topics: review?.topics.filter(item => item.collection === "review_topics" && item.sentiment !== "positive" && item.sentiment !== "negative") },
    { title: "类目退货主题", collection: "return_topics", topics: review?.topics.filter(item => item.collection === "return_topics") },
  ];
  const currentSummary = summary?.snapshot === review?.snapshot_id ? summary : undefined;
  const canSummarize = review?.topics.some(item => item.collection === "review_topics" && !item.historical && ["positive", "negative"].includes(item.sentiment || ""));
  return <section id="opportunity-feedback" tabIndex={-1} className="scroll-mt-20 rounded-xl border border-teal-200 bg-white p-4" aria-label={`官方评论分析 ${asin}`}>
    <header className="flex flex-wrap items-start justify-between gap-3">
      <div>
        <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-900"><MessageSquare size={16} className="text-teal-700" />官方评论分析</h3>
        <p className="mt-1 text-xs text-slate-600">{asin} · Amazon Customer Feedback · 美国站</p>
      </div>
      <button type="button" onClick={onClose} className="text-xs text-slate-600 underline">收起评论分析</button>
    </header>
    <div className="mt-3 flex flex-wrap gap-2">{actions}{canSummarize && <button type="button" className="btn-light" disabled={pending || currentSummary?.state === "working"} onClick={() => void summarize()}>{currentSummary?.state === "working" ? "本地整理中…" : "用本地 AI 整理"}</button>}</div>
    {(pending || reading) && <p role="status" className="mt-2 text-xs text-slate-600">{pending ? "官方研究任务正在后台运行。" : "读取已取得的官方主题…"}</p>}
    {actionError && <p role="alert" className="mt-2 text-xs text-amber-800">{actionError}</p>}
    {readError && <p role="alert" className="mt-2 text-xs text-amber-800">{readError} <button className="underline" type="button" onClick={() => setRetry(value => value + 1)}>重读证据</button></p>}
    {!review && !reading && !pending && !readError && <p className="mt-2 text-xs text-slate-600">暂无此 ASIN 的官方评论观察。可先核对评论主题。</p>}
    {review && <div className="mt-3 space-y-3">
      <p className="text-xs text-slate-600">商品评价 · {states[review.statuses.review_topics] || "待核对"} · {review.archived ? "已归档至此机会" : "研究观察"}
        {review.partial && " · 部分组件未取得"}</p>
      {Object.entries(review.errors).map(([collection, code]) => <p key={collection} className="text-xs text-amber-800">{collection === "return_topics" ? "类目退货" : "商品评价"} · {errors[code] || code}</p>)}
      {groups.map(group => {
        const topics = group.topics || [];
        if (!topics.length && group.collection !== "return_topics") return null;
        return <div key={group.title} className="border-l-2 border-teal-100 pl-3">
          <h4 className="text-xs font-semibold">{group.title}</h4>
          {!topics.length && <p className="mt-1 text-xs text-slate-600">{states[review.statuses[group.collection]] || "未取得"}</p>}
          <ul className="mt-1 divide-y divide-slate-100">
            {topics.map(topic => {
              const selection = { snapshot_id: review.snapshot_id, component_key: review.component_key, collection: topic.collection, index: topic.index, ...(topic.topic_id ? { topic_id: topic.topic_id } : {}) };
              const selected = selectedTopics.some(item => item.snapshot_id === selection.snapshot_id && item.component_key === selection.component_key && item.collection === selection.collection && item.index === selection.index);
              return <li key={topic.index} className="py-1.5 text-xs">
                <p className="break-words font-medium">{topic.topic}</p>
                <p className="text-slate-600">{topic.entity_type === "browse_node" ? `类目节点 ${topic.entity_id} · ` : ""}{topic.historical ? "历史 · " : ""}{topic.observed_at.slice(0, 10)}{Object.entries(topic.metrics || {}).flatMap(([entity, value]) => formatOfficialTopicMetrics(entity, value)).map(text => ` · ${text}`)}</p>
                <details className="break-all text-slate-500"><summary className="cursor-pointer">官方证据</summary>{topic.evidence_id}
                  {Array.isArray(topic.report_period) && topic.report_period.map((period, index) => <p key={index} className="mt-1">{period.label || [period.start_date, period.end_date].filter(Boolean).join(" 至 ")}</p>)}
                </details>
                {review.archived && onAdopt && !topic.historical && (topic.collection === "return_topics" || ["positive", "negative"].includes(topic.sentiment || "")) &&
                  (selected ? <p className="mt-1 text-emerald-700">已加入方案草稿</p> : <button type="button" className="mt-1 text-primary-700 underline" onClick={() => onAdopt(selection)}>把主题加入方案草稿</button>)}
              </li>;
            })}
          </ul>
        </div>;
      })}
    </div>}
    {currentSummary?.state === "unavailable" && <p role="status" className="mt-3 text-xs text-amber-800">本地模型未返回可用整理，官方主题仍可查看。请核对本机 Ollama 与 qwen2.5:7b。</p>}
    {currentSummary?.state === "no_observations" && <p role="status" className="mt-3 text-xs text-slate-600">暂无可用于整理的当前商品主题。</p>}
    {!!currentSummary?.suggestions.length && <div className="mt-3 rounded-lg bg-teal-50 p-3">
      <h4 className="text-xs font-semibold text-teal-900">本地 AI 整理 · 待验证建议</h4>
      <ul className="mt-2 space-y-2">{currentSummary.suggestions.map(item => <li key={item.topic} className="break-words text-xs">
        <p>{item.note}</p><p className="mt-0.5 text-slate-600">依据主题：{item.topic} · {item.evidence_id}</p>
      </li>)}</ul>
    </div>}
  </section>;
}

export function CatalogOfficialReview({ asin, catalogJob, onClose }: CommonProps & { catalogJob: string }) {
  const task = useDiscoveryJob<{ operation: "reference_enrichment"; asins: string[] }>(
    `productscout.discovery.review:${catalogJob}:${asin}`, `${jobPath}/${catalogJob}/evidence`);
  const scope = task.completed && ["succeeded", "partial", "failed"].includes(task.completed.status)
    ? { asin, catalog_job_id: catalogJob, job_id: task.completed.job_id } : null;
  return <ReviewPanel asin={asin} onClose={onClose} scope={scope} pending={task.busy} actionError={task.error}
    actions={<>
      <button type="button" className="btn-dark" disabled={task.busy} onClick={() => void task.start({ operation: "reference_enrichment", asins: [asin] })}>核对官方评论</button>
      {task.job && <button type="button" className="btn-light" onClick={() => void task.cancel()}>取消核对</button>}
      {task.pollError && <button type="button" className="btn-light" onClick={task.resume}>继续读取</button>}
    </>} />;
}

export function OpportunityOfficialReview({ asin, onClose, opportunityId, busy, write, onReload, onAdopt, selectedTopics }: CommonProps & {
  opportunityId: string; busy: boolean; write: (path: string, data: object) => Promise<{ job?: ResearchJob } | null>;
  onReload: () => Promise<void>; onAdopt?: (topic: TopicSelection) => void; selectedTopics?: TopicSelection[];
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
        setJob(result.job);
        if (checking(result.job)) timer = setTimeout(poll, 1200);
        else if (result.job.binding_status === "bound") void onReload().catch(() => {});
      } catch {
        if (!controller.signal.aborted) setError("暂时无法读取任务状态，可继续读取。");
      }
    }
    void poll();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [base, jobId, isActive, pollRevision]);
  const resultJob = jobId && !isActive && !["cancelled", "interrupted"].includes(job?.status || "") ? jobId : undefined;
  return <ReviewPanel asin={asin} onClose={onClose} scope={{ asin, opportunity_id: opportunityId, ...(resultJob ? { job_id: resultJob } : {}) }}
    pending={isActive} actionError={error || (job?.error_code ? errors[job.error_code] || job.error_code : undefined)}
    onAdopt={onAdopt} selectedTopics={selectedTopics}
    actions={<>
      <button type="button" className="btn-dark" disabled={busy || isActive} onClick={async () => {
        if (submitPending.current) return;
        submitPending.current = true;
        setError("");
        try {
          const result = await write("/research-jobs", { operation: "reference_enrichment", parameters: { asins: [asin] } });
          if (result?.job) setJob(result.job);
          else setError("查询未提交，请核对机会状态后再试。");
        } finally { submitPending.current = false; }
      }}>核对官方评论</button>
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
