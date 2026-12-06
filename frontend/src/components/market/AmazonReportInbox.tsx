"use client";

import { useEffect, useRef, useState } from "react";
import { apiRequest, ApiError } from "@/lib/api";
import { categoryPath, displayCategory, hasUntranslatedPoeCategories, type CategoryName, type ResearchCategory } from "@/lib/amazonKeywordCategories";
import AmazonCategoryPicker from "@/components/market/AmazonCategoryPicker";
import Link from "next/link";

type Settings = {
  watch_downloads: boolean; api_weekly: boolean; browser_poe: boolean; browser_weekly: boolean;
  focus: string[]; poe_urls: string[]; monitor_scope: string; clicked_filter: string;
};
type Download = { source_id: string; name: string; kind: string; size: number };
type Permission = {status: "ok" | "denied" | "error"; message: string; request_id?: string; error_code?: string; checked_at: string};
type Job = { job_id: string; channel: string; name: string; status: string; error?: string; report_id?: string;
  action?: "check_permission" | "reapply" | "retry" | "configure"; failed_stage?: string; request_id?: string;
  error_code?: string; updated_at?: string; period_end?: string; requested_scope?: string; focus?: string[] };
type ReportCategory = CategoryName & {search_term?: string | null};
type BrowserReportKind = "poe" | "search_terms";
type Report = { report_id: string; kind: string; display_name: string; niche?: string; size: number;
  matched_rows?: number; valid_rows?: number; period_start?: string; period_end: string; rows: number; retained: number; filter_verified: boolean;
  original_state?: string; clicked_filter?: string; source?: string; imported_at?: string; requested_scope?: string };
type Fact = { keyword: string; row: number; frequency_rank?: number; search_volume?: number;
  products: {asin: string; click_rank?: number}[]; category?: ResearchCategory; clicked_categories?: string[] };
type Inbox = { settings: Settings; inbox_path: string; sources: Download[]; jobs: Job[]; reports: Report[]; week: string[];
  scopes: ReportCategory[]; aba_categories: {en: string; zh: string}[];
  permission?: Permission | null; last_success?: Record<string, string>;
  storage: {weekly_limit: number; weekly_used: number; original_limit: number; original_days: number; structured_weeks: number;
    browser_weekly_limit?: number} };
type Summary = {periods: string[]; terms: number; trends: {rising: number; falling: number; stable: number; insufficient: number};
  rising: {keyword: string; trend: {prior_rank: number; recent_rank: number}}[];
  poe: {keyword: string; poe: {search_volume: number; growth90: number | null; date: string}}[] };
const path = "/api/v1/amazon-reports";
const statusLabels: Record<string,string> = {queued:"待处理",working:"处理中",waiting:"等待 Amazon",
  finished:"已入库",blocked:"待处理",failed:"处理失败",archived:"已归档"};
const permissionLabels = {ok:"列表访问通过",denied:"列表访问被拒绝",error:"未能完成检测"};
const stageLabels: Record<string,string> = {list:"列出报告",create:"创建报告",status:"查询报告进度",
  document:"获取下载地址",download:"下载报告",lwa:"LWA 认证"};
const timestamp = new Intl.DateTimeFormat("zh-CN", {
  year:"numeric", month:"2-digit", day:"2-digit", hour:"2-digit", minute:"2-digit", timeZone:"Asia/Shanghai",
});

function settingLines(value: string) {
  return value.split("\n").map(line => line.trim()).filter(Boolean);
}

function isBroadCategory(scope: string) {
  return scope.startsWith("amazon:") || scope === "storage_organization";
}

function size(bytes: number) {
  return bytes >= 1024 ** 3 ? `${(bytes / 1024 ** 3).toFixed(2)} GiB` :
    bytes >= 1024 ** 2 ? `${(bytes / 1024 ** 2).toFixed(1)} MiB` : `${(bytes / 1024).toFixed(1)} KiB`;
}

