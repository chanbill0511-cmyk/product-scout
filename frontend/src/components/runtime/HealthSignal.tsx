"use client";
import { useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";
import Link from "next/link";

export type Readings = {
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
export function useReadings(){
  const [data,setData]=useState<Readings|null>(null);
  const [error,setError]=useState(false);
  useEffect(()=>{
    const controller=new AbortController();
    let running=false;
    async function read(){
      if(running||document.hidden)return;
      running=true;
      try{
        const next=await apiRequest<Readings>("/api/v1/dashboard/operations",{signal:controller.signal,cache:"no-store"},4000);
        if(!controller.signal.aborted){setData(next);setError(false)}
      }catch{if(!controller.signal.aborted)setError(true)}
      finally{running=false}
    }
    void read();
    const timer=window.setInterval(read,30000);
    document.addEventListener("visibilitychange",read);
    return ()=>{controller.abort();window.clearInterval(timer);document.removeEventListener("visibilitychange",read)};
  },[]);
  return {data,error};
}

export default function HealthSignal(){
  const {data,error}=useReadings();
  if(!error&&!data?.alerts.length)return null;
  return <Link href="/operations" role="alert" className="block bg-rose-900 px-4 py-2 text-center text-sm text-white print:hidden">
    {error?"运行监控暂不可用":data?.alerts.length+" 项运行告警"} · 查看详情
  </Link>
}
