"use client";

import {useEffect,useRef,useState} from "react";
import {apiFetch} from "@/lib/api";

/** Lazy-load a protected same-origin image without putting its session in the URL. */
export function useAuthenticatedImage(src:string) {
  const ref=useRef<HTMLDivElement>(null);
  const [visible,setVisible]=useState(false);
  const [loaded,setLoaded]=useState<{src:string;url:string}|null>(null);
  const [failedSrc,setFailedSrc]=useState("");
  const protectedImage=src.startsWith("/api/v1/");
  useEffect(()=>{
    if(!protectedImage || !ref.current)return;
    if(typeof IntersectionObserver==="undefined"){setVisible(true);return;}
    const observer=new IntersectionObserver(entries=>{if(entries.some(entry=>entry.isIntersecting)){setVisible(true);observer.disconnect();}},{rootMargin:"200px"});
    observer.observe(ref.current);return()=>observer.disconnect();
  },[src,protectedImage]);
  useEffect(()=>{
    if(!protectedImage || !visible)return;
    const controller=new AbortController();let objectUrl="";let active=true;
    setLoaded(null);
    setFailedSrc("");
    apiFetch(src,{signal:controller.signal}).then(response=>{
      if (!response.ok || !response.headers.get("content-type")?.startsWith("image/")) throw new Error("Image unavailable");
      return response.blob();
    }).then(blob=>{
      if(!active)return;
      objectUrl=URL.createObjectURL(blob);setLoaded({src,url:objectUrl});
    }).catch(()=>{if(active){setLoaded(null);setFailedSrc(src);}});
    return()=>{active=false;controller.abort();if(objectUrl)URL.revokeObjectURL(objectUrl);};
  },[src,protectedImage,visible]);
  return {url:protectedImage ? (loaded?.src===src ? loaded.url : "") : src,ref,failed:Boolean(src && failedSrc===src)};
}
