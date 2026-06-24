"use client";

import React, { useState } from "react";
import { BarChart3, Shield, DollarSign, Loader2, Plus, X, Star, Target } from "lucide-react";
import Tag from "@/components/ui/Tag";
import StatCard from "@/components/ui/StatCard";
import SimpleBarChart from "@/components/charts/SimpleBarChart";
import DataSourceBadge from "@/components/ui/DataSourceBadge";

interface ProductItem {
  asin: string; title: string; brand: string; category: string;
  price: number; rating: number; review_count: number; bsr_rank: number;
  score: { composite_score: number; market_score: number; competition_score: number; profit_score: number; trend_score: number; barrier_score: number; grade: string };
  risk: { risk_score: number; risk_level: string; is_blocked: boolean; summary: string; warning_flags: string[]; dimensions: Record<string, { score: number; label: string; detail: string }> };
  supply: { profit_margin: number; net_profit: number };
  trend: { date: string; value: number }[];
}

interface CompareResult {
  products: ProductItem[];
  summary: { total: number; best_score: { asin: string; value: number } | null; best_risk: { asin: string; value: number } | null; best_profit: { asin: string; value: number } | null; price_range: { min: number; max: number }; score_range: { min: number; max: number }; risk_range: { min: number; max: number } };
}

const PRESET_ASINS = [
  "B0ABC123", "B0GHI789", "B0JKL012", "B0YZA567", "B0STU901"
];

const ASIN_LABELS: Record<string, string> = {
  "B0ABC123": "Portable Blender", "B0GHI789": "Wireless Earbuds",
  "B0JKL012": "Yoga Mat", "B0YZA567": "Water Bottle", "B0STU901": "Phone Case",
};

