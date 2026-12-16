"use client";

import {useEffect,useState} from "react";
import {ApiError,apiRequest} from "@/lib/api";
import ScraperAttempts from "./ScraperAttempts";
import ConflictResults from "./ConflictResults";
import StartScraperService from "./StartScraperService";

type Attempt={attempt_id:string;provider:string;operation:string;trigger:string;status:string;started_at:string;finished_at:string|null;http_status:number|null;error_code:string|null};
type Provider={provider:"amazon_sp"|"scraper_1688"|"candidate_summary_ai";configured:boolean;capability:"unconfigured"|"configured_unverified"|"verified"|"degraded";verification:{at:string;operation:string;marketplace?:string|null;entity_type?:string|null;entity_id?:string|null}|null;policy:{revision:number;enabled:boolean;daily_limit:number|null;scheduled_enabled:boolean;scheduled_project_ids:string[]};budget:{day_utc:string;unit:string;used:number;remaining:number|null}|null;last_attempt:Attempt|null};
type Scraper={policy:{revision:number;enabled:boolean;pages_per_minute:number;max_listing_pages:number;max_navigation_pages_per_task:number;max_pending_tasks:number;max_task_attempts:number};budget:{day_utc:string;unit:string;used:number};rate?:{used:number;limit:number};waiting_seconds:number;state:{blocked_until?:string;status:string;last_verified_at:string|null;last_error:string|null};throttle:unknown;queue:unknown};
type Draft={enabled:boolean;daily_limit:string;scheduled_enabled:boolean;scheduled_project_ids:string[]};
const label=(p:Provider["provider"])=>p === "amazon_sp" ? "Amazon SP-API" : p === "candidate_summary_ai" ? "候选 AI 摘要" : "ProductScout 采集许可";
const time=(s:string|null|undefined)=>s ? new Date(s).toLocaleString("zh-CN") : "尚无记录";
const scraperBounds:Record<string,[number,number]>={pages_per_minute:[1,30],max_listing_pages:[1,10],max_navigation_pages_per_task:[1,100],max_pending_tasks:[1,100],max_task_attempts:[1,3]};
const errorMessage=(e:unknown)=>{const detail=e instanceof ApiError ? (e.detail as any)?.detail : null;return typeof detail?.message === "string" ? detail.message : e instanceof Error && e.message !== "[object Object]" ? e.message : "设置未保存，请检查输入或服务状态。";};
const scraperState=(value:string)=>({disabled:"已关闭",configured_unverified:"已配置，尚未验证",verified:"已验证",degraded:"最近尝试失败或暂停"} as Record<string,string>)[value] || "状态未知";
const attemptFailure=(value:string)=>({TIMEOUT:"请求超时",AUTH_REQUIRED:"需要登录或验证",INTEGRATION_DISABLED:"外部调用已关闭",DAILY_LIMIT:"每日额度已用完",PROCESS_INTERRUPTED:"进程中断"} as Record<string,string>)[value] || "请求未完成";
const attemptStatus=(s:string)=>({running:"进行中",succeeded:"成功",failed:"失败",interrupted:"中断"} as Record<string,string>)[s] || s;
const draftFor=(p:Provider):Draft=>({enabled:p.policy.enabled,daily_limit:p.policy.daily_limit == null ? "" : String(p.policy.daily_limit),scheduled_enabled:p.policy.scheduled_enabled,scheduled_project_ids:p.policy.scheduled_project_ids || []});

