"use client";

import { useEffect, useState } from "react";
import { apiRequest, ApiError } from "@/lib/api";

type Settings = {
  watch_downloads: boolean; api_weekly: boolean; browser_poe: boolean; browser_weekly: boolean;
  focus: string[]; poe_urls: string[];
};
type Download = { source_id: string; name: string; kind: string; size: number };
type Job = { job_id: string; channel: string; name: string; status: string; error?: string; report_id?: string };
type Report = { report_id: string; kind: string; display_name: string; niche?: string; size: number;
  period_start?: string; period_end: string; rows: number; retained: number; filter_verified: boolean };
type Fact = { keyword: string; row: number; frequency_rank?: number; search_volume?: number;
  products: {asin: string; click_rank?: number}[] };
type Inbox = { settings: Settings; inbox_path: string; sources: Download[]; jobs: Job[]; reports: Report[]; week: string[] };
const path = "/api/v1/amazon-reports";
const statusLabels: Record<string,string> = {queued:"待处理",working:"处理中",waiting:"等待 Amazon",
  finished:"已入库",blocked:"待处理授权或导出",failed:"处理失败"};

function size(bytes: number) {
  return bytes >= 1024 ** 3 ? `${(bytes / 1024 ** 3).toFixed(2)} GiB` :
    bytes >= 1024 ** 2 ? `${(bytes / 1024 ** 2).toFixed(1)} MiB` : `${(bytes / 1024).toFixed(1)} KiB`;
}