export default function ComparePage() {
  const [asins, setAsins] = useState<string[]>(["B0ABC123", "B0GHI789"]);
  const [inputValue, setInputValue] = useState("");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<CompareResult | null>(null);
  const [selectedProduct, setSelectedProduct] = useState<string | null>(null);
  const [dataSource, setDataSource] = useState<{ source: string; timestamp: string | null }>({ source: "mock", timestamp: null });

  const handleAdd = () => {
    const v = inputValue.trim();
    if (v && !asins.includes(v) && asins.length < 5) {
      setAsins([...asins, v]);
      setInputValue("");
    }
  };

  const handleRemove = (asin: string) => {
    if (asins.length > 2) setAsins(asins.filter(a => a !== asin));
  };

  const handleCompare = async () => {
    setLoading(true);
    setResult(null);
    try {
      const res = await fetch(`/api/v1/comparison/compare?asins=${asins.join(",")}`);
      const data = await res.json();
      if (data.success) { setResult(data.data); setDataSource({ source: data.source || "mock", timestamp: data.data_timestamp || null }); }
    } catch {} finally {
      setLoading(false);
    }
  };

  const gradeColors: Record<string, string> = {
    A: "bg-success-50 text-success border-success/20",
    B: "bg-primary-50 text-primary border-primary/20",
    C: "bg-warning-50 text-warning border-warning/20",
    D: "bg-danger-50 text-danger border-danger/20",
  };

  const riskLevelColors: Record<string, string> = {
    LOW: "text-success bg-success-50", MEDIUM: "text-warning bg-warning-50",
    HIGH: "text-orange-600 bg-orange-50", BLOCKED: "text-danger bg-danger-50",
  };

  return (
    <div className="max-w-6xl mx-auto">
      <div className="flex items-center justify-between mb-3">
        <div>
          <h2 className="text-3xl font-bold text-slate-900">产品对比</h2>
          <p className="text-slate-500">多产品横向对比 — 评分 · 风险 · 利润 · 趋势</p>
        </div>
        {result && <DataSourceBadge source={dataSource.source as "real" | "ai" | "mock"} timestamp={dataSource.timestamp} />}
      </div>

      {/* Input */}
      <div className="bg-white rounded-xl border border-slate-200 p-6 mb-6">
        <div className="flex gap-3 mb-4">
          <input
            type="text" value={inputValue}
            onChange={e => setInputValue(e.target.value)}
            onKeyDown={e => e.key === "Enter" && handleAdd()}
            placeholder="输入 ASIN 或关键词..."
            className="flex-1 px-4 py-2.5 rounded-lg border border-slate-200 focus:outline-none focus:ring-2 focus:ring-primary/20"
          />
          <button onClick={handleAdd} disabled={asins.length >= 5} className="px-4 py-2.5 bg-slate-100 text-slate-700 rounded-lg font-medium hover:bg-slate-200 disabled:opacity-50 flex items-center gap-1">
            <Plus size={16} />添加
          </button>
          <button onClick={handleCompare} disabled={loading || asins.length < 2} className="px-6 py-2.5 bg-primary text-white rounded-lg font-medium hover:bg-primary-700 disabled:opacity-50 transition flex items-center gap-2">
            {loading ? <Loader2 size={18} className="animate-spin" /> : <BarChart3 size={18} />}
            {loading ? "对比中..." : "开始对比"}
          </button>
        </div>
        <div className="flex flex-wrap gap-2">
          <span className="text-xs text-slate-400 self-center">快速选择:</span>
          {PRESET_ASINS.map(a => (
            <button
              key={a}
              onClick={() => { if (!asins.includes(a) && asins.length < 5) setAsins([...asins, a]); }}
              disabled={asins.includes(a)}
              className="text-xs px-2 py-1 bg-slate-50 border border-slate-200 rounded hover:bg-primary-50 disabled:opacity-30 transition"
            >
              {ASIN_LABELS[a]}
            </button>
          ))}
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          {asins.map(asin => (
            <span key={asin} className="inline-flex items-center gap-1 px-3 py-1.5 bg-primary-50 text-primary rounded-full text-sm font-medium">
              {ASIN_LABELS[asin] || asin}
              {asins.length > 2 && (
                <button onClick={() => handleRemove(asin)} className="hover:text-primary-700">
                  <X size={14} />
                </button>
              )}
            </span>
          ))}
        </div>
      </div>

      {/* Summary */}
      {result && (
        <>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-6">
            <StatCard title="对比产品" value={result.summary.total} color="primary" />
            <StatCard title="价格范围" value={`$${result.summary.price_range.min}-${result.summary.price_range.max}`} color="warning" />
            <StatCard title="评分范围" value={`${result.summary.score_range.min}-${result.summary.score_range.max}`} color="success" />
            <StatCard title="风险范围" value={`${result.summary.risk_range.min}-${result.summary.risk_range.max}`} color="danger" />
          </div>

          {/* Best Products */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-6">
            {result.summary.best_score && (
              <div className="bg-success-50 rounded-xl p-4 border border-success/20">
                <p className="text-xs text-success font-medium mb-1">最佳评分</p>
                <p className="font-semibold text-slate-800">{ASIN_LABELS[result.summary.best_score.asin] || result.summary.best_score.asin}</p>
                <p className="text-2xl font-bold text-success">{result.summary.best_score.value}</p>
              </div>
            )}
            {result.summary.best_risk && (
              <div className="bg-primary-50 rounded-xl p-4 border border-primary/20">
                <p className="text-xs text-primary font-medium mb-1">最低风险</p>
                <p className="font-semibold text-slate-800">{ASIN_LABELS[result.summary.best_risk.asin] || result.summary.best_risk.asin}</p>
                <p className="text-2xl font-bold text-primary">{result.summary.best_risk.value}</p>
              </div>
            )}
            {result.summary.best_profit && (
              <div className="bg-warning-50 rounded-xl p-4 border border-warning/20">
                <p className="text-xs text-warning font-medium mb-1">最佳利润</p>
                <p className="font-semibold text-slate-800">{ASIN_LABELS[result.summary.best_profit.asin] || result.summary.best_profit.asin}</p>
                <p className="text-2xl font-bold text-warning">{(result.summary.best_profit.value * 100).toFixed(0)}%</p>
              </div>
            )}
          </div>

          {/* Comparison Table */}
          <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="bg-slate-50 border-b border-slate-200">
                    <th className="text-left px-4 py-3 font-medium text-slate-600">维度</th>
                    {result.products.map(p => (
                      <th key={p.asin} className="px-4 py-3 font-medium text-slate-800 text-center">
                        <div>{ASIN_LABELS[p.asin] || p.title.slice(0, 20)}</div>
                        <div className="text-xs text-slate-400 font-normal mt-0.5">${p.price}</div>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {[
                    { label: "综合评分", key: "composite_score", color: "text-primary", icon: <Target size={14} /> },
                    { label: "市场机会", key: "market_score", color: "text-slate-600", icon: null },
                    { label: "竞争格局", key: "competition_score", color: "text-slate-600", icon: null },
                    { label: "利润空间", key: "profit_score", color: "text-slate-600", icon: null },
                    { label: "趋势增长", key: "trend_score", color: "text-slate-600", icon: null },
                    { label: "进入壁垒", key: "barrier_score", color: "text-slate-600", icon: null },
                    { label: "风险评分", key: "risk", color: "text-danger", icon: <Shield size={14} /> },
                    { label: "利润率", key: "profit", color: "text-success", icon: <DollarSign size={14} /> },
                  ].map(row => (
                    <tr key={row.key} className="border-b border-slate-100 hover:bg-slate-50">
                      <td className="px-4 py-3 font-medium text-slate-700 flex items-center gap-1.5">
                        {row.icon}{row.label}
                      </td>
                      {result.products.map(p => {
                        let value: string | number = "-";
                        if (row.key === "risk") {
                          value = p.risk.risk_score;
                        } else if (row.key === "profit") {
                          value = `${(p.supply.profit_margin * 100).toFixed(0)}%`;
                        } else if (row.key in p.score) {
                          value = p.score[row.key as keyof typeof p.score];
                        }
                        const isBest = (row.key === "composite_score" && result.summary.best_score?.asin === p.asin) ||
                          (row.key === "risk" && result.summary.best_risk?.asin === p.asin) ||
                          (row.key === "profit" && result.summary.best_profit?.asin === p.asin);
                        return (
                          <td key={p.asin} className={`px-4 py-3 text-center font-medium ${isBest ? "bg-primary-50" : ""}`}>
                            <span className={row.color}>{value}</span>
                            {isBest && <span className="ml-1 text-xs text-success">★</span>}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                  <tr className="border-b border-slate-100">
                    <td className="px-4 py-3 font-medium text-slate-700">评分</td>
                    {result.products.map(p => (
                      <td key={p.asin} className="px-4 py-3 text-center">
                        <span className="text-amber-500 flex items-center justify-center gap-0.5">
                          <Star size={14} fill="currentColor" />{p.rating}
                        </span>
                      </td>
                    ))}
                  </tr>
                </tbody>
              </table>
            </div>
          </div>

          {/* Risk Comparison */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mt-6">
            {result.products.map(p => (
              <div key={p.asin} className="bg-white rounded-xl border border-slate-200 p-5">
                <h4 className="font-semibold text-slate-800 mb-3">{ASIN_LABELS[p.asin] || p.title.slice(0, 20)}</h4>
                <div className="flex items-center gap-2 mb-3">
                  <span className="text-2xl font-bold text-slate-900">{p.risk.risk_score}</span>
                  <span className={`px-2 py-0.5 rounded text-xs font-medium ${riskLevelColors[p.risk.risk_level] || "bg-slate-100"}`}>
                    {p.risk.risk_level}
                  </span>
                  {p.risk.is_blocked && <Tag color="danger" size="sm">阻断</Tag>}
                </div>
                <p className="text-xs text-slate-500 mb-3">{p.risk.summary}</p>
                {p.risk.warning_flags.length > 0 && (
                  <div className="flex flex-wrap gap-1">
                    {p.risk.warning_flags.map(f => (
                      <span key={f} className="text-xs px-2 py-0.5 bg-amber-50 text-amber-700 rounded">{f}</span>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        </>
      )}

      {!result && !loading && (
        <div className="text-center py-16">
          <BarChart3 size={48} className="mx-auto mb-4 text-slate-200" />
          <p className="text-slate-400">选择 2-5 个产品开始对比分析</p>
          <p className="text-slate-300 text-sm mt-1">支持 ASIN 或关键词搜索</p>
        </div>
      )}
    </div>
  );
}