"use client";
import { useState } from "react";
import { opportunityStepLabel } from "@/lib/journeyNavigation";

export const followStatuses = {
  pending_review: "待复核", pending_inquiry: "待询价", pending_quote: "待核价",
  pending_sample: "待打样", watch: "继续观察", closed: "已结束",
} as const;
type Stage = keyof typeof followStatuses;
type FollowUp = {status:Stage; reason:string; updated_at:string};
type Event = {kind:"manual"|"automatic"; status:string; previous_status?:string; at:string; revision:number;
  next_step?:string; previous_step?:string; reason:string; trigger:string};
const automatic:Record<string,string> = {needs_evidence:"先补依据",watch:"保留观察",continue:"继续验证",archived:"已归档"};
const when = (time:string) => new Date(time).toLocaleString("zh-CN");

export default function OpportunityFollowUp({value,history,busy,save}:{
  value:FollowUp;history:Event[];busy:boolean;save:(data:{status:Stage;reason:string})=>Promise<boolean>;
}) {
  const [draft,setDraft]=useState<{status:Stage;reason:string}|null>(null);
  const [saved,setSaved]=useState(false);
  const current=draft || {status:value.status,reason:""};
  return <section className="my-4 rounded-xl border border-slate-200 bg-white p-4 text-sm" aria-label="跟进和判断记录">
    <div className="flex flex-wrap items-center gap-3">
      <h2 className="font-semibold">人工跟进 · {followStatuses[value.status]}</h2>
      {value.reason && <time className="text-xs text-slate-500" dateTime={value.updated_at}>{when(value.updated_at)}</time>}
      {!draft && <button type="button" className="ml-auto text-blue-700 underline" disabled={busy} onClick={()=>{setDraft(current);setSaved(false)}}>记录判断</button>}
    </div>
    <p className="mt-1 whitespace-pre-wrap break-words text-slate-700">{value.reason || "尚未记录人工判断"}</p>
    {saved && <p role="status" className="mt-1 text-emerald-800">已保存本次判断和理由。</p>}
    {draft && <form className="mt-3 space-y-3" onSubmit={async event=>{
      event.preventDefault();
      if (busy || draft.reason.trim().length<2) return;
      if (await save({...draft,reason:draft.reason.trim()})) {setDraft(null);setSaved(true)}
    }}>
      <label className="block">下一步
        <select className="field mt-1" value={draft.status} disabled={busy} onChange={e=>setDraft({...draft,status:e.target.value as Stage})}>
          {Object.entries(followStatuses).map(([key,label])=><option key={key} value={key}>{label}</option>)}
        </select>
      </label>
      <label className="block">本次判断理由
        <textarea required maxLength={1000} minLength={2} className="field mt-1 min-h-20" value={draft.reason} disabled={busy}
          placeholder="例如，已收到供应商报价，还需核实 100 套的运费和交期。" onChange={e=>setDraft({...draft,reason:e.target.value})}/>
      </label>
      <p className="text-xs text-slate-600">跟进状态只记录工作安排。待打样仍需通过候选审核，不会触发询价或下单。</p>
      <div className="flex gap-2"><button className="btn-dark" disabled={busy || draft.reason.trim().length<2}>保存判断</button>
        <button className="btn-light" type="button" disabled={busy} onClick={()=>setDraft(null)}>取消</button></div>
    </form>}
    <details className="mt-3 border-t border-slate-100 pt-3"><summary className="cursor-pointer font-medium">查看判断变化（{history.length}）</summary>
      {!history.length && <p className="mt-2 text-slate-500">旧记录没有可追溯的判断历史。</p>}
      <ol className="max-h-96 divide-y overflow-auto">{[...history].reverse().map((row,i)=>{
        const labels:Record<string,string>=row.kind==="manual" ? followStatuses : automatic;
        const previous=row.previous_status && labels[row.previous_status];
        return <li className="py-3" key={row.at+":"+i}>
          <p className="flex flex-wrap gap-2"><strong>{row.kind==="manual"?"人工":"系统"}</strong>
            <span>{previous && row.previous_status!==row.status ? previous+" → " : ""}{labels[row.status]}
              {row.previous_step && row.previous_status===row.status && row.next_step!==row.previous_step ? " · 下一步变化" : ""}</span>
            <time dateTime={row.at} className="text-slate-500">{when(row.at)}</time>
            {row.trigger==="expiry" && <span className="text-amber-800">依据到期</span>}
            {row.trigger==="legacy_baseline" && <span className="text-slate-500">首次复核旧记录</span>}
          </p>
          {row.next_step && <p className="mt-1 text-xs text-slate-600">
            {row.previous_step && row.previous_step!==row.next_step ? opportunityStepLabel(row.previous_step)+" → " : ""}{opportunityStepLabel(row.next_step)}
          </p>}
          <p className="mt-1 whitespace-pre-wrap break-words text-slate-700">{row.reason}</p>
        </li>;
      })}</ol>
    </details>
  </section>;
}
