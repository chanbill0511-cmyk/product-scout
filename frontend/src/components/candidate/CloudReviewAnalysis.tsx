"use client";

import { useEffect, useRef, useState } from "react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { ApiError, apiRequest } from "@/lib/api";
import type { FindingSelection, Report, ReviewSubject, Sample, SampleStatistics } from "./CloudReviewReportView";

const reportApi = "/api/v1/review-analyzer/research-reports";

const ReportView = dynamic(() => import("./CloudReviewReportView"), { loading: () => <p role="status">正在打开报告…</p> });
type Options = { model: string; configured: boolean; enabled: boolean };
type Preview = { preview_id?: string; question?: string; samples: Sample[]; received: number; duplicates: number;
  rejected: { row: number; reason: string }[]; columns: string[]; mapping: Record<string, string | null>; needs_mapping: boolean;
  statistics?: SampleStatistics };
type Job = { job_id: string; subject: ReviewSubject; model: string; status: string; phase: string; created_at: string;
  error?: string; report_id?: string; versions?: { id: string; date: string; status: string }[]; analyzed: number; total: number };
const active = (job?: Job) => job?.status === "queued" || job?.status === "running";
const names: Record<string, string> = { queued: "排队中", running: "分析中", succeeded: "已归档", partial: "部分完成", failed: "分析失败",
  interrupted: "已中断", cancelled: "已取消" };
const fields = [["text", "正文（必需）"], ["rating", "星级"], ["date", "日期"], ["asin", "来源 ASIN"], ["parent_asin", "父 ASIN"],
  ["variant", "变体"], ["verified", "已验证购买"], ["image", "图评"], ["video", "视频"], ["review_id", "评论 ID"]];
const messages: Record<string, string> = {
  REVIEW_FILE_TOO_LARGE: "文件最多 2 MB，单条正文最多 3000 字。", REVIEW_ROW_LIMIT: "一次最多导入 250 条评论。",
  REVIEW_FILE_TYPE: "请选择 CSV、XLSX 或 JSONL 的逐条评论文件。", REVIEW_INVALID_FILE: "无法读取文件，请核对文件内容或另存为 CSV。",
  REVIEW_COLUMN_MAPPING: "请重新选择正确的列标题。", REVIEW_DUPLICATE_HEADERS: "请先移除文件中的重复列标题。",
  REVIEW_PREVIEW_EXPIRED: "发送预览已过期，请在本机重新预览。", REVIEW_REPORT_NOT_FOUND: "未找到该预览或报告，请重新打开或预览。",
  CLOUD_MODEL_CHANGED: "模型设置已变化，请重新读取设置并确认发送。", REVIEW_CREDENTIAL_CHANGED: "DeepSeek 配置已变化，请重新预览并提交。",
  REVIEW_SUBJECT_CHANGED: "参考商品或研究范围已变化，请返回机会重新选择。", CLOUD_ANALYSIS_DISABLED: "当前环境已关闭云端调用。",
  REVIEW_BATCH_PARTIAL: "部分批次未完成。重新确认后可补跑余下批次。", REVIEW_BATCH_FAILED: "尚无完成批次，可以重试。",
  REVIEW_SYNTHESIS_FAILED: "综合归纳未完成。已有统计和原文可查，可单独补跑归纳。",
  REVIEW_INTERRUPTED: "分析过程中服务中断。已保留成功批次，可手动继续。", REVIEW_QUEUE_FULL: "待分析任务较多，请等待已有任务完成。",
};

