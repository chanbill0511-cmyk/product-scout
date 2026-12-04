"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { safeJourneyReturnPath } from "@/lib/journeyNavigation";

export default function OpportunityToolContext() {
  const [context,setContext]=useState<{keyword:string;asin:string;returnTo:string|null;opportunityId:string}>({keyword:"",asin:"",returnTo:null,opportunityId:""});
  useEffect(()=>{
    const query=new URLSearchParams(window.location.search);
    setContext({keyword:query.get("keyword") || "",asin:query.get("asin") || "",returnTo:safeJourneyReturnPath(query.get("return_to")),opportunityId:query.get("opportunity_id") || ""});
  },[]);
  if(!context.keyword && !context.asin && !context.returnTo)return null;
  return <aside className="mb-5 rounded-xl border border-blue-200 bg-blue-50 p-4 text-sm text-blue-950" aria-label="机会研究上下文"><p className="font-medium">来自机会工作区的预填上下文</p><p className="mt-1">关键词：{context.keyword || "未提供"} · ASIN：{context.asin || "未提供"}{context.opportunityId ? ` · 机会 ${context.opportunityId.slice(0,8)}` : ""}</p><p className="mt-1 text-xs text-blue-800">字段仅供本页填写；不会自动搜索、研究、保存、绑定当前机会或成为正式证据。</p>{context.returnTo && <Link className="mt-2 inline-block underline" href={context.returnTo}>返回当前机会</Link>}</aside>;
}
