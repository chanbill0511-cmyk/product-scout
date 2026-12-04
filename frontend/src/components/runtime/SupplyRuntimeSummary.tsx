"use client";

import {useEffect,useState} from "react";
import Link from "next/link";
import {apiRequest} from "@/lib/api";

type Runtime = {provider:string;policy:{enabled:boolean;revision:number};last_attempt:{status:string;started_at:string;error_code:string|null}|null};
type Budget={day_utc:string;used:number;remaining:number};
export type ScraperPlans={search_first_page_max:number;search_extra_page_max:number;detail_max:number;store_max:number};
export default function SupplyRuntimeSummary({onRemaining,onPlans,refreshKey=0}:{onRemaining?:(remaining:number|null)=>void;onPlans?:(plans:ScraperPlans|null)=>void;refreshKey?:number}){
  const [state,setState]=useState<Runtime|null>(null);const [failed,setFailed]=useState(false);
  const [budget,setBudget]=useState<Budget|null>(null);
  useEffect(()=>{let cancelled=false;apiRequest<{providers:Runtime[]}>("/api/v1/settings/runtime").then(d=>{if(!cancelled)setState(d.providers.find(p=>p.provider==="scraper_1688") || null);}).catch(()=>{if(!cancelled)setFailed(true)});apiRequest<{budget:Budget;plans?:ScraperPlans}>("/api/v1/settings/runtime/scraper-control").then(d=>{if(!cancelled){setBudget(d.budget);onRemaining?.(d.budget?.remaining ?? null);onPlans?.(d.plans ?? null);}}).catch(()=>{if(!cancelled){setBudget(null);onRemaining?.(null);onPlans?.(null);}});return()=>{cancelled=true}},[refreshKey,onRemaining,onPlans]);
  return <div className="mb-3 text-xs text-slate-500">{failed ? "采集许可暂不可读取" : !state ? "正在读取采集许可…" : `采集许可${state.policy.enabled ? "已启用" : "已关闭"}`} · {budget ? `UTC 导航剩余 ${budget.remaining}` : "导航额度未知"} · <Link href="/settings#scraper-control" className="text-blue-700 underline">许可与额度</Link></div>;
}
