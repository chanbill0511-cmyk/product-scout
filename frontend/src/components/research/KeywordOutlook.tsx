"use client";
import { useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";

type Window = {start:string;end:string;average:number|null;weeks:number};
type History = {state:string;snapshot:null | {
  captured_at:string;current:Window;previous:Window;last_year:Window;change:number|null;yoy:number|null;
  months:{month:number;weeks:number;average:number|null}[];points:{date:string;value:number}[]
}};
type Matrix = {summary:string;items:{keyword:string;rank:number|null;opportunity_score:number|null;
  field_evidence:Record<string,{value:number|null;source:string|null;captured_at:string|null;conflict?:boolean}>}[]};
const labels:Record<string,string>={search_volume:"搜索量",competition_index:"竞争指数",cpc:"每次点击费用（美元）",trend:"趋势分"};
const ratio=(v:number|null)=>v==null?"无法比较":(v>0?"+":"")+v.toFixed(1)+"%";
const post=(body:object,signal?:AbortSignal)=>({method:"POST",body:JSON.stringify(body),signal});
const base="/api/v1/keyword-research/";

export default function KeywordOutlook({keyword}:{keyword:string}){
  const [history,setHistory]=useState<History>();
  const [matrix,setMatrix]=useState<Matrix>();
  const [extra,setExtra]=useState("");
  const [refreshing,setRefreshing]=useState(false);
  const [comparing,setComparing]=useState(false);
  const [error,setError]=useState("");
  const [historyError,setHistoryError]=useState("");
  useEffect(()=>{
    const controller=new AbortController();
    const {signal}=controller;
    apiRequest<History>(base+"weekly-outlook",post({keyword},signal)).then(d=>{if(!signal.aborted)setHistory(d);})
      .catch(()=>{if(!signal.aborted)setHistoryError("暂时无法读取趋势存档。");});
    apiRequest<Matrix>(base+"opportunity-matrix",post({keyword},signal)).then(d=>{if(!signal.aborted)setMatrix(d);})
      .catch(()=>{if(!signal.aborted)setError("暂时无法读取指标来源。");});
    return ()=>controller.abort();
  },[keyword]);
  async function refresh(){
    setRefreshing(true);setHistoryError("");
    try {
      const data=await apiRequest<History>(base+"weekly-outlook?refresh=true",post({keyword}),45000);
      setHistory(data);
      if(data.state!=="fresh")setHistoryError((data.state==="disabled"?"当前恢复环境禁止外部查询。":"未取得完整周数据，可能遇到限流或缺期。")+(data.snapshot?"下方保留上次成功记录。":"没有生成估算值。"));
    }catch{setHistoryError("趋势更新失败，已保留原记录。");}finally{setRefreshing(false);}
  }
  async function compare(){
    setComparing(true);setError("");
    const related_keywords=extra.split(/[,，\n]/).map(t=>t.trim()).filter(t=>t.length>1).map(keyword=>({keyword}));
    if(related_keywords.length>9){setError("一次最多比较 9 个附加词。");setComparing(false);return;}
    try{setMatrix(await apiRequest<Matrix>(base+"opportunity-matrix",post({keyword,related_keywords})));}
    catch{setError("读取比较数据失败，仍显示上次结果。");}finally{setComparing(false);}
  }
  const snap=history?.snapshot;
  return <div className="space-y-4">
    <section className="rounded-xl border border-slate-200 bg-white p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-semibold">美国搜索兴趣 · 近两年</h3>
        <button type="button" disabled={refreshing||(!history&&!historyError)} className="btn-light" onClick={refresh}>{refreshing?"正在查询…":"查询 Google Trends"}</button>
      </div>
      <p className="mt-2 text-xs leading-5 text-slate-600">点击查询会向 Google 发送此关键词。热度为 0–100 的相对指数，不能换算成 Amazon 搜索次数。只比较同一次查询中的完整周。</p>
      {historyError && <p role="alert" className="mt-2 text-sm text-amber-800">{historyError}</p>}
      {snap && <>
        <p className="mt-3 text-xs text-slate-600">Google Trends · 美国 · {new Date(snap.captured_at).toLocaleString("zh-CN")} 采集 · {snap.points.length} 周</p>
        <div className="mt-3 grid gap-3 sm:grid-cols-3">
          {([["最近 13 周",snap.current,""],["对比前 13 周",snap.previous,ratio(snap.change)],["对比去年同期",snap.last_year,ratio(snap.yoy)]] as [string,Window,string][]).map(([label,w,v])=>
            <div key={label} className="border-l-2 border-teal-600 pl-3">
              <div className="text-xs text-slate-600">{label}</div>
              <div className="my-1 font-semibold tabular-nums">{v||w.average?.toFixed(1)||"数据不足"} {v && <span className="text-xs font-normal">均值 {w.average?.toFixed(1)??"缺期"}</span>}</div>
              <div className="text-xs text-slate-500">{w.start} 至 {w.end}</div>
            </div>)}
        </div>
        <h4 className="mt-5 text-sm font-medium">季节性参考 · 两年中同一月份的平均热度</h4>
        <div className="mt-2 grid grid-cols-6 gap-1 sm:grid-cols-12">{snap.months.map(m=>
          <div key={m.month} className="text-center text-xs tabular-nums">
            <div className="flex h-24 flex-col justify-end"><span>{m.average??"—"}</span>
            <div className="mx-auto w-3/5 rounded-t-sm bg-teal-600" style={{height:(m.average??0)*.75}} /></div>
            <div className="border-t pt-1">{m.month}月</div>
          </div>)}</div>
        <p className="mt-2 text-xs text-slate-500">每月不足 8 周时留空。两年样本只能提示季节差异，无法单独证明节假日效应。</p>
        <details className="mt-3 text-xs"><summary className="cursor-pointer">核对每周原始指数</summary>
          <ul className="mt-2 grid max-h-52 grid-cols-2 gap-2 overflow-auto sm:grid-cols-4">{snap.points.map(p=><li key={p.date}>{p.date} · {p.value}</li>)}</ul></details>
      </>}
    </section>
    <section className="rounded-xl border border-slate-200 bg-white p-5">
      <h3 className="font-semibold">关键词比较与数据来源</h3>
      <div className="mt-3 flex flex-wrap gap-2"><input aria-label="附加关键词" className="field min-w-0 flex-1" value={extra} onChange={e=>setExtra(e.target.value)} placeholder="可添加关键词，用逗号分隔" />
        <button type="button" disabled={comparing||(!matrix&&!error)} className="btn-light" onClick={compare}>{comparing?"核对中…":"比较"}</button></div>
      {error && <p role="alert" className="mt-2 text-sm text-amber-800">{error}</p>}
      <p className="mt-3 text-xs text-slate-600">{matrix?.summary} 缺少搜索量、竞争指数、点击费用或连续三期趋势时不评分。</p>
      {matrix?.items.map(row=><div key={row.keyword} className="mt-4 border-t pt-3">
        <div className="flex flex-wrap justify-between gap-2 text-sm font-medium"><span className="break-all">{row.rank!=null && "#"+row.rank+" "}{row.keyword}</span>
          <span>{row.opportunity_score==null?"资料不足，暂不评分":"参考分 "+row.opportunity_score}</span></div>
        <dl className="mt-2 grid grid-cols-2 gap-3 sm:grid-cols-4">{Object.entries(row.field_evidence).map(([key,f])=>
          <div key={key}><dt className="text-xs text-slate-500">{labels[key]}</dt><dd className="mt-1 text-sm tabular-nums">{f.conflict?"报告冲突":f.value??"未获取"}</dd>
          {f.source&&<dd className="break-words text-xs text-slate-600">{f.source} · {f.captured_at?.slice(0,10)}</dd>}</div>)}</dl>
      </div>)}
    </section>
  </div>;
}