function dateTime(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : timestamp.format(date);
}

function lastSuccess(data: Inbox, channel: string) {
  const recorded = data.last_success?.[channel];
  if (recorded) return `最近入库 ${dateTime(recorded)}`;
  const sources = [
    ...data.reports.filter(report => report.source === channel).map(report => report.imported_at),
    ...data.jobs.filter(job => job.channel === channel && job.status === "finished").map(job => job.updated_at),
  ];
  const latest = sources.filter(Boolean).sort().at(-1);
  return latest ? `最近入库 ${dateTime(latest)}` : "近期未见成功入库";
}

export default function AmazonReportInbox() {
  const [data, setData] = useState<Inbox>();
  const readOrder = useRef({issued: 0, applied: 0});
  const [draft, setDraft] = useState<Settings>();
  const [focus, setFocus] = useState("");
  const [niches, setNiches] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const permissionPanel = useRef<HTMLDetailsElement>(null);
  const [detailId, setDetailId] = useState("");
  const [keyword, setKeyword] = useState("");
  const [archiveScope, setArchiveScope] = useState("");
  const [archiveOffset, setArchiveOffset] = useState(0);
  const [archivePage, setArchivePage] = useState<{reports: Report[]; total: number}>();
  const [summary, setSummary] = useState<Summary>();
  const [zh, setZh] = useState<string | null>(null);
  const [detail, setDetail] = useState<{report: Report; facts: Fact[]; matched: number}>();
  const archiveRefresh = data?.reports[0]?.report_id;

  function setSettings(settings: Settings) {
    setDraft(settings); setFocus(settings.focus.join("\n")); setNiches(settings.poe_urls.join("\n"));
  }
  async function read(signal?: AbortSignal) {
    const order = ++readOrder.current.issued;
    const next = await apiRequest<Inbox>(path, {signal});
    if (!signal?.aborted && order > readOrder.current.applied) {
      readOrder.current.applied = order;
      setData(next);
    }
    return next;
  }
  useEffect(() => {
    const controller = new AbortController();
    const query = new URLSearchParams(window.location.search);
    setArchiveScope((query.get("category_scope") ?? "").slice(0, 80));
    const report = query.get("amazon_report");
    if (report && /^[a-f0-9]{32}$/.test(report)) {
      setDetailId(report);
      setKeyword((query.get("amazon_keyword") ?? "").slice(0, 200));
    }
    read(controller.signal).then(next => {
      if (!controller.signal.aborted) setSettings(next.settings);
    }).catch(() => { if (!controller.signal.aborted) setError("暂时无法读取 Amazon 报表工作台"); });
    const id = window.setInterval(() => void read(controller.signal).catch(() => {}), 4000);
    return () => { controller.abort(); window.clearInterval(id); };
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    const query = new URLSearchParams({category_scope:archiveScope, offset:String(archiveOffset)});
    apiRequest<{reports: Report[]; total: number}>(`${path}/archive?${query}`, {signal:controller.signal})
      .then(value => { if (!controller.signal.aborted) setArchivePage(value); })
      .catch(() => { if (!controller.signal.aborted) setError("暂时无法读取分类归档"); });
    return () => controller.abort();
  }, [archiveScope, archiveOffset, archiveRefresh]);
  useEffect(() => {
    const controller = new AbortController();
    setSummary(undefined);
    apiRequest<Summary>(`${path}/summary?${new URLSearchParams({category_scope:archiveScope})}`, {signal:controller.signal})
      .then(value => { if (!controller.signal.aborted) setSummary(value); })
      .catch(() => { if (!controller.signal.aborted) setError("暂时无法读取类目汇总"); });
    return () => controller.abort();
  }, [archiveScope, archiveRefresh]);
  useEffect(() => {
    if (!detailId) { setDetail(undefined); return; }
    const controller = new AbortController();
    setDetail(undefined);
    apiRequest<{report: Report; facts: Fact[]; matched: number}>(`${path}/${encodeURIComponent(detailId)}?${new URLSearchParams({keyword,category_scope:archiveScope})}`,
      {signal:controller.signal}).then(value => { if (!controller.signal.aborted) setDetail(value); })
      .catch(() => { if (!controller.signal.aborted) setError("暂时无法读取报表"); });
    return () => controller.abort();
  }, [detailId, keyword, archiveScope]);

  async function submit<T = unknown>(action: string, route: string, payload?: object, method = "POST", onResult?: (value: T) => string | void) {
    setBusy(action); setError(""); setNotice("");
    try {
      const response = await apiRequest<T>(path + route, { method,
        ...(payload ? { body: JSON.stringify(payload) } : {}) });
      const resultNotice = onResult?.(response);
      setNotice(typeof resultNotice === "string" ? resultNotice :
        action === "browser" ? "请在打开的专用 Chrome 完成 Seller Central 登录。" :
        action === "permissions" ? "" :
        action === "archive" ? "失败任务已归档。" :
        route === "/taxonomy/sync" ? "已同步当前 POE 类目。缺少的中文名称由本机模型分批补齐，保存后自动显示。" :
        route === "/taxonomy/label" ? "已保存中文名称。" :
        method === "PUT" ? "设置已保存。" : "报表请求已提交，进度会在下方更新。");
      await read().catch(() => setError("暂时无法刷新报表状态，稍后会自动刷新。"));
    } catch (failure) {
      const message = failure instanceof ApiError ? (failure.detail as {detail?: {message?: string}})?.detail?.message : undefined;
      setError(message || (action === "permissions" ? "权限检测未完成，请稍后再试。" : "操作未完成，请核对报表状态后重试。"));
    } finally { setBusy(""); }
  }
  function checkPermission() {
    setAdvancedOpen(true);
    void submit<Permission>("permissions", "/permissions", undefined, "POST", permission => {
      readOrder.current.applied = readOrder.current.issued;
      setData(current => current ? {...current, permission} : current);
    });
  }
  const week = data?.week[1];
  const permission = data?.permission;
  const remaining = data?.storage ? Math.max(0, data.storage.weekly_limit - data.storage.weekly_used) : undefined;
  const browserWeeklyLimit = data?.storage?.browser_weekly_limit ?? 2 * 1024 ** 2;
  const scopes = data?.scopes ?? [];
  const scopeIndex = new Map(scopes.map(node => [node.id, node]));
  const monitorScope = draft?.monitor_scope ?? "";
  const scopeNode = scopeIndex.get(monitorScope);
  const clickedFilter = draft?.clicked_filter?.trim() ?? "";
  const savedScope = data?.settings.monitor_scope ?? "";
  const savedClickedFilter = data?.settings.clicked_filter?.trim() ?? "";
  const focusLines = settingLines(focus);
  const nicheLinks = settingLines(niches);
  const unsavedCustomWeekly = !monitorScope && (Boolean(savedScope) || clickedFilter !== savedClickedFilter ||
    focusLines.join("\n") !== data?.settings.focus.join("\n"));
  const unsavedCustomPoe = !monitorScope && (Boolean(savedScope) || nicheLinks.join("\n") !== data?.settings.poe_urls.join("\n"));
  const weeklyKeyword = monitorScope ? scopeNode?.search_term : data?.settings.focus[0];
  const weeklyClickedFilter = monitorScope ? clickedFilter : savedClickedFilter;
  const weeklyBlock = isBroadCategory(monitorScope) || (monitorScope && !weeklyKeyword)
    ? "请在「报表获取设置」中选择具体的 POE 细分市场或研究子类目，再下载周报。"
    : unsavedCustomWeekly ? "请先保存自定义研究词和分类设置，再下载周报。"
    : !weeklyKeyword && !weeklyClickedFilter ? "请先填写并保存至少一个自定义研究词，再下载周报。" : "";
  const chineseName = zh ?? scopeNode?.zh ?? "";

  function downloadBrowserReport(kind: BrowserReportKind) {
    if (busy || !draft || (kind === "search_terms" ? !week || weeklyBlock : unsavedCustomPoe)) return;
    const payload = monitorScope ? {kind, scope: monitorScope, clicked_filter: clickedFilter} : {kind};
    void submit<{jobs: Job[]}>(kind, "/browser/download", payload, "POST", ({jobs}) => {
      if (kind === "poe" && !jobs.length) return "当前范围暂无可下载的 POE 细分市场，请核对细分市场链接或同步子类目。";
      if (jobs.some(job => job.status === "blocked" || job.status === "failed")) return "已有同范围任务未完成，请在报表任务中查看原因。";
      if (jobs.length && jobs.every(job => job.status === "finished")) return "此范围已有入库报表，可在「已归档报告」中查看。";
    });
  }
  return <section id="amazon-reports" className="space-y-4 rounded-xl border border-teal-200 bg-white p-4">
    <header className="flex flex-wrap items-start justify-between gap-3">
      <div><h3 className="text-lg font-semibold">Amazon 报表</h3>
        <p className="mt-1 text-sm text-slate-600">美国站 · POE 与热门搜索词入库后自动补到「灵感」。</p></div>
      <button type="button" disabled={!!busy} className="btn-light" onClick={() => void submit("browser", "/browser/open")}>打开卖家后台</button>
    </header>
    {notice && <p role="status" className="text-sm text-teal-800">{notice}</p>}
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
    {hasUntranslatedPoeCategories(scopes) && <p className="text-xs text-slate-600">本机模型分批补齐中文名称，保存后自动显示。也可在报表获取设置中选中类目并手工调整。</p>}
    {data?.storage && <p className="rounded border border-teal-100 bg-teal-50 px-3 py-2 text-sm text-teal-950">
      本周自动报表已用 {size(data.storage.weekly_used)} / {size(data.storage.weekly_limit)}。新增小报表原件保留 {data.storage.original_days} 天，合计上限 {size(data.storage.original_limit)}。结构化记录保留 {data.storage.structured_weeks} 周。
    </p>}
    {data?.settings.browser_weekly && isBroadCategory(savedScope) && <p role="status" className="rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-900">
      当前定时周报设置为上级类目。请在「报表获取设置」中选择具体细分市场并保存，定时任务才能下载周报。
    </p>}
    {draft && <details className="rounded-lg border border-slate-200 p-3">
      <summary className="cursor-pointer font-medium">报表获取设置</summary>
      <form className="mt-3 space-y-3" onSubmit={event => {
        event.preventDefault();
        void submit<Settings>("settings", "/settings", {...draft, focus: focusLines, poe_urls: nicheLinks}, "PUT", setSettings);
      }}>
        <div className="flex flex-wrap gap-x-5 gap-y-2 text-sm">
          {([["watch_downloads","自动导入收件箱的小报表"],["browser_poe","每周下载 POE"],
            ["browser_weekly","每周下载筛选后的 Search Terms"]] as const).map(([key,label]) =>
            <label key={key} className="flex items-center gap-2"><input type="checkbox" checked={draft[key]}
              onChange={event => setDraft({...draft,[key]:event.target.checked})}/>{label}</label>)}
        </div>
        <AmazonCategoryPicker options={scopes} value={monitorScope} label="监测类目"
          emptyLabel="自定义研究词" onChange={scope => {
            if (scope === monitorScope) return;
            setDraft({...draft, monitor_scope: scope, clicked_filter: ""});
            setZh(null);
          }} />
        {scopeNode?.kind === "browse" && <button type="button" className="btn-light" disabled={!!busy}
          onClick={() => void submit("sync", "/taxonomy/sync", {scope:scopeNode.id})}>同步 POE 子类目和细分市场</button>}
        {scopeNode && scopeNode.kind !== "research" && <details key={scopeNode.id} open={!scopeNode.zh || zh !== null}>
          <summary className="cursor-pointer text-sm">调整中文名称</summary>
          <div className="mt-2 flex flex-wrap items-end gap-2">
            <label className="text-sm">中文名称
              <input className="field mt-1 block max-w-64" value={chineseName} maxLength={120} onChange={event=>setZh(event.target.value)} />
            </label>
            <button type="button" className="btn-light" disabled={!!busy || !chineseName.trim() || chineseName.trim() === scopeNode.zh}
              onClick={()=>void submit("label", "/taxonomy/label", {scope:scopeNode.id,name_zh:chineseName.trim()}, "PUT")}>保存中文</button>
          </div>
        </details>}
        <label className="block text-sm">Search Terms 最高点击分类
          <input className="field mt-1" list="aba-click-categories" maxLength={120} placeholder="使用卖家后台的原始英文项，例如 Wireless"
            value={draft.clicked_filter ?? ""} onChange={event=>setDraft({...draft,clicked_filter:event.target.value})} />
          <datalist id="aba-click-categories">{data?.aba_categories?.map(item => <option key={item.en} value={item.en} label={`${item.zh} / ${item.en}`} />)}</datalist>
          <span className="mt-1 block text-xs text-slate-600">可为本次周报叠加 Amazon 点击分类。切换监测类目会清空此项。</span>
        </label>
        <div className="grid gap-3 lg:grid-cols-2">
          <label className="text-sm">自定义研究词（每行一个）
            <textarea className="field mt-1" rows={4} value={focus} onChange={event => setFocus(event.target.value)}/>
            <span className="mt-1 block text-xs text-slate-600">{draft.monitor_scope ? "当前使用所选类目的观察词。" : "定时任务按顺序补齐缺少数据的词。"}</span>
          </label>
          <label className="text-sm">POE 细分市场链接（每行一个）
            <textarea className="field mt-1" rows={4} value={niches} onChange={event => setNiches(event.target.value)}/>
          </label>
        </div>
        <button type="submit" className="btn-dark" disabled={!!busy}>保存设置</button>
      </form>
    </details>}
    <div className="space-y-3 rounded-lg border border-teal-100 bg-teal-50/40 p-3">
      <div>
        <h4 className="font-medium">细分市场搜索词周报</h4>
        {permission?.status === "denied" && <p className="mt-1 text-sm text-amber-900">全量 API 访问被拒。仍可使用下方网页筛选下载，结果仅覆盖所选搜索词。</p>}
        <p className="mt-1 text-xs text-slate-600">卖家后台按关键词近似匹配搜索词。筛选结果可能跨商品类目，同一细分市场的部分词也可能没有命中。</p>
      </div>
      {draft && <dl className="grid gap-2 text-sm sm:grid-cols-3">
        <div><dt className="text-xs text-slate-600">本次类目</dt><dd className="break-words font-medium">
          {scopeNode ? displayCategory(scopeNode) : monitorScope || "自定义研究词"}</dd></div>
        <div><dt className="text-xs text-slate-600">本次 Amazon 搜索词</dt><dd className="break-words font-medium">{weeklyKeyword || "未指定"}</dd></div>
        <div><dt className="text-xs text-slate-600">本次最高点击分类</dt><dd className="break-words font-medium">{weeklyClickedFilter || "不限"}</dd></div>
      </dl>}
      {draft && weeklyBlock && <p role="status" className="text-sm text-amber-900">{weeklyBlock}</p>}
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" className="btn-dark" disabled={!!busy || !draft || !week || !!weeklyBlock}
          onClick={() => downloadBrowserReport("search_terms")}>下载细分周报</button>
        {data && <span className="text-xs text-slate-600">{lastSuccess(data, "browser_weekly")}</span>}
      </div>
      <p className="text-xs text-slate-600">每份周报最多 {size(browserWeeklyLimit)}{remaining !== undefined && `，本周下载容量剩余 ${size(remaining)}`}，超过容量会停止下载。</p>
      <div className="flex flex-wrap items-center gap-2 border-t border-teal-100 pt-3">
        <button type="button" className="btn-light" disabled={!!busy || !draft || unsavedCustomPoe}
          onClick={() => downloadBrowserReport("poe")}>下载 POE</button>
        {data && <span className="text-xs text-slate-600">{lastSuccess(data, "browser_poe")}</span>}
        {draft && unsavedCustomPoe && <span className="text-xs text-amber-900">请先保存 POE 设置。</span>}
      </div>
    </div>
    <details id="amazon-report-permissions" className="rounded-lg border border-slate-200 p-3" ref={permissionPanel} open={advancedOpen}
      onToggle={event => setAdvancedOpen(event.currentTarget.open)}>
      <summary className="cursor-pointer font-medium">SP-API 报表权限与历史记录</summary>
      <div className="mt-2 space-y-2">
        <p className="text-xs text-slate-600">权限检测只读取报告列表。列表访问成功，创建周报仍可能被 Amazon 拒绝。</p>
        {permission && <div role="status" className={`rounded-md px-3 py-2 text-sm ${permission.status === "ok" ? "bg-teal-50 text-teal-900" : "bg-amber-50 text-amber-900"}`}>
          <p className="font-medium">{permissionLabels[permission.status]}</p>
          <p>{permission.message}</p>
          <p className="mt-1 break-all text-xs">检测于 {dateTime(permission.checked_at)}
            {permission.error_code && ` · ${permission.error_code}`}
            {permission.request_id && ` · 请求 ID ${permission.request_id}`}</p>
        </div>}
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" className="btn-light" disabled={!!busy || !data} onClick={checkPermission}>
            {busy === "permissions" ? "检测中…" : "检测 API 报表权限"}
          </button>
          {permission?.status === "ok" && week && <button type="button" className="btn-light" disabled={!!busy}
            onClick={() => void submit("weekly","/weekly",{period_end:week})}>申请全量周报（{week}）</button>}
          {data && <span className="text-xs text-slate-600">{lastSuccess(data, "api")}</span>}
        </div>
      </div>
    </details>
    {data && <div>
      <h4 className="mb-1 font-medium">本机报表收件箱</h4>
      <p className="break-all text-xs text-slate-600">手动下载的 Amazon 报表可存到 <code>{data.inbox_path}</code></p>
      <p className="mt-1 text-xs text-slate-600">{lastSuccess(data, "downloads")}</p>
      {data.sources.length > 0 && <ul className="divide-y divide-slate-200">{data.sources.slice(0,8).map(file => <li key={file.source_id}
        className="flex flex-wrap items-center justify-between gap-2 py-2">
        <span className="min-w-0 break-all text-sm">{file.name} · {size(file.size)}</span>
        <button type="button" className="btn-light" disabled={!!busy} onClick={() => void submit(file.source_id, "/downloads",
          {source_id:file.source_id})}>{data.storage && file.size > data.storage.weekly_limit ? "只提取匹配行" : "导入报告"}</button>
      </li>)}</ul>}
    </div>}
    {!!data?.jobs.length && <div>
      <h4 className="mb-1 font-medium">报表任务</h4>
      <ul className="divide-y divide-slate-200">{data.jobs.slice(0,8).map(job => {
        const failed = job.status === "blocked" || job.status === "failed";
        const apiJob = job.channel === "api";
        const jobPath = `/jobs/${encodeURIComponent(job.job_id)}`;
        const diagnostic = [job.failed_stage && `阶段 ${stageLabels[job.failed_stage] || job.failed_stage}`,
          job.error_code, job.request_id && `请求 ID ${job.request_id}`].filter(Boolean).join(" · ");
        return <li key={job.job_id} className="flex flex-wrap items-center justify-between gap-2 py-2">
          <div className="min-w-0 text-sm"><span className="break-all">{job.name}</span>
            <span className="ml-2 text-slate-600">{statusLabels[job.status] || job.status}</span>
            {job.error && <p className="text-xs text-amber-800">{job.error}</p>}
            {job.status === "finished" && job.channel === "browser_weekly" && job.report_id && job.focus?.[0] &&
              <Link className="ml-2 text-teal-800 underline" href={`/opportunities?${new URLSearchParams({keyword:job.focus[0], category_scope:job.requested_scope || ""})}`}>用本次搜索词发现商品</Link>}
            {diagnostic && <p className="break-all text-xs text-slate-600">{diagnostic}</p>}
          </div>
          {failed && <div className="flex flex-wrap gap-2">
            {job.action === "check_permission" && <button type="button" className="btn-light" disabled={!!busy}
              aria-controls="amazon-report-permissions" onClick={() => {
                checkPermission();
                permissionPanel.current?.scrollIntoView({block: "nearest"});
              }}>检测权限</button>}
            {job.action === "configure" && <Link className="btn-light" href="/settings">检查 SP-API 配置</Link>}
            {apiJob && job.action === "reapply" && permission?.status === "ok" && job.period_end &&
              <button type="button" className="btn-light" disabled={!!busy} onClick={() => void submit(job.job_id,"/weekly",{period_end:job.period_end})}>按原周重新申请</button>}
            {(!apiJob || (job.action === "retry" && permission?.status !== "denied")) && <button type="button" className="btn-light" disabled={!!busy}
              onClick={() => void submit(job.job_id, `${jobPath}/retry`)}>重试</button>}
            {apiJob && <button type="button" className="btn-light" disabled={!!busy}
              onClick={() => void submit("archive", `${jobPath}/archive`)}>归档失败任务</button>}
          </div>}
        </li>;
      })}</ul>
    </div>}
    {archivePage && <div>
      <h4 className="mb-1 font-medium">已归档报告</h4>
      <AmazonCategoryPicker options={scopes} value={archiveScope} label="归档与汇总类目"
        onChange={scope => { setArchiveScope(scope); setArchiveOffset(0); setDetailId(""); }} />
      <p className="mt-1 text-xs text-slate-600">此处只筛选已归档资料。本次下载范围在「报表获取设置」中选择。</p>
      {summary && <div className="my-3 space-y-2 rounded-md border border-teal-100 bg-teal-50/40 p-3 text-sm">
        <h5 className="font-semibold">类目趋势汇总</h5>
        {summary.terms ? <>
          <p>{summary.terms} 个买家原词 · {summary.periods.length} 个有效周</p>
          <p>排名上升 {summary.trends.rising} · 下降 {summary.trends.falling} · 持平 {summary.trends.stable} · 样本不足 {summary.trends.insufficient}</p>
          {summary.rising.length > 0 && <ul className="divide-y divide-teal-100" aria-label="排名上升的搜索词">{summary.rising.map(term => <li key={term.keyword} className="flex flex-wrap justify-between gap-2 py-1">
            <Link className="text-teal-800 underline" href={`/opportunities?${new URLSearchParams({keyword:term.keyword,category_scope:archiveScope})}`}>{term.keyword}</Link>
            <span>前 4 周 #{term.trend.prior_rank.toLocaleString()} → 近 4 周 #{term.trend.recent_rank.toLocaleString()}</span>
          </li>)}</ul>}
          {summary.poe.length > 0 && <ul className="divide-y divide-teal-100" aria-label="POE 需求样本">{summary.poe.map(term => <li key={term.keyword} className="flex flex-wrap justify-between gap-2 py-1">
            <Link className="text-teal-800 underline" href={`/opportunities?${new URLSearchParams({keyword:term.keyword,category_scope:archiveScope})}`}>{term.keyword}</Link>
            <span>POE · 360 天 {term.poe.search_volume.toLocaleString()} 次
              {term.poe.growth90 != null && ` · 90 天增长 ${(term.poe.growth90 * 100).toFixed(1)}%`} · {term.poe.date}</span>
          </li>)}</ul>}
        </> : <p>这个类目暂无已归档的关键词数据。</p>}
      </div>}
      {archivePage.total === 0 && <p className="py-2 text-sm text-slate-600">当前类目没有归档记录。</p>}
      <ul className="divide-y divide-slate-200">{archivePage.reports.map(item => {
        const requested = scopeIndex.get(item.requested_scope ?? "");
        return <li key={item.report_id} className="flex flex-wrap items-center justify-between gap-2 py-2">
        <div className="min-w-0 break-all text-sm">{item.niche || item.display_name}
          <span className="ml-2 text-slate-600">{item.period_end} · 入库 {item.retained}/{item.rows} 行 · {size(item.size)}
            {item.filter_verified ? " · 搜索条件已核验" : ""}
            {item.matched_rows != null && ` · 匹配 ${item.matched_rows} 行`}</span>
          {item.original_state && item.original_state !== "managed" && <span className="ml-2 text-slate-600">
            {item.original_state === "source_only" ? "原件在收件箱" : item.original_state === "expired" ? "原件保留期已结束" : "结构化记录"}</span>}
          {item.clicked_filter && <span className="block text-xs text-slate-600">Amazon 最高点击分类筛选 · {item.clicked_filter}</span>}
          {item.requested_scope && <span className="block text-xs text-slate-600">请求类目 · {requested ? displayCategory(requested) : item.requested_scope}</span>}
        </div>
        <button type="button" className="btn-light" aria-expanded={detailId===item.report_id}
          onClick={() => {setDetailId(detailId===item.report_id?"":item.report_id);setKeyword("");}}>查看搜索词</button>
      </li>;
      })}</ul>
      {archivePage.total > 24 && <div className="mt-2 flex gap-2">
        <button className="btn-light" disabled={archiveOffset === 0} onClick={() => setArchiveOffset(Math.max(0, archiveOffset - 24))}>上一页</button>
        <button className="btn-light" disabled={archiveOffset + 24 >= archivePage.total} onClick={() => setArchiveOffset(archiveOffset + 24)}>下一页</button>
      </div>}
    </div>}
    {detailId && <div className="space-y-2 rounded-lg border border-slate-200 p-3">
      <label className="block text-sm">筛选已归档搜索词<input className="field mt-1" value={keyword}
        onChange={event=>setKeyword(event.target.value)} /></label>
      {detail && <>
        <p className="text-xs text-slate-600">检索到 {detail.matched} 条 · 截止 {detail.report.period_end}</p>
        <ul className="max-h-72 divide-y divide-slate-100 overflow-auto">
          {detail.facts.map(fact => <li key={fact.row} className="flex flex-wrap justify-between gap-2 py-2 text-sm">
            <span className="break-words">{fact.keyword}{fact.category?.keyword_zh && ` · ${fact.category.keyword_zh}`}
              {fact.category && <span className="block text-xs font-medium text-teal-900">{categoryPath(fact.category)}</span>}
              {!!fact.clicked_categories?.length && <span className="block text-xs text-slate-600">Amazon 点击分类 · {fact.clicked_categories.join(" / ")}</span>}</span>
            <span className="text-slate-600">{fact.search_volume != null ? `过去 360 天 ${fact.search_volume.toLocaleString()} 次` :
              fact.frequency_rank != null ? `搜索频率排名 #${fact.frequency_rank}` : ""} · 来源第 {fact.row} 行</span>
          </li>)}
        </ul>
      </>}
    </div>}
  </section>;
}
