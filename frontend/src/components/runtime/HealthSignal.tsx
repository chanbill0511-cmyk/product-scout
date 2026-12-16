"use client";
import { useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";
import Link from "next/link";

export const MONITORING_SETTINGS_CHANGED = "productscout-monitoring-settings-changed";

export type MonitoringSettings = {
  enabled: boolean;
  interval_seconds: number;
  interval_options: number[];
  acceptance_interval_seconds: number;
};

export function intervalLabel(seconds: number) {
  return seconds % 60 ? `${seconds} 秒` : `${seconds / 60} 分钟`;
}

export type Readings = {
  monitoring?: MonitoringSettings;
  latest: null | {at:number; ports:Record<string,{ok:boolean;ms:number|null;version:string}>; disk_gib:number; worker_age:number|null; queued:number|null; running:number|null; redis:boolean; slot:string; standby:boolean; rss_mb:number|null};
  alerts:string[];
  windows:Array<{
    hours:number; version_since?:number|null; samples:number; max_gap:number; abnormal:number; state:string;
    max_sample_gap?:number|null; observed_since?:number|null; observed_seconds?:number; progress_pct?:number;
  }>;
  history:Array<{at:number; ms:number|null; rss_mb:number|null}>;
  incidents:Array<{id:number; code:string;opened:number;closed:number|null}>;
  events:Array<{time:number;action:string;slot:string}>;
};
export function useReadings(refresh = 0){
  const [data,setData]=useState<Readings|null>(null);
  const [error,setError]=useState(false);
  useEffect(()=>{
    const controller=new AbortController();
    let running=false;
    let timer: number;
    let refreshSeconds = 30;
    async function read(){
      if(running||document.hidden)return;
      window.clearTimeout(timer);
      running=true;
      try{
        const next=await apiRequest<Readings>("/api/v1/dashboard/operations",{signal:controller.signal,cache:"no-store"},4000);
        refreshSeconds = next.monitoring?.enabled === false ? 60 : next.monitoring?.interval_seconds ?? 30;
        if(!controller.signal.aborted){setData(next);setError(false)}
      }catch{if(!controller.signal.aborted)setError(true)}
      finally{
        running=false;
        if(!controller.signal.aborted)timer=window.setTimeout(read,refreshSeconds*1000);
      }
    }
    void read();
    document.addEventListener("visibilitychange",read);
    window.addEventListener(MONITORING_SETTINGS_CHANGED,read);
    return ()=>{
      controller.abort();
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange",read);
      window.removeEventListener(MONITORING_SETTINGS_CHANGED,read);
    };
  },[refresh]);
  return {data,error};
}

export default function HealthSignal(){
  const {data,error}=useReadings();
  if(data?.monitoring?.enabled===false&&!error)return null;
  if(!error&&!data?.alerts.length)return null;
  return <Link href="/operations" role="alert" className="block bg-rose-900 px-4 py-2 text-center text-sm text-white print:hidden">
    {error?"运行监控暂不可用":data?.alerts.length+" 项运行告警"} · 查看详情
  </Link>
}
