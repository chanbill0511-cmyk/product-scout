"use client";

import {useState} from "react";
import {apiFetch} from "@/lib/api";

/** Opens only same-origin API evidence using a bearer-authenticated request. */
export default function AuthenticatedLink({href,children,className}:{href:string;children:React.ReactNode;className?:string}) {
  const [error,setError]=useState("");
  const open=async()=>{
    setError("");
    try {
      const target=new URL(href,window.location.href);
      if(target.origin!==window.location.origin || !target.pathname.startsWith("/api/v1/")) throw new Error("来源链接不受支持");
      const response=await apiFetch(target.pathname+target.search);
      const blob=await response.blob();const url=URL.createObjectURL(blob);
      const anchor=document.createElement("a");anchor.href=url;anchor.target="_blank";anchor.rel="noreferrer";
      const disposition=response.headers.get("Content-Disposition") || "";
      if (/attachment/i.test(disposition)) {
        const encoded=disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
        const plain=disposition.match(/filename="?([^";]+)"?/i)?.[1];
        try {anchor.download=encoded ? decodeURIComponent(encoded) : plain || "evidence";} catch {anchor.download=plain || "evidence";}
      }
      anchor.click();
      window.setTimeout(()=>URL.revokeObjectURL(url),60_000);
    } catch {setError("原始资料读取失败，请检查登录或稍后重试。");}
  };
  return <span><button type="button" onClick={()=>void open()} className={className}>{children}</button>{error && <span role="alert" className="block text-xs text-red-600">{error}</span>}</span>;
}
