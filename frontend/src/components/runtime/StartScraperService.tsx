"use client";

import {useState} from "react";
import {ApiError,apiRequest} from "@/lib/api";

type ServiceResult={service_ready:boolean;started:boolean;browser_ready:boolean|null};
export default function StartScraperService({onReady,serviceOnline=false}:{serviceOnline?:boolean;onReady?:(result:ServiceResult)=>void}){
  const [busy,setBusy]=useState(false);const [message,setMessage]=useState("");const [failed,setFailed]=useState(false);
  const start=async()=>{setBusy(true);setMessage("");setFailed(false);try{const data=await apiRequest<ServiceResult>("/api/v1/supply-chain/scraper-service/start",{method:"POST"},60000);onReady?.(data);setMessage(data.service_ready ? "本地采集服务已就绪；采集许可、导航额度和浏览器需分别确认。" : "本地采集服务尚未就绪。");}catch(e){const payload=e instanceof ApiError ? e.detail as any : null;setFailed(true);setMessage(typeof payload?.message === "string" ? payload.message : typeof payload?.detail?.message === "string" ? payload.detail.message : e instanceof Error && e.message !== "[object Object]" ? e.message : "本地服务启动失败，请检查后端状态。");}finally{setBusy(false);}};
  return <div className="inline-flex flex-wrap items-center gap-2"><button type="button" onClick={()=>void start()} disabled={busy} className="btn-light disabled:opacity-50">{busy ? "正在启动本地服务…" : "启动本地采集服务"}</button>{message && !(failed && serviceOnline) && <span role={failed ? "alert" : "status"} className={`text-xs ${failed ? "text-amber-800" : "text-slate-600"}`}>{message}</span>}</div>;
}