export default function CloudReviewAnalysis({ asin, opportunityId, onAdopt, selected }: {
  asin: string; opportunityId?: string; onAdopt?: (selection: FindingSelection) => void; selected?: FindingSelection[];
}) {
  const [opened, setOpened] = useState(false);
  const [options, setOptions] = useState<Options>();
  const [file, setFile] = useState<File>();
  const [text, setText] = useState("");
  const [question, setQuestion] = useState("");
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [preview, setPreview] = useState<Preview>();
  const [confirm, setConfirm] = useState(false);
  const [job, setJob] = useState<Job>();
  const [jobs, setJobs] = useState<Job[]>([]);
  const [report, setReport] = useState<Report>();
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [pollEpoch, setPollEpoch] = useState(0);
  const [pollError, setPollError] = useState(false);
  const flight = useRef<AbortController | null>(null);
  const query = new URLSearchParams({ asin, ...(opportunityId ? { opportunity_id: opportunityId } : {}) }).toString();
  useEffect(() => () => flight.current?.abort(), []);

  async function run(status: string, action: (signal: AbortSignal) => Promise<void>) {
    if (flight.current) return;
    const controller = new AbortController();
    flight.current = controller;
    setBusy(status); setError("");
    try {
      await action(controller.signal);
    } catch (cause) {
      if (!controller.signal.aborted) {
        const detail = cause instanceof ApiError ? cause.detail as { detail?: { code?: string } } : undefined;
        const code = detail?.detail?.code || "";
        if (code === "CLOUD_MODEL_CHANGED") setOptions(undefined);
        if (code === "REVIEW_PREVIEW_EXPIRED" || code === "REVIEW_REPORT_NOT_FOUND") setPreview(undefined);
        setConfirm(false);
        setError(messages[code] || "操作未完成，请核对输入或稍后重试。");
      }
    } finally {
      if (flight.current === controller) flight.current = null;
      if (!controller.signal.aborted) setBusy("");
    }
  }

  async function load(signal: AbortSignal) {
    const [settings, history] = await Promise.all([
      apiRequest<Options>("/api/v1/review-analyzer/official/cloud-analysis", { signal }),
      apiRequest<Job[]>(`${reportApi}/jobs?${query}`, { signal }),
    ]);
    if (signal.aborted) return;
    setOptions(settings); setJobs(history);
    setJob(current => current || history.find(active) || history[0]);
  }

  const jobId = job?.job_id;
  const jobActive = active(job);
  useEffect(() => {
    if (!opened || !jobId || !jobActive) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const data = await apiRequest<Job>(`${reportApi}/jobs/${jobId}`, { signal: controller.signal });
        if (controller.signal.aborted) return;
        setJob(cur => cur?.job_id === data.job_id ? data : cur);
        setJobs(items => items.map(item => item.job_id === data.job_id ? data : item));
        if (active(data)) timer = setTimeout(poll, 1800);
      } catch {
        if (!controller.signal.aborted) setPollError(true);
      }
    }
    void poll();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [opened, jobId, jobActive, pollEpoch]);

  const resultId = job?.report_id;
  useEffect(() => {
    if (!opened || !resultId) return;
    const controller = new AbortController();
    apiRequest<Report>(`${reportApi}/${resultId}`, { signal: controller.signal }).then(data => {
      if (!controller.signal.aborted) setReport(data);
    }).catch(() => {
      if (!controller.signal.aborted) setError("暂时无法打开报告，可从历史记录重新读取。");
    });
    return () => controller.abort();
  }, [opened, resultId, pollEpoch]);

  function clearPreview(clearMapping = false) {
    setPreview(undefined); setConfirm(false); setError("");
    if (clearMapping) setMapping({});
  }

  function selectJob(row: Job) {
    setJob(row); setPollError(false);
    setJobs(items => [row, ...items.filter(item => item.job_id !== row.job_id)]);
  }

  const prepare = () => run("在本机读取样本…", async signal => {
    const body = new FormData();
    body.set("asin", asin); body.set("question", question); body.set("mapping", JSON.stringify(mapping));
    if (opportunityId) body.set("opportunity_id", opportunityId);
    if (file) body.set("file", file);
    else body.set("pasted", text);
    const data = await apiRequest<Preview>(`${reportApi}/preview`, { method: "POST", signal, body });
    if (signal.aborted) return;
    setPreview(data); setConfirm(false);
    setMapping(Object.fromEntries(Object.entries(data.mapping).flatMap(([key, value]) => value ? [[key, value]] : [])));
  });

  const submit = () => run("正在创建分析任务…", async signal => {
    if (!preview?.preview_id || !confirm || !options) return;
    const data = await apiRequest<Job>(reportApi + "/jobs", { method: "POST", signal,
      body: JSON.stringify({ preview_id: preview.preview_id, expected_model: options.model, confirmed: true }) });
    if (!signal.aborted) {
      selectJob(data); clearPreview(true); setFile(undefined); setText(""); setQuestion("");
    }
  });

  const retry = () => run("正在提交重试…", async signal => {
    if (!job || !options) return;
    const data = await apiRequest<Job>(`${reportApi}/jobs/${job.job_id}/retry`, { method: "POST", signal,
      body: JSON.stringify({ expected_model: options.model, confirmed: true }) });
    if (!signal.aborted) selectJob(data);
  });

  const cancel = () => run("正在停止任务…", async signal => {
    if (!job) return;
    const data = await apiRequest<Job>(`${reportApi}/jobs/${job.job_id}/cancel`, { method: "POST", signal });
    if (!signal.aborted) selectJob(data);
  });

  return <details className="min-w-0 rounded-xl border border-teal-200 bg-white px-4 py-3"
    onToggle={event => {
      setOpened(event.currentTarget.open);
      if (event.currentTarget.open && !options) void run("读取设置与历史…", load);
    }}>
    <summary className="cursor-pointer text-sm font-semibold text-teal-800">云端深度分析</summary>
    {opened && <>
      <p className="mt-2 text-xs leading-relaxed text-slate-600">导入有权发送的逐条评论，由 DeepSeek 生成可回查、打印和归档的研究报告。Amazon 官方归档留在本机。</p>
      {error && <p role="alert" className="mt-2 text-sm text-amber-800">{error}</p>}
      {busy && <p role="status" className="mt-2 text-sm">{busy}</p>}
      {!options && error && <button className="btn-light mt-2" type="button" onClick={() => run("读取设置与历史…", load)}>重读设置</button>}
      {options && (!options.enabled ? <p className="mt-2 text-sm">当前环境已关闭云端调用。</p> :
        !options.configured ? <Link className="mt-2 inline-block text-sm underline" href="/settings">在设置中配置 DeepSeek</Link> :
        <fieldset disabled={!!busy} className="mt-3 space-y-3 text-sm">
          <label className="block">逐条评论文件 <span className="text-xs text-slate-500">CSV、Excel 或 JSONL · 最多 250 条 · 2 MB 以内</span>
            <input type="file" className="field mt-1" key={file ? "chosen" : "empty"} accept=".csv,.xlsx,.jsonl"
              onChange={item => { setFile(item.target.files?.[0]); clearPreview(true); }} />
          </label>
          {file ? <p className="flex flex-wrap items-center gap-3 break-all text-xs text-slate-600">{file.name}
            <button type="button" className="text-teal-800 underline" onClick={() => { setFile(undefined); clearPreview(true); }}>移除文件</button></p> :
            <label className="block">也可直接粘贴 <span className="text-xs text-slate-500">每行一条，仅统计文本</span>
              <textarea className="field mt-1" rows={3} value={text} onChange={event => { setText(event.target.value); clearPreview(); }} /></label>}
          <label className="block">研究问题（选填）
            <input className="field mt-1" maxLength={200} value={question} placeholder="例如，大瓶装漱口水是否经常放不进格间？"
              onChange={event => { setQuestion(event.target.value); clearPreview(); }} /></label>
          {file && preview && <details key={preview.needs_mapping ? "map-first" : "map-ok"} open={preview.needs_mapping || undefined}>
            <summary className="cursor-pointer">核对列映射</summary>
            <div className="mt-2 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">{fields.map(([key, label]) =>
              <label key={key} className="text-xs">{label}<select className="field mt-1" value={mapping[key] || ""}
                onChange={event => {
                  const value = event.target.value;
                  setMapping(current => Object.fromEntries(Object.entries({ ...current, [key]: value }).filter(([, header]) => header)));
                  setPreview(current => current ? { ...current, preview_id: undefined } : undefined);
                  setConfirm(false);
                }}><option value="">自动识别</option>
                {preview.columns.map(column => <option key={column} value={column}>{column}</option>)}
              </select></label>)}</div>
          </details>}
          <button className="btn-light" type="button" disabled={!file && !text.trim()} onClick={prepare}>在本机预览发送内容</button>
          {preview && <>
            {preview.needs_mapping && <p className="text-amber-800">请选择评论正文对应的列，再重新预览。</p>}
            {!preview.needs_mapping && <p className="text-xs text-slate-600">原始 {preview.received} · 重复 {preview.duplicates} · 拒收 {preview.rejected.length} · 有效 {preview.samples.length}</p>}
            {preview.rejected.length > 0 && <details><summary className="cursor-pointer">查看拒收行</summary>
              <ul className="mt-1 max-h-36 overflow-auto text-xs">{preview.rejected.map(row => <li key={row.row}>第 {row.row} 行 · {row.reason}</li>)}</ul></details>}
            {preview.preview_id && <>
              <p className="text-xs text-slate-600">
                本地统计 · 已知星级 {preview.statistics?.rated || 0} · 评论来源未标明 {preview.statistics?.asins.unknown || 0} 条
              </p>
              <h4 className="font-semibold">发送预览 · DeepSeek / {options.model}</h4>
              <ul className="max-h-48 space-y-1 overflow-auto rounded-lg bg-slate-50 p-3 text-xs">
                {preview.samples.map(row => <li className="break-words" key={row.id}><b>{row.id}</b>　{row.text}</li>)}
              </ul>
              {preview.question && <p className="break-words text-xs">研究问题　{preview.question}</p>}
              <label className="flex items-start gap-2 text-xs leading-relaxed"><input type="checkbox" checked={confirm}
                onChange={event => setConfirm(event.target.checked)} />我有权向 DeepSeek 发送以上正文，已检查姓名等个人信息，同意使用本账户额度。</label>
              <button className="btn-dark" type="button" disabled={!confirm} onClick={submit}>确认发送并生成报告</button>
            </>}
          </>}
        </fieldset>)}
      {jobs.length > 0 && <section className="mt-4 space-y-3 border-t border-slate-200 pt-3">
        <label className="block text-sm">分析记录
          <select className="field mt-1 max-w-xl" value={job?.job_id || ""} onChange={event => {
            const next = jobs.find(item => item.job_id === event.target.value);
            if (next) { setJob(next); setPollError(false); setPollEpoch(value => value + 1); }
          }}>{jobs.map(item => <option key={item.job_id} value={item.job_id}>
            {item.created_at.slice(0, 16).replace("T", " ")} · {item.model} · {names[item.status]} · {item.analyzed}／{item.total}
          </option>)}</select>
        </label>
        {job && <div className="space-y-2" aria-live="polite">
          <p className="text-sm">{names[job.status]} · 已分析 {job.analyzed}／{job.total} 条 {job.phase === "synthesize" && "· 正在归纳报告"}</p>
          {(job.versions?.length || 0) > 1 && <details className="text-xs">
            <summary className="cursor-pointer">早期报告版本</summary>
            <ul className="space-y-1 pt-1">{job.versions?.filter(version => version.id !== job.report_id).map(version => <li key={version.id}>
              <Link className="text-teal-800 underline" href={`/review-report/${version.id}`} target="_blank">{version.date.slice(0, 16).replace("T", " ")} · {names[version.status]}</Link>
            </li>)}</ul>
          </details>}
          {job.error && <p className="text-xs text-amber-800">{messages[job.error] || "任务暂未完成。"}</p>}
          {pollError && <button type="button" className="btn-light" onClick={() => { setPollError(false); setPollEpoch(value => value + 1); }}>重新读取进度</button>}
          {jobActive ? <button type="button" className="btn-light" disabled={!!busy} onClick={cancel}>停止后续批次</button> :
            job.status !== "succeeded" && options?.enabled && options.configured && <button type="button" className="btn-light"
              disabled={!!busy || options.model !== job.model} onClick={retry}>确认继续分析并使用 DeepSeek 额度</button>}
        </div>}
      </section>}
      {report && report.id === resultId && <div className="mt-5 border-t border-teal-100 pt-4">
        <ReportView key={report.id} report={report} onAdopt={onAdopt} selected={selected} />
      </div>}
    </>}
  </details>;
}
