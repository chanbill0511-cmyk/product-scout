"use client";

import { useState } from "react";
import { ImageOff } from "lucide-react";
import { useAuthenticatedImage } from "@/hooks/useAuthenticatedImage";
import { productImageUrl, type ProductImageSource } from "@/lib/productImageUrl";

export default function ProductImage({ url, source, title, className = "", detail = false }: {
  url?: unknown;
  source: ProductImageSource;
  title: string;
  className?: string;
  detail?: boolean;
}) {
  const image = productImageUrl(url, source);
  const { url: src, ref, failed } = useAuthenticatedImage(image?.src || "");
  const [broken, setBroken] = useState("");
  const [loadedSrc, setLoadedSrc] = useState("");
  const unavailable = failed || Boolean(src && broken === src);
  const label = !image ? "暂无原图" : unavailable ? "原图暂不可用" : "正在加载原图";
  const loaded = Boolean(src && loadedSrc === src && !unavailable);
  return <div ref={ref} className={`product-image ${className}`}>
    {src && !unavailable && (
      <img src={src} alt={title} loading={detail ? "eager" : "lazy"} decoding="async" referrerPolicy="no-referrer"
        className={`h-full w-full object-contain ${loaded ? "" : "opacity-0"}`} onLoad={() => setLoadedSrc(src)} onError={() => setBroken(src)} />
    )}
    {!loaded && <div title={label} className="flex flex-col items-center justify-center gap-1 px-1 text-center text-slate-600">
      <ImageOff size={detail ? 24 : 16} aria-hidden="true" />
      <span className={detail ? "text-xs" : !image || unavailable ? "text-[10px]" : "sr-only"}>{!detail && unavailable ? "无法加载" : label}</span>
    </div>}
  </div>;
}