export default function RuntimeControls({refreshVersion=0}:{refreshVersion?:number}){
  const [providers,setProviders]=useState<Provider[]>([]); const [day,setDay]=useState("");
  const [drafts,setDrafts]=useState<Record<string,Draft>>({}); const [draftRevisions,setDraftRevisions]=useState<Record<string,number>>({}); const [conflicts,setConflicts]=useState<Record<string,boolean>>({}); const [loadedConflicts,setLoadedConflicts]=useState<Record<string,boolean>>({});
  const [error,setError]=useState(""); const [notice,setNotice]=useState(""); const [busy,setBusy]=useState("");
  const [attempts,setAttempts]=useState<Record<string,Attempt[]>>({});
  const [scraper,setScraper]=useState<Scraper|null>(null); const [scraperDraft,setScraperDraft]=useState<Scraper["policy"]|null>(null); const [scraperConflict,setScraperConflict]=useState(false); const [scraperLatestLoaded,setScraperLatestLoaded]=useState(false); const [scraperError,setScraperError]=useState("");
  const [projects,setProjects]=useState<Array<{project_id:string;name:string}>>([]);
  useEffect(()=>{void (async()=>{try{const d=await apiRequest<{day_utc:string;providers:Provider[]}>("/api/v1/settings/runtime");setProviders(d.providers);setDay(d.day_utc);setDrafts(Object.fromEntries(d.providers.map(p=>[p.provider,draftFor(p)])));setDraftRevisions(Object.fromEntries(d.providers.map(p=>[p.provider,p.policy.revision])));if(d.providers.some(p=>p.policy.scheduled_enabled))void loadProjects();}catch{setError("运行控制读取失败，请稍后重试。");}})();},[]);
  const refreshOne=async(id:Provider["provider"])=>{const d=await apiRequest<{day_utc:string;providers:Provider[]}>("/api/v1/settings/runtime");const next=d.providers.find(p=>p.provider===id);if(next)setProviders(current=>current.map(p=>p.provider===id?next:p));setDay(d.day_utc);if(id==="amazon_sp")void loadProjects();return next};
  useEffect(()=>{if(refreshVersion>0)void refreshOne("amazon_sp").catch(()=>setError("运行状态更新失败，请重新打开设置查看。"));},[refreshVersion]);
  const update=async(p:Provider)=>{const d=drafts[p.provider];if(!d||conflicts[p.provider])return;setBusy(p.provider);setError("");setNotice("");try{const body=p.provider === "amazon_sp" ? {enabled:d.enabled,daily_limit:Number(d.daily_limit),scheduled_enabled:d.scheduled_enabled,scheduled_project_ids:d.scheduled_project_ids} : p.provider === "candidate_summary_ai" ? {enabled:d.enabled,daily_limit:Number(d.daily_limit)} : {enabled:d.enabled};const next=await apiRequest<Provider>(`/api/v1/settings/runtime/${p.provider}`,{method:"PATCH",headers:{"If-Match":`\"${draftRevisions[p.provider]}\"`},body:JSON.stringify(body)});setProviders(v=>v.map(x=>x.provider===p.provider?next:x));setDrafts(v=>({...v,[p.provider]:draftFor(next)}));setDraftRevisions(v=>({...v,[p.provider]:next.policy.revision}));setNotice(`${label(p.provider)}设置已保存。`);}catch(e){if(e instanceof ApiError && e.status===409){setConflicts(v=>({...v,[p.provider]:true}));try{await refreshOne(p.provider);setLoadedConflicts(v=>({...v,[p.provider]:true}));setError(`${label(p.provider)}设置已被更改，最新设置已读取；你的输入已保留，请核对后允许重试。`);}catch{setLoadedConflicts(v=>({...v,[p.provider]:false}));setError("设置已变更，最新版本读取失败；输入已保留。请重新读取最新设置。");}}else setError(errorMessage(e));}finally{setBusy("");}};
  const loadAttempts=async(id:Provider["provider"])=>{try{const d=await apiRequest<{attempts:Attempt[]}>(`/api/v1/settings/runtime/attempts?provider=${id}&limit=50`);setAttempts(v=>({...v,[id]:d.attempts}));}catch{setError("尝试记录读取失败。");}};
  const openScraper=async(preserve=false)=>{setScraperError("");try{const d=await apiRequest<Scraper>("/api/v1/settings/runtime/scraper-control");setScraper(d);setScraperLatestLoaded(true);if(!preserve)setScraperDraft(d.policy);}catch{setScraperLatestLoaded(false);setScraperError("本地采集服务离线或不可用；未启动服务，也未修改配置。");}};
  const saveScraper=async()=>{if(!scraper||!scraperDraft||scraperConflict)return;setBusy("scraper-control");setScraperError("");setNotice("");try{const policy={enabled:scraperDraft.enabled,pages_per_minute:scraperDraft.pages_per_minute,max_listing_pages:scraperDraft.max_listing_pages,max_navigation_pages_per_task:scraperDraft.max_navigation_pages_per_task,max_pending_tasks:scraperDraft.max_pending_tasks,max_task_attempts:scraperDraft.max_task_attempts};const d=await apiRequest<Scraper>("/api/v1/settings/runtime/scraper-control",{method:"PATCH",headers:{"If-Match":`\"${scraper.policy.revision}\"`},body:JSON.stringify(policy)});setScraper(d);setScraperDraft(d.policy);setNotice("1688 访问频率和任务设置已保存。");}catch(e){if(e instanceof ApiError && e.status===409){setScraperConflict(true);setScraperLatestLoaded(false);await openScraper(true);}else setScraperError(errorMessage(e));}finally{setBusy("");}};
  const loadProjects=async()=>{if(projects.length)return;try{const d=await apiRequest<{records:Array<{project_id:string;name:string}>}>("/api/v1/candidates");setProjects(d.records);}catch{setError("候选列表读取失败，请稍后重试。");}};
  return <section className="mb-8 rounded-xl border border-slate-300 bg-white p-5"><h3 className="text-lg font-semibold text-slate-900">外部运行控制</h3><p className="mt-1 text-xs leading-5 text-slate-500">Amazon SP-API 和候选 AI 摘要按 UTC 日期计算额度。1688 按最近 60 秒控制访问频率，每日访问量仅作统计。</p>{day && <p className="mt-2 text-xs text-slate-500">UTC 日期：{day}</p>}{error && <p role="alert" className="mt-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">{error}</p>}{notice && !notice.startsWith("1688") && <p className="mt-3 text-sm text-emerald-700">{notice}</p>}
    <div className="mt-4 space-y-4">{providers.map(p=>{const d=drafts[p.provider];if(!d)return null;return <div id={`runtime-${p.provider}`} key={p.provider} className="rounded-lg border border-slate-200 p-4"><div className="flex flex-wrap justify-between gap-2"><div><h4 className="font-medium text-slate-900">{label(p.provider)}</h4><p className="mt-1 text-xs text-slate-500">{p.capability === "verified" ? `最近成功操作 ${time(p.verification?.at)} · ${p.verification?.operation || "操作未知"}${p.verification?.marketplace ? ` · ${p.verification.marketplace}` : ""}${p.verification?.entity_id ? ` · ${p.verification.entity_type || "对象"} ${p.verification.entity_id}` : ""}` : p.capability === "degraded" ? `曾有成功操作，最近尝试失败 · ${time(p.verification?.at)}` : p.configured ? "已配置，尚未线上验证" : p.provider === "amazon_sp" ? "未配置或授权获取中" : p.provider === "candidate_summary_ai" ? "尚未验证摘要模型" : "本地服务尚未验证"}</p></div><span className="text-xs text-slate-500">版本 {p.policy.revision} · {p.policy.enabled ? "当前已启用" : "当前已关闭"}</span></div><div className="mt-4 flex flex-wrap items-end gap-4"><label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={d.enabled} onChange={e=>setDrafts(v=>({...v,[p.provider]:{...d,enabled:e.target.checked}}))}/>允许外部调用</label>{p.provider !== "scraper_1688" && <label className="text-xs text-slate-600">{p.provider === "candidate_summary_ai" ? "UTC 每日摘要模型 HTTP 尝试上限（非金额）" : "UTC 每日业务 HTTP 尝试上限"}<input type="number" min="0" max={p.provider === "candidate_summary_ai" ? 20 : 1000} step="1" value={d.daily_limit} onChange={e=>setDrafts(v=>({...v,[p.provider]:{...d,daily_limit:e.target.value}}))} className="field mt-1 w-32" /></label>}<button type="button" onClick={()=>void update(p)} disabled={busy===p.provider||!!conflicts[p.provider]||(p.provider!=="scraper_1688"&&(d.daily_limit===""||!Number.isInteger(Number(d.daily_limit))||Number(d.daily_limit)<0||Number(d.daily_limit)>(p.provider==="candidate_summary_ai"?20:1000)))} className="btn-dark disabled:opacity-50">保存运行设置</button></div>{p.budget && <p className="mt-3 text-xs text-slate-600">{p.budget.day_utc} UTC · {p.provider === "candidate_summary_ai" ? "摘要模型 HTTP 尝试（本地或云）" : "HTTP 尝试（包括令牌刷新）"}：已用 {p.budget.used}，剩余 {p.budget.remaining ?? "未知"}。{p.provider === "candidate_summary_ai" ? "额度为次数，非金额；云模型仅在明确选择时调用。" : "缓存命中不算新尝试。"}</p>}{p.provider === "scraper_1688" && <p className="mt-3 text-xs text-slate-500">下方可设置 1688 的访问频率和单次任务范围。</p>}{p.provider === "amazon_sp" && <div className="mt-3"><label className="flex items-center gap-2 text-xs text-slate-600"><input type="checkbox" checked={d.scheduled_enabled} onChange={e=>{setDrafts(v=>({...v,[p.provider]:{...d,scheduled_enabled:e.target.checked}}));if(e.target.checked)void loadProjects();}}/>允许所选候选的定时刷新</label>{d.scheduled_enabled && <div className="mt-2 max-h-32 space-y-1 overflow-auto">{projects.map(x=><label key={x.project_id} className="flex items-center gap-2 text-xs text-slate-600"><input type="checkbox" checked={d.scheduled_project_ids.includes(x.project_id)} onChange={e=>setDrafts(v=>({...v,[p.provider]:{...d,scheduled_project_ids:e.target.checked?[...d.scheduled_project_ids,x.project_id]:d.scheduled_project_ids.filter(i=>i!==x.project_id)}}))}/>{x.name}</label>)}{!projects.length && <button type="button" onClick={()=>void loadProjects()} className="text-xs text-amber-700 underline">读取候选列表</button>}</div>}</div>}{conflicts[p.provider] && <div className="mt-3 rounded-lg bg-amber-50 p-3 text-xs text-amber-900">最新版本 {p.policy.revision}：{p.policy.enabled ? "已启用" : "已关闭"}{p.policy.daily_limit != null ? `，日限额 ${p.policy.daily_limit}` : ""}{p.provider === "amazon_sp" ? `，定时刷新${p.policy.scheduled_enabled ? "已启用" : "已关闭"}，候选：${p.policy.scheduled_project_ids.map(id=>projects.find(x=>x.project_id===id)?.name || "未找到的候选").join("、") || "无"}` : ""}。{loadedConflicts[p.provider] ? <button type="button" onClick={()=>{setDraftRevisions(v=>({...v,[p.provider]:p.policy.revision}));setConflicts(v=>({...v,[p.provider]:false}));}} className="ml-2 underline">我已核对，允许手动重试</button> : <button type="button" onClick={async()=>{try{await refreshOne(p.provider);setLoadedConflicts(v=>({...v,[p.provider]:true}));}catch{setError("最新设置读取失败，输入已保留。");}}} className="ml-2 underline">重新读取最新设置</button>}</div>}<button type="button" onClick={()=>void loadAttempts(p.provider)} className="mt-3 text-xs text-amber-700 underline">查看尝试记录</button>{attempts[p.provider] && <AttemptList attempts={attempts[p.provider]}/>}</div>})}</div>
    <section id="scraper-control" className="mt-5 scroll-mt-24 rounded-xl border border-teal-900/15 p-5">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h4 className="text-base font-semibold text-teal-950">1688 访问频率与排队</h4>
          <p className="mt-1 text-xs leading-5 text-slate-600">搜索、翻页、商品详情和店铺共用一个计数。查看历史和复用缓存不计次数。</p>
        </div>
        <button type="button" disabled={busy === "scraper-control"} onClick={() => void openScraper(scraperConflict)} className="btn-light">读取采集器状态</button>
      </header>
      {!scraper && <div className="mt-3"><StartScraperService onReady={result => { if (result.service_ready) void openScraper(); }} /></div>}
      {scraperError && <p role="alert" className="mt-3 text-sm text-amber-800">{scraperError}</p>}
      {scraper && !scraper.rate && <p role="alert" className="mt-3 text-sm text-amber-800">本地服务尚未支持频率设置，请更新采集器后重新读取。</p>}
      {scraper?.rate && scraperDraft && <div className="mt-4">
        <dl className="grid grid-cols-2 gap-4 rounded-xl bg-teal-50 p-4 text-teal-950 sm:grid-cols-3">
          <div><dt className="text-xs">今日访问（UTC）</dt><dd className="mt-1 text-lg font-semibold">{scraper.budget.used} 次</dd></div>
          <div><dt className="text-xs">最近 60 秒</dt><dd className="mt-1 text-lg font-semibold">{scraper.rate.used} / {scraper.rate.limit} 次</dd></div>
          <div><dt className="text-xs">采集状态</dt><dd className="mt-1 font-semibold">{scraper.waiting_seconds ? "排队等待中" : scraperState(scraper.state.status)}</dd></div>
        </dl>
        <div className="mt-4 flex flex-wrap items-center gap-4">
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={scraperDraft.enabled} onChange={e => setScraperDraft({...scraperDraft,enabled:e.target.checked})} />
            采集器允许导航
          </label>
          <label className="flex items-center gap-2 text-sm">每 60 秒最多访问
            <input type="number" min={1} max={30} step={1} className="field max-w-20"
              value={Number.isNaN(scraperDraft.pages_per_minute) ? "" : scraperDraft.pages_per_minute}
              onChange={e => setScraperDraft({...scraperDraft,pages_per_minute:e.target.valueAsNumber})} /> 次
          </label>
        </div>
        <p className="mt-3 text-xs leading-6 text-slate-600">可设 1–30 次，默认 6 次。达到上限后自动等待，符合条件时继续。10 分钟内连续 3 次采集异常会暂停 5 分钟，遇到平台验证或限流会立即暂停。</p>
        {scraper.state.blocked_until && Date.parse(scraper.state.blocked_until) > Date.now() &&
          <p role="status" className="text-sm text-amber-900">{scraper.state.last_error === "COLLECTION_PAUSED" ? "连续异常" : "平台验证或限流"}，暂停至 {time(scraper.state.blocked_until)}</p>}
        <details className="my-4 border-y py-3 text-sm">
          <summary className="cursor-pointer text-slate-700">单次任务与队列设置</summary>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            {([["max_listing_pages","每次列表页上限"],["max_navigation_pages_per_task","每任务访问页数上限"],["max_pending_tasks","等待任务上限"],["max_task_attempts","每任务尝试上限"]] as const).map(([key,title]) =>
              <label key={key} className="text-xs text-slate-600">{title}
                <input type="number" min={scraperBounds[key][0]} max={scraperBounds[key][1]} step={1} className="field mt-1"
                  value={Number.isNaN(scraperDraft[key]) ? "" : scraperDraft[key]}
                  onChange={e => setScraperDraft({...scraperDraft,[key]:e.target.valueAsNumber})} />
              </label>)}
          </div>
        </details>
        {scraperConflict && <p role="alert" className="my-3 text-sm text-amber-800">
          设置已变更。最新版本 {scraper.policy.revision}，每分钟 {scraper.policy.pages_per_minute} 次，列表页 {scraper.policy.max_listing_pages}，每任务 {scraper.policy.max_navigation_pages_per_task} 页，队列 {scraper.policy.max_pending_tasks}，每任务尝试 {scraper.policy.max_task_attempts} 次，{scraper.policy.enabled ? "已开启" : "已关闭"}。
          {scraperLatestLoaded ? <button type="button" onClick={() => setScraperConflict(false)} className="underline">我已核对，允许手动重试</button> :
            <button type="button" onClick={() => void openScraper(true)} className="underline">重新读取最新状态</button>}
        </p>}
        <div className="flex flex-wrap items-center gap-3">
          <button type="button" onClick={() => void saveScraper()}
            disabled={busy === "scraper-control" || scraperConflict || Object.entries(scraperBounds).some(([key, bounds]) => {
              const value = scraperDraft[key as keyof typeof scraperDraft];
              return !Number.isInteger(value) || Number(value) < bounds[0] || Number(value) > bounds[1];
            })} className="btn-dark">保存采集设置</button>
          <span className="text-xs text-slate-500">最近验证 {time(scraper.state.last_verified_at)}</span>
          {notice.startsWith("1688") && <span role="status" className="text-xs text-teal-800">{notice}</span>}
        </div>
      </div>}
      <ScraperAttempts />
    </section>
    <ConflictResults />
  </section>;
}

function AttemptList({attempts}:{attempts:Attempt[]}){return <div className="mt-2 max-h-56 space-y-2 overflow-auto rounded-lg bg-slate-50 p-3">{attempts.length===0 ? <p className="text-xs text-slate-400">暂无尝试记录</p> : attempts.map(a=><div key={a.attempt_id} className="border-b border-slate-200 pb-2 text-xs text-slate-600 last:border-0"><p>{time(a.started_at)} · {a.operation} · {attemptStatus(a.status)}</p><p className="mt-1">{a.error_code ? `失败原因：${attemptFailure(a.error_code)}（${a.error_code}）` : "无失败代码"}{a.http_status != null && a.http_status > 0 ? ` · HTTP ${a.http_status}` : ""}</p></div>)}</div>}
