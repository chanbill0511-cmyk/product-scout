"use client";

import React from "react";
import { Star, Trash2, Package, TrendingUp, Shield, ExternalLink } from "lucide-react";
import { useProductStore } from "@/stores/productStore";
import StatCard from "@/components/ui/StatCard";
import Tag from "@/components/ui/Tag";
import RiskBadge from "@/components/product/RiskBadge";
import { EmptyState } from "@/components/ui/LoadingState";

export default function LibraryPage() {
  const { library, removeFromLibrary } = useProductStore();
  const statuses = ["watching", "planned", "launched", "dropped"];

  const counts = {
    watching: library.filter(p => (p as any).status === "watching" || !(p as any).status).length,
    planned: library.filter(p => (p as any).status === "planned").length,
    launched: library.filter(p => (p as any).status === "launched").length,
    dropped: library.filter(p => (p as any).status === "dropped").length,
  };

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
                  {library.map((product, idx) => (
                    <tr key={idx} className="hover:bg-slate-50 transition">
                      <td className="px-4 py-3">
                        <div>
                          <span className="font-medium text-slate-800 text-sm line-clamp-1">{product.title}</span>
                          <span className="text-xs text-slate-400">{product.brand}</span>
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
                      <td className="px-4 py-3 text-right text-sm text-slate-500">#{product.bsr_rank}</td>
                      <td className="px-4 py-3 text-center">
                        <Tag color="success" size="sm">观察中</Tag>
                      </td>
                      <td className="px-4 py-3 text-right">
                        <button
                          onClick={() => removeFromLibrary(product.id)}
                          className="p-1.5 text-slate-400 hover:text-danger rounded-lg hover:bg-danger-50 transition"
                        >
                          <Trash2 size={16} />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
}