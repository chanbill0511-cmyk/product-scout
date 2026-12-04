"use client";

import React, { useEffect, useState } from "react";
import {useAuthenticatedImage} from "@/hooks/useAuthenticatedImage";
import { Star, Trash2, Package, ExternalLink, ImageOff, ChevronDown } from "lucide-react";
import { useProductStore } from "@/stores/productStore";
import StatCard from "@/components/ui/StatCard";
import Tag from "@/components/ui/Tag";
import LoadingState, { EmptyState } from "@/components/ui/LoadingState";

// 状态配置 (color 对齐 Tag 组件支持的色值)
const STATUS_CONFIG: Record<string, { label: string; color: "primary" | "success" | "warning" | "danger" | "slate"; next: string }> = {
  watching: { label: "观察中", color: "warning", next: "planned" },
  planned: { label: "计划中", color: "primary", next: "launched" },
  launched: { label: "已启动", color: "success", next: "dropped" },
  dropped: { label: "已放弃", color: "slate", next: "watching" },
};

// 产品图片组件（带加载失败回退）
function ProductImage({ src, title }: { src: string; title: string }) {
  const [error, setError] = useState(false);
  const {url:renderedSrc,ref:imageRef}=useAuthenticatedImage(src);
  return <div ref={imageRef} className="w-12 h-12 rounded-lg bg-slate-100 flex items-center justify-center flex-shrink-0 overflow-hidden">{!renderedSrc || error ? <ImageOff size={18} className="text-slate-300" /> : <img src={renderedSrc} alt={title} className="w-full h-full object-cover border border-slate-100" referrerPolicy="no-referrer" loading="lazy" onError={()=>setError(true)} />}</div>;
}

export default function LibraryPage() {
  const { library, loading, fetchLibrary, removeFromLibrary, removeFromLibraryApi, updateStatus } = useProductStore();

  useEffect(() => {
    fetchLibrary();
  }, [fetchLibrary]);

  const handleRemove = async (product: any) => {
    const libId = product.library_id || product.id;
    removeFromLibrary(product.id);
    await removeFromLibraryApi(libId);
  };

  const handleStatusCycle = (product: any) => {
    const current = product.status || "watching";
    const cfg = STATUS_CONFIG[current];
    if (cfg) {
      updateStatus(product.id, cfg.next);
    }
  };

  const counts = {
    watching: library.filter(p => (p as any).status === "watching" || !(p as any).status).length,
    planned: library.filter(p => (p as any).status === "planned").length,
    launched: library.filter(p => (p as any).status === "launched").length,
    dropped: library.filter(p => (p as any).status === "dropped").length,
  };

  if (loading) {
    return (
      <div className="max-w-6xl mx-auto">
        <h2 className="text-3xl font-bold text-slate-900 mb-3">我的选品库</h2>
        <LoadingState text="加载选品库..." />
      </div>
    );
  }

  return (
    <div className="max-w-6xl mx-auto">
      <h2 className="text-3xl font-bold text-slate-900 mb-3">我的选品库</h2>
      <p className="text-slate-500 mb-8">收藏、跟踪、管理你的选品计划</p>

      {library.length === 0 ? (
        <EmptyState icon={Package} text="选品库为空，在市场探索或 AI 顾问中添加产品" />
      ) : (
        <>
          {/* Stats */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-8">
            <StatCard title="全部" value={library.length} color="primary" />
            <StatCard title="观察中" value={counts.watching} color="warning" />
            <StatCard title="计划中" value={counts.planned} color="ai" />
            <StatCard title="已启动" value={counts.launched} color="success" />
          </div>

          {/* Product List */}
          <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full">
                <thead className="bg-slate-50 border-b border-slate-200">
                  <tr>
                    <th className="w-16 px-4 py-3"></th>
                    <th className="text-left px-4 py-3 text-sm font-medium text-slate-500">产品</th>
                    <th className="text-left px-4 py-3 text-sm font-medium text-slate-500">品类</th>
                    <th className="text-right px-4 py-3 text-sm font-medium text-slate-500">售价</th>
                    <th className="text-right px-4 py-3 text-sm font-medium text-slate-500">评分</th>
                    <th className="text-right px-4 py-3 text-sm font-medium text-slate-500">BSR</th>
                    <th className="text-center px-4 py-3 text-sm font-medium text-slate-500">状态</th>
                    <th className="text-right px-4 py-3 text-sm font-medium text-slate-500">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {library.map((product, idx) => {
                    const currentStatus = product.status || "watching";
                    const cfg = STATUS_CONFIG[currentStatus] || STATUS_CONFIG.watching;
                    return (
                      <tr key={idx} className="hover:bg-slate-50 transition">
                        <td className="px-4 py-3">
                          <ProductImage src={product.image_url} title={product.title} />
                        </td>
                        <td className="px-4 py-3">
                          <div className="min-w-0">
                            {product.listing_url ? (
                              <a
                                href={product.listing_url}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="font-medium text-sm text-primary hover:text-primary-600 hover:underline inline-flex items-center gap-1 line-clamp-1"
                              >
                                {product.title}
                                <ExternalLink size={12} className="flex-shrink-0 opacity-50" />
                              </a>
                            ) : (
                              <span className="font-medium text-slate-800 text-sm line-clamp-1">{product.title}</span>
                            )}
                            <span className="text-xs text-slate-400 block">{product.brand}</span>
                          </div>
                        </td>
                        <td className="px-4 py-3">
                          <Tag size="sm">{product.category}</Tag>
                        </td>
                        <td className="px-4 py-3 text-right font-semibold text-sm">${product.price}</td>
                        <td className="px-4 py-3 text-right">
                          <div className="flex items-center justify-end gap-1 text-amber-500">
                            <Star size={14} fill="currentColor" />
                            <span className="text-sm">{product.rating}</span>
                          </div>
                        </td>
                        <td className="px-4 py-3 text-right text-sm text-slate-500">
                          {product.bsr_rank ? `#${product.bsr_rank}` : "—"}
                        </td>
                        <td className="px-4 py-3 text-center">
                          <button
                            onClick={() => handleStatusCycle(product)}
                            className="inline-flex items-center gap-1 cursor-pointer hover:opacity-80 transition"
                            title={`点击切换为「${STATUS_CONFIG[cfg.next]?.label || "观察中"}」`}
                          >
                            <Tag color={cfg.color} size="sm">{cfg.label}</Tag>
                            <ChevronDown size={12} className="text-slate-400" />
                          </button>
                        </td>
                        <td className="px-4 py-3 text-right">
                          <button
                            onClick={() => handleRemove(product)}
                            className="p-1.5 text-slate-400 hover:text-danger rounded-lg hover:bg-danger-50 transition"
                          >
                            <Trash2 size={16} />
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
}