export default function AmazonReportInbox() {
  const [data, setData] = useState<Inbox>();
  const [draft, setDraft] = useState<Settings>();
  const [focus, setFocus] = useState("");
  const [niches, setNiches] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [detailId, setDetailId] = useState("");
  const [keyword, setKeyword] = useState("");
  const [detail, setDetail] = useState<{report: Report; facts: Fact[]; matched: number}>();

  function setSettings(settings: Settings) {
    setDraft(settings); setFocus(settings.focus.join("\n")); setNiches(settings.poe_urls.join("\n"));
  }
  async function read(signal?: AbortSignal) {
    const next = await apiRequest<Inbox>(path, {signal});
    if (!signal?.aborted) setData(next);
    return next;
  }
  useEffect(() => {
    const controller = new AbortController();
    const report = new URLSearchParams(window.location.search).get("amazon_report");
    if (report && /^[a-f0-9]{32}$/.test(report)) setDetailId(report);
    read(controller.signal).then(next => {
      if (!controller.signal.aborted) setSettings(next.settings);
    }).catch(() => { if (!controller.signal.aborted) setError("暂时无法读取 Amazon 报表工作台"); });
    const id = window.setInterval(() => void read(controller.signal).catch(() => {}), 4000);
    return () => { controller.abort(); window.clearInterval(id); };
  }, []);
  useEffect(() => {
    if (!detailId) { setDetail(undefined); return; }
    const controller = new AbortController();
    setDetail(undefined);
    apiRequest<{report: Report; facts: Fact[]; matched: number}>(`${path}/${encodeURIComponent(detailId)}?${new URLSearchParams({keyword})}`,
      {signal:controller.signal}).then(value => { if (!controller.signal.aborted) setDetail(value); })
      .catch(() => { if (!controller.signal.aborted) setError("暂时无法读取报表"); });
    return () => controller.abort();
  }, [detailId, keyword]);

  async function submit(action: string, route: string, payload?: object, method = "POST") {
    setBusy(action); setError(""); setNotice("");
    try {
      const response = await apiRequest<Settings>(path + route, { method,
        ...(payload ? { body: JSON.stringify(payload) } : {}) });
      if (method === "PUT") setSettings(response);
      setNotice(action === "browser" ? "请在打开的专用 Chrome 完成 Seller Central 登录。" :
        method === "PUT" ? "获取设置已保存。" : "报表请求已提交，进度会在下方更新。");
      await read();
    } catch (failure) {
      const message = failure instanceof ApiError ? (failure.detail as {detail?: {message?: string}})?.detail?.message : undefined;
      setError(message || "操作未完成，请核对报表状态后重试。");
    } finally { setBusy(""); }
  }
  const week = data?.week[1];
  return <section id="amazon-reports" className="space-y-4 rounded-xl border border-teal-200 bg-white p-4">
    <header className="flex flex-wrap items-start justify-between gap-3">
      <div><h3 className="text-lg font-semibold">Amazon 报表</h3>
        <p className="mt-1 text-sm text-slate-600">美国站 · POE 与热门搜索词入库后自动补到「灵感」。</p></div>
      <button type="button" disabled={!!busy} className="btn-light" onClick={() => void submit("browser", "/browser/open")}>打开卖家后台</button>
    </header>
    {notice && <p role="status" className="text-sm text-teal-800">{notice}</p>}
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
    {draft && <details className="rounded-lg border border-slate-200 p-3">
      <summary className="cursor-pointer font-medium">报表获取设置</summary>
      <form className="mt-3 space-y-3" onSubmit={event => {
        event.preventDefault();
        void submit("settings", "/settings", {...draft, focus: focus.split("\n").map(s=>s.trim()).filter(Boolean),
          poe_urls:niches.split("\n").map(s=>s.trim()).filter(Boolean)}, "PUT");
      }}>
        <div className="flex flex-wrap gap-x-5 gap-y-2 text-sm">
          {([["watch_downloads","自动导入报表收件箱"],["browser_poe","每周下载 POE"],
            ["browser_weekly","每周下载筛选后的 Search Terms"],["api_weekly","每周请求 SP-API 全量周报"]] as const).map(([key,label]) =>
            <label key={key} className="flex items-center gap-2"><input type="checkbox" checked={draft[key]}
              onChange={event => setDraft({...draft,[key]:event.target.checked})}/>{label}</label>)}
        </div>
        <div className="grid gap-3 lg:grid-cols-2">
          <label className="text-sm">研究词（每行一个）
            <textarea className="field mt-1" rows={4} value={focus} onChange={event => setFocus(event.target.value)}/>
            <span className="mt-1 block text-xs text-slate-600">手动下载周报使用第一行。自动任务按顺序补齐缺少的研究词。全量报告在本地按这些词筛选。</span>
          </label>
          <label className="text-sm">POE 细分市场链接（每行一个）
            <textarea className="field mt-1" rows={4} value={niches} onChange={event => setNiches(event.target.value)}/>
          </label>
        </div>
        <button type="submit" className="btn-dark" disabled={!!busy}>保存设置</button>
      </form>
    </details>}
    <div className="flex flex-wrap gap-2">
      <button type="button" className="btn-light" disabled={!!busy || !data?.settings.poe_urls.length}
        onClick={() => void submit("poe", "/browser/download", {kind:"poe"})}>下载 POE</button>
      <button type="button" className="btn-light" disabled={!!busy || !week}
        onClick={() => void submit("weekly", "/browser/download", {kind:"search_terms"})}>下载筛选周报</button>
      <button type="button" className="btn-light" disabled={!!busy || !week}
        onClick={() => void submit("api", "/weekly", {period_end:week})}>申请 API 全量周报</button>
    </div>
    {data && <div>
      <h4 className="mb-1 font-medium">本机报表收件箱</h4>
      <p className="break-all text-xs text-slate-600">手动下载的 Amazon 报表可存到 <code>{data.inbox_path}</code></p>
      {data.sources.length > 0 && <ul className="divide-y divide-slate-200">{data.sources.slice(0,8).map(file => <li key={file.source_id}
        className="flex flex-wrap items-center justify-between gap-2 py-2">
        <span className="min-w-0 break-all text-sm">{file.name} · {size(file.size)}</span>
        <button type="button" className="btn-light" disabled={!!busy} onClick={() => void submit(file.source_id, "/downloads",
          {source_id:file.source_id})}>导入报告</button>
      </li>)}</ul>}
    </div>}
    {!!data?.jobs.length && <div>
      <h4 className="mb-1 font-medium">报表任务</h4>
      <ul className="divide-y divide-slate-200">{data.jobs.slice(0,8).map(job => <li key={job.job_id}
        className="flex flex-wrap items-center justify-between gap-2 py-2">
        <div className="min-w-0 text-sm"><span className="break-all">{job.name}</span>
          <span className="ml-2 text-slate-600">{statusLabels[job.status] || job.status}</span>
          {job.error && <p className="text-xs text-amber-800">{job.error}</p>}
        </div>
        {job.status === "blocked" || job.status === "failed" ? <button type="button" className="btn-light" disabled={!!busy}
          onClick={() => void submit(job.job_id,`/jobs/${job.job_id}/retry`)}>重试</button> : null}
      </li>)}</ul>
    </div>}
    {!!data?.reports.length && <div>
      <h4 className="mb-1 font-medium">已归档报告</h4>
      <ul className="divide-y divide-slate-200">{data.reports.map(item=><li key={item.report_id}
        className="flex flex-wrap items-center justify-between gap-2 py-2">
        <div className="min-w-0 break-all text-sm">{item.niche || item.display_name}
          <span className="ml-2 text-slate-600">{item.period_end} · 入库 {item.retained}/{item.rows} 行 · {size(item.size)}
            {item.filter_verified ? " · 筛选范围已核验" : ""}</span>
        </div>
        <button type="button" className="btn-light" aria-expanded={detailId===item.report_id}
          onClick={() => {setDetailId(detailId===item.report_id?"":item.report_id);setKeyword("");}}>查看搜索词</button>
      </li>)}</ul>
    </div>}
    {detailId && <div className="space-y-2 rounded-lg border border-slate-200 p-3">
      <label className="block text-sm">筛选已归档搜索词<input className="field mt-1" value={keyword}
        onChange={event=>setKeyword(event.target.value)} /></label>
      {detail && <>
        <p className="text-xs text-slate-600">检索到 {detail.matched} 条 · 截止 {detail.report.period_end}</p>
        <ul className="max-h-72 divide-y divide-slate-100 overflow-auto">
          {detail.facts.map(fact => <li key={fact.row} className="flex flex-wrap justify-between gap-2 py-2 text-sm">
            <span className="break-all">{fact.keyword}</span>
            <span className="text-slate-600">{fact.search_volume != null ? `过去 360 天 ${fact.search_volume.toLocaleString()} 次` :
              fact.frequency_rank != null ? `搜索频率排名 #${fact.frequency_rank}` : ""} · 原件第 {fact.row} 行</span>
          </li>)}
        </ul>
      </>}
    </div>}
  </section>;
}
