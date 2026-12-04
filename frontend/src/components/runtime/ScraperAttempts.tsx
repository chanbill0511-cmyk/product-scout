"use client";

import {useState} from "react";
import {apiRequest} from "@/lib/api";

type NavigationAttempt={attempt_id:string;kind:string;target:string;started_at:string;status:string;http_status:number|null;latency_seconds:number|null;error_code:string|null};
const status=(value:string)=>({started:"进行中",succeeded:"成功",failed:"失败",cancelled:"已取消",interrupted:"中断"} as Record<string,string>)[value] || value;
const failure=(value:string)=>({TIMEOUT:"请求超时",AUTH_REQUIRED:"需要登录或平台验证",COLLECTION_FAILED:"采集失败",PROCESS_INTERRUPTED:"进程中断",CANCELLED:"已取消",JOB_FINISHED:"任务结束",DAILY_LIMIT:"每日额度已用完",TASK_PAGE_LIMIT:"本任务页面额度已用完"} as Record<string,string>)[value] || "采集未完成";
const latency=(seconds:number)=>seconds < 1 ? `${Math.round(seconds * 1000)} 毫秒` : `${Number(seconds.toFixed(3))} 秒`;
export default function ScraperAttempts(){
  const [items,setItems]=useState<NavigationAttempt[]|null>(null);const [error,setError]=useState("");const [busy,setBusy]=useState(false);
  const load=async()=>{setBusy(true);setError("");try{const data=await apiRequest<{attempts:NavigationAttempt[]}>("/api/v1/settings/runtime/scraper-control/attempts?limit=50");setItems(data.attempts);}catch{setError("采集服务离线或记录不可用；未启动服务。");}finally{setBusy(false);}};
  return <div className="mt-3"><button type="button" onClick={()=>void load()} disabled={busy} className="text-xs text-amber-700 underline">{busy ? "读取中…" : "读取导航尝试记录"}</button><p className="mt-1 text-xs text-slate-500">仅按需联系本地采集服务；每次重新采集会产生新的尝试并可能消耗页面额度。</p>{error && <p role="alert" className="mt-2 text-xs text-amber-800">{error}</p>}{items && <div className="mt-2 max-h-56 space-y-2 overflow-auto rounded-lg bg-slate-50 p-3">{items.length ? items.map(item=><div key={item.attempt_id} className="border-b border-slate-200 pb-2 text-xs text-slate-600 last:border-0"><p>{new Date(item.started_at).toLocaleString("zh-CN")} · {item.kind === "search_submit" ? "搜索提交" : "页面导航"} · {status(item.status)}</p><p className="mt-1 break-all">{item.target}{item.http_status != null && item.http_status > 0 ? ` · HTTP ${item.http_status}` : ""}{item.error_code ? ` · ${failure(item.error_code)}（${item.error_code}）` : ""}{item.latency_seconds != null ? ` · ${latency(item.latency_seconds)}` : ""}</p></div>) : <p className="text-xs text-slate-400">暂无导航尝试</p>}</div>}</div>;
}
