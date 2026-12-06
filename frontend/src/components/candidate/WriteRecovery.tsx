"use client";

import { useEffect, useRef, useState } from "react";
import { ApiError, apiRequest } from "@/lib/api";
import type { CandidateWrite } from "@/lib/candidateWrite";
import { useAuthStore } from "@/stores/authStore";
import { useWorkspaceScope } from "@/components/WorkspaceNotice";

const names = { tasks: "核对任务", "execution-records": "执行单据", reviews: "销售复盘" };
type Pending = {
  kind: keyof typeof names;
  original_revision: number;
  payload: { request_id: string; title?: string; data?: {reference?: string}; horizon_days?: number };
  created: number;
};
type State = "checking" | "unknown" | "committed" | "absent" | "changed" | "conflict" | "existing";
const copy:Record<State,string> = {
  checking:"正在核对原始请求…",
  unknown:"暂时查不到结果。请恢复连接后重新核对，避免重复提交。",
  committed:"原单已保存，内容一致，无需再次提交。",
  absent:"未查到原单，项目版本未变。可以使用原编号重试。",
  changed:"未查到原单，项目版本已变化。先核对最新记录，再决定是否重新填写。",
  existing:"已有同类待办，本次没有新增。请查看原任务。",
  conflict:"同一编号对应的内容不一致。已停止重试，请核对原单。"
};
export function useWriteRecovery(id:string, revision:number|undefined, write:CandidateWrite) {
  const owner = useAuthStore(s=>s.user?.id);
  const scope = useWorkspaceScope();
  const key = owner && scope!=="unknown" ? "ps:pending:v1:"+scope+":"+owner+":"+id : "";
  const live=useRef(key);
  live.current=key;
  const [pending,setPending]=useState<Pending|null>(null);
  const [state,setState]=useState<State>("checking");
  const [failedSave,setFailedSave]=useState(false);
  const [retryError,setRetryError]=useState("");
  const base="/api/v1/candidates/"+encodeURIComponent(id);
  async function check(p:Pending) {
    setState("checking");
    try {
      const {kind,original_revision,payload}=p;
      const data=await apiRequest<{status:State;request_id:string;kind:string}>(base+"/write-check",{
        method:"POST",body:JSON.stringify({kind,original_revision,payload})
      });
      if(live.current!==key || data.request_id!==payload.request_id || data.kind!==kind) return;
      setState(data.status);
      return data.status;
    } catch {
      if(live.current===key)setState("unknown");
    }
  }
  useEffect(()=>{
    setPending(null);
    if(!key)return;
    try {
      const value=sessionStorage.getItem(key);
      if(!value)return;
      const p:Pending=JSON.parse(value);
      if(!Object.hasOwn(names,p.kind)||!p.payload?.request_id||!Number.isInteger(p.original_revision)||
        !Number.isFinite(p.created)||Date.now()-p.created>86400000){
        sessionStorage.removeItem(key);
        return;
      }
      setPending(p);
      void check(p);
    } catch {setFailedSave(true)}
  },[key]);

  async function send<T>(suffix:string,body:unknown):Promise<T>{
    const kind=suffix.slice(1);
    const payload=body as Pending["payload"];
    const init={method:"POST",body:JSON.stringify(body)};
    if(!Object.hasOwn(names,kind)||!payload?.request_id)return write<T>(suffix,init);
    if(!key||!revision)throw new Error("正在确认工作区，请稍后重试。");
    const p:Pending={kind:kind as Pending["kind"],original_revision:revision,payload,created:Date.now()};
    if(pending || sessionStorage.getItem(key))throw new Error("请先核对本项目尚未确认的提交。");
    try {sessionStorage.setItem(key, JSON.stringify(p))}
    catch {setFailedSave(true);throw new Error("无法保留原始请求，本次未提交。")}
    try {
      const data=await write<T>(suffix,init,revision);
      if(!data || (data as {project_id?:string}).project_id!==id)throw new Error("返回内容为空");
      sessionStorage.removeItem(key);
      return data;
    } catch(e) {
      if(e instanceof ApiError && e.status>0 && e.status<500 && ![408,409].includes(e.status)){
        sessionStorage.removeItem(key);
        throw e;
      }
      if(live.current===key){
        setPending(p);
        await check(p);
      }
      throw new Error("请查看上方原单核对结果。");
    }
  }

  async function retry(p:Pending){
    setRetryError("");
    if((await check(p))!=="absent"||key!==live.current)return;
    setState("checking");
    try {
      await write("/"+p.kind,{method:"POST",body:JSON.stringify(p.payload)},p.original_revision);
    } catch(e) { if(live.current===key)setRetryError(e instanceof Error?e.message:"未能提交，请重新核对。") }
    if(key===live.current)await check(p);
  }
  function finish(){
    if(!key||live.current!==key)return;
    sessionStorage.removeItem(key);
    setPending(null);
    window.location.reload();
  }
  const panel=pending ? <section role="alert" className="rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950">
    <h2 className="font-semibold">原单核对 · {names[pending.kind]} {pending.payload.data?.reference || pending.payload.title || (pending.payload.horizon_days ? pending.payload.horizon_days+" 天":"")}</h2>
    <p className="mt-2">{copy[state]}</p>
    {retryError&&state==="absent"&&<p>{retryError}</p>}
    <p className="mt-1 break-all text-xs">编号 {pending.payload.request_id} · 提交时版本 {pending.original_revision} · 原单仅保留在本标签页，最长 24 小时</p>
    <div className="mt-3 flex flex-wrap gap-3">
      {state!=="committed" && <button className="underline" disabled={state==="checking"} onClick={()=>check(pending)}>重新核对</button>}
      {state==="absent" && <button className="btn-dark" onClick={()=>retry(pending)}>按原单重试</button>}
      {state!=="checking" && state!=="unknown" && <button className="underline" onClick={()=>{if(state==="committed"||state==="existing"||window.confirm("放弃本标签页的待核对副本并刷新？不会删除服务器上的记录。"))finish()}}>{state==="committed"||state==="existing"?"确认并刷新项目":"放弃副本并刷新"}</button>}
    </div>
  </section>:failedSave?<p role="alert">当前浏览器无法保存恢复记录，请检查本地存储权限。</p>:null;
  return {send,panel};
}
