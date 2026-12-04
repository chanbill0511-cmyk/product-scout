"use client";

import {useState} from "react";
import Link from "next/link";
import {apiRequest} from "@/lib/api";

type Result={result_id:string;project_id:string;expected_revision:number;created_at:string;reason:string};
export default function ConflictResults(){
  const [results,setResults]=useState<Result[]|null>(null);const [opened,setOpened]=useState<Record<string,unknown>>({});const [error,setError]=useState("");
  const load=async()=>{try{setError("");const d=await apiRequest<{results:Result[]}>("/api/v1/settings/runtime/results?limit=50");setResults(d.results);}catch{setError("冲突结果读取失败。");}};
  const open=async(id:string)=>{try{setError("");const d=await apiRequest<Result & {snapshot:unknown}>(`/api/v1/settings/runtime/results/${encodeURIComponent(id)}`);setOpened(v=>({...v,[id]:d.snapshot}));}catch{setError("结果详情读取失败。");}};
  return <div className="mt-4 border-t border-slate-100 pt-4"><h4 className="font-medium text-slate-900">未自动归档的官方结果</h4><p className="mt-1 text-xs leading-5 text-slate-500">候选在请求期间被修改时，结果保留在这里供核对；查看不会覆盖候选。</p><button type="button" className="mt-2 text-xs text-amber-700 underline" onClick={()=>void load()}>查看冲突结果</button>{error && <p role="alert" className="mt-2 text-xs text-amber-800">{error}</p>}{results && <div className="mt-2 max-h-96 space-y-3 overflow-auto">{results.length ? results.map(item=>{const snapshot=opened[item.result_id] as any;return <div key={item.result_id} className="rounded-lg bg-slate-50 p-3 text-xs text-slate-600"><p>{new Date(item.created_at).toLocaleString("zh-CN")} · 候选版本发生冲突（原版本 {item.expected_revision}）</p><div className="mt-2 flex gap-3"><Link href={`/candidates/${encodeURIComponent(item.project_id)}`} className="text-amber-700 underline">查看当前候选</Link><button type="button" className="text-amber-700 underline" onClick={()=>void open(item.result_id)}>查看保留结果</button></div>{snapshot && <div className="mt-2 space-y-1 rounded bg-white p-2"><p>来源：Amazon 官方 API · 观察时间：{snapshot.captured_at ? new Date(snapshot.captured_at).toLocaleString("zh-CN") : "未知"}</p><p>站点：{snapshot.marketplace || "未知"} · ASIN：{snapshot.asin || "未填写"} · 类目节点：{snapshot.browse_node_id || "未填写"}</p><p>目录：{snapshot.catalog ? "有结果" : "无结果"} · 客户反馈：{snapshot.customer_feedback ? "有结果" : "无结果"} · 商品类型：{snapshot.product_type_definition ? "有结果" : "无结果"}</p><p>错误 {Array.isArray(snapshot.errors) ? snapshot.errors.length : 0} 项 · 提示 {Array.isArray(snapshot.warnings) ? snapshot.warnings.length : 0} 项；该结果尚未写入候选。</p></div>}</div>}) : <p className="text-xs text-slate-400">暂无冲突保留结果</p>}</div>}</div>;
}
