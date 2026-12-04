"use client";
import { useState } from "react";
import AmazonCategorySelect from "@/components/ui/AmazonCategorySelect";
import type { CandidateWrite } from "@/lib/candidateWrite";
const field="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm";
export default function CandidateScopeEditor({project,write,onProject}:{project:any;write:CandidateWrite;onProject:(project:any)=>void}) {
 const [editing,setEditing]=useState(false);const [keyword,setKeyword]=useState(project.keyword || "");const [category,setCategory]=useState(project.category || "");const [busy,setBusy]=useState(false);const [error,setError]=useState("");
 const save=async()=>{if(!keyword.trim()||!category){setError("请填写美国市场关键词并选择品类。");return}setError("");setBusy(true);try{const data=await write<any>("",{method:"PATCH",body:JSON.stringify({keyword:keyword.trim(),category})});onProject(data);setEditing(false)}catch(e){setError(e instanceof Error?e.message:'保存失败')}finally{setBusy(false)}};
 return <div className="rounded-xl border border-slate-200 bg-white p-4"><div className="flex items-center justify-between gap-3"><p className="text-sm text-slate-600">美国市场关键词：<strong>{project.keyword || '未知'}</strong></p><button type="button" className="btn-light" onClick={()=>setEditing(!editing)}>{editing?'收起':'修改市场范围'}</button></div>{editing&&<div className="mt-3 grid gap-3 md:grid-cols-2"><p className="text-xs text-amber-800 md:col-span-2">修改关键词或品类后，原范围的证据、报价与费用需重新核对。</p><label className="text-xs text-slate-600">美国市场关键词<input className={field} value={keyword} onChange={e=>setKeyword(e.target.value)}/></label><label className="text-xs text-slate-600">美国站商品品类<AmazonCategorySelect className={field} value={category} onChange={setCategory} placeholder="请选择品类" includeAll allValue="general" allLabel="通用商品" /></label>{error&&<p role="alert" className="text-xs text-red-700 md:col-span-2">{error}</p>}<button type="button" className="btn-dark" disabled={busy} onClick={save}>保存市场范围</button></div>}</div>;
}
