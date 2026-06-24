"use client";

import React, { useState, useEffect } from "react";
import { Search, Star, TrendingUp, Shield, Loader2, BarChart3, Target, DollarSign, Zap, Plus, ChevronDown, Activity } from "lucide-react";
import Tag from "@/components/ui/Tag";
import SimpleBarChart from "@/components/charts/SimpleBarChart";
import LoadingState from "@/components/ui/LoadingState";
import DataSourceBadge from "@/components/ui/DataSourceBadge";

interface Product {
  id: string; asin: string; title: string; brand: string;
  category: string; price: number; rating: number;
  review_count: number; bsr_rank: number; image_url: string;
  _score?: number | null;
  _grade?: string;
  _confidence?: number;
  _recommendation?: string;
}

interface ScoreData {
  composite_score: number | null;
  overall_confidence: number;
  market_score: number | null;
  market_confidence: number;
  competition_score: number | null;
  competition_confidence: number;
  profit_score: number | null;
  profit_confidence: number;
  trend_score: number | null;
  trend_confidence: number;
  barrier_score: number | null;
  barrier_confidence: number;
  missing_fields: string[];
  grade: string | null;
  recommendation: string;
}

interface TrendPoint { date: string; value: number; }

interface RiskQuick {
  risk_score: number; risk_level: string;
  is_blocked: boolean; summary: string; warning_flags: string[];
}

interface HotKeyword {
  keyword: string; current_value: number;
  trend_direction: string; is_seasonal: boolean;
}

export default function HomePage() {
  const [keyword, setKeyword] = useState("");
  const [results, setResults] = useState<Product[]>([]);
  const [loading, setLoading] = useState(false);
  const [searched, setSearched] = useState(false);
  const [selectedProduct, setSelectedProduct] = useState<Product | null>(null);
  const [score, setScore] = useState<ScoreData | null>(null);
  const [trendData, setTrendData] = useState<TrendPoint[]>([]);
  const [riskData, setRiskData] = useState<RiskQuick | null>(null);
  const [hotKeywords, setHotKeywords] = useState<HotKeyword[]>([]);
  const [detailLoading, setDetailLoading] = useState(false);
  const [showDetail, setShowDetail] = useState(false);
  const [dataSource, setDataSource] = useState<{ source: string; timestamp: string | null }>({ source: "mock", timestamp: null });

  useEffect(() => {
    fetch("/api/v1/trends/hot?limit=6")
      .then(r => r.json())
      .then(d => { if (d.success) setHotKeywords(d.data); })
      .catch(() => {});
  }, []);

  const handleSearch = async () => {
    if (!keyword.trim()) return;
    setLoading(true);
    setSearched(true);
    setSelectedProduct(null);
    setScore(null);
    setTrendData([]);
    setRiskData(null);
    setShowDetail(false);
    try {
      const res = await fetch(`/api/v1/products/search?keyword=${encodeURIComponent(keyword)}&page_size=12`);
      const data = await res.json();
      setResults(data.data || []);
      setDataSource({ source: data.source || "mock", timestamp: data.data_timestamp || null });
    } finally {
      setLoading(false);
    }
  };

  const handleProductClick = async (product: Product) => {
    setSelectedProduct(product);
    setDetailLoading(true);
    setShowDetail(true);
    try {
      const [scoreRes, trendRes, riskRes] = await Promise.all([
        fetch(`/api/v1/products/${product.asin}/score`),
        fetch(`/api/v1/trends/data?keyword=${encodeURIComponent(product.title.split(" ").slice(0, 3).join(" "))}&days=30`),
        fetch(`/api/v1/risk/quick?title=${encodeURIComponent(product.title)}&category=${product.category}&target_market=US`),
      ]);
      const [scoreData, trendData, riskData] = await Promise.all([
        scoreRes.json(), trendRes.json(), riskRes.json(),
      ]);
      if (scoreData.success) setScore(scoreData.data);
      if (trendData.success) setTrendData(trendData.data);
      if (riskData.success) setRiskData(riskData.data);
    } catch {} finally {
      setDetailLoading(false);
    }
  };

  const gradeColors: Record<string, string> = {
    S: "bg-emerald-50 text-emerald-600 border-emerald/20",
    A: "bg-success-50 text-success border-success/20",
    B: "bg-primary-50 text-primary border-primary/20",
    C: "bg-warning-50 text-warning border-warning/20",
    D: "bg-danger-50 text-danger border-danger/20",
  };

  const riskLevelLabels: Record<string, string> = { LOW: "低风险", MEDIUM: "中等风险", HIGH: "高风险", BLOCKED: "阻断" };
  const riskLevelColors: Record<string, string> = {
    LOW: "text-success bg-success-50", MEDIUM: "text-warning bg-warning-50",
    HIGH: "text-orange-600 bg-orange-50", BLOCKED: "text-danger bg-danger-50",
  };

  return (
    <div className="max-w-6xl mx-auto">
      {/* Hero */}
      <div className="text-center mb-8">
        <h2 className="text-3xl font-bold text-slate-900 mb-3">市场探索</h2>
        <p className="text-slate-500">输入关键词，一键获取多维度市场分析 — 评分、趋势、风险全链路</p>
      </div>

      {/* Search Bar */}
      <div className="max-w-2xl mx-auto mb-6">
        <div className="flex gap-3">
          <div className="flex-1 relative">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" size={20} />
            <input
              type="text"
              value={keyword}
              onChange={(e) => setKeyword(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && handleSearch()}
              placeholder="输入产品关键词，如 portable blender..."
              className="w-full pl-10 pr-4 py-3 rounded-xl border border-slate-200 bg-white focus:outline-none focus:ring-2 focus:ring-primary/20 focus:border-primary transition"
            />
          </div>
          <button
            onClick={handleSearch}
            disabled={loading}
            className="px-6 py-3 bg-primary text-white rounded-xl font-medium hover:bg-primary-700 disabled:opacity-50 transition flex items-center gap-2"
          >
            {loading ? <Loader2 size={18} className="animate-spin" /> : <Search size={18} />}
            {loading ? "搜索中..." : "搜索"}
          </button>
        </div>
      </div>

      {/* Hot Keywords quick access */}
      {!searched && hotKeywords.length > 0 && (
        <div className="mb-6">
          <p className="text-xs text-slate-400 mb-2 flex items-center gap-1"><Activity size={14} /> 热门趋势关键词</p>
          <div className="flex flex-wrap gap-2">
            {hotKeywords.map(kw => (
              <button
                key={kw.keyword}
                onClick={() => { setKeyword(kw.keyword); handleSearch(); }}
                className="px-3 py-1.5 text-sm bg-slate-50 border border-slate-200 rounded-full hover:bg-primary-50 hover:border-primary/30 hover:text-primary transition"
              >
                {kw.keyword}
                <span className={`ml-1 text-xs ${kw.trend_direction === "up" ? "text-success" : "text-slate-400"}`}>
                  {kw.trend_direction === "up" ? "↑" : "→"}
                </span>
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Results + Detail panel */}
      {searched && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          {/* Product List */}
          <div className={showDetail ? "lg:col-span-2" : "lg:col-span-3"}>
            <div className="flex items-center justify-between mb-4">
              <p className="text-sm text-slate-500">
                {loading ? "搜索中..." : `找到 ${results.length} 个结果 — 点击产品查看多维度分析`}
              </p>
              <DataSourceBadge source={dataSource.source as "real" | "ai" | "mock"} timestamp={dataSource.timestamp} />
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {results.map((product) => (
                <div
                  key={product.id}
                  className={`bg-white rounded-xl border p-5 hover:shadow-md transition cursor-pointer ${selectedProduct?.id === product.id ? "border-primary ring-2 ring-primary/20" : "border-slate-200"}`}
                  onClick={() => handleProductClick(product)}
                >
                  <h3 className="font-semibold text-slate-900 mb-2 line-clamp-2">{product.title}</h3>
                  <div className="flex items-center gap-2 text-sm text-slate-500 mb-3">
                    <Tag size="sm">{product.category}</Tag>
                    <span>{product.brand}</span>
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-xl font-bold text-primary">${product.price}</span>
                    <div className="flex items-center gap-1 text-amber-500">
                      <Star size={16} fill="currentColor" />
                      <span className="text-sm font-medium">{product.rating}</span>
                      <span className="text-xs text-slate-400">({product.review_count})</span>
                    </div>
                  </div>
                  <div className="mt-3 flex items-center gap-4 text-xs text-slate-400">
                    <span className="flex items-center gap-1"><TrendingUp size={14} /> BSR #{product.bsr_rank}</span>
                    <span className="flex items-center gap-1">
                      <Shield size={14} />
                      {product._grade ? (
                        <span className={`font-medium ${product._grade === "S" ? "text-emerald-500" : product._grade === "A" ? "text-success" : product._grade === "B" ? "text-primary" : "text-slate-500"}`}>{product._grade} 级</span>
                      ) : (
                        <span className="text-amber-500">待补数据</span>
                      )}
                    </span>
                  </div>
                </div>
              ))}
            </div>
            {!loading && results.length === 0 && (
              <div className="text-center py-12 text-slate-400">
                <Search size={48} className="mx-auto mb-4 opacity-30" />
                <p>暂无结果，请尝试其他关键词</p>
              </div>
            )}
          </div>

          {/* Detail Panel */}
          {showDetail && selectedProduct && (
            <div className="space-y-4">
              {detailLoading ? (
                <div className="bg-white rounded-xl border border-slate-200 p-6">
                  <LoadingState text="加载分析数据..." />
                </div>
              ) : (
                <>
                  {/* Product Info */}
                  <div className="bg-white rounded-xl border border-slate-200 p-5">
                    <h3 className="font-semibold text-slate-900 mb-1 line-clamp-2">{selectedProduct.title}</h3>
                    <p className="text-sm text-slate-500">{selectedProduct.brand} · {selectedProduct.category}</p>
                    <div className="flex items-center gap-2 mt-2">
                      <span className="text-2xl font-bold text-primary">${selectedProduct.price}</span>
                      <span className="text-sm text-amber-500">★ {selectedProduct.rating}</span>
                    </div>
                  </div>

                  {/* Score */}
                  {score.composite_score !== null && score.composite_score !== undefined ? (
                    <div className="bg-white rounded-xl border border-slate-200 p-5">
                      <h3 className="text-sm font-semibold text-slate-700 mb-3 flex items-center gap-2">
                        <Target size={16} className="text-primary" />综合评分
                      </h3>
                      <div className="flex items-center justify-between mb-4">
                        <div>
                          <span className="text-3xl font-bold text-slate-900">{score.composite_score}</span>
                          <span className="text-sm text-slate-400 ml-2">/ 100</span>
                        </div>
                        {score.grade ? (
                          <span className={`px-3 py-1 rounded-full text-sm font-bold border ${gradeColors[score.grade] || "bg-slate-100 text-slate-600"}`}>
                            {score.grade} 级
                          </span>
                        ) : (
                          <span className="px-3 py-1 rounded-full text-sm font-bold bg-amber-50 text-amber-600 border border-amber-200">
                            待补数据
                          </span>
                        )}
                      </div>
                      <div className="space-y-2">
                        {[
                          { label: "市场机会", value: score.market_score, conf: score.market_confidence, icon: <BarChart3 size={14} /> },
                          { label: "竞争格局", value: score.competition_score, conf: score.competition_confidence, icon: <Target size={14} /> },
                          { label: "利润空间", value: score.profit_score, conf: score.profit_confidence, icon: <DollarSign size={14} /> },
                          { label: "趋势增长", value: score.trend_score, conf: score.trend_confidence, icon: <TrendingUp size={14} /> },
                          { label: "进入壁垒", value: score.barrier_score, conf: score.barrier_confidence, icon: <Shield size={14} /> },
                        ].map(dim => (
                          <div key={dim.label}>
                            <div className="flex justify-between text-xs mb-1">
                              <span className="text-slate-500 flex items-center gap-1">{dim.icon}{dim.label}</span>
                              {dim.value !== null && dim.value !== undefined ? (
                                <span className="font-medium text-slate-700">{dim.value}</span>
                              ) : (
                                <span className="text-slate-300">--</span>
                              )}
                            </div>
                            <div className="h-1.5 bg-slate-100 rounded-full overflow-hidden">
                              <div className={`h-full rounded-full ${(dim.conf || 0) < 0.5 ? "bg-slate-300" : dim.value && dim.value > 70 ? "bg-success" : dim.value && dim.value > 40 ? "bg-warning" : "bg-danger"}`} style={{ width: `${dim.value ?? 0}%` }} />
                            </div>
                          </div>
                        ))}
                      </div>
                      {/* Confidence bar */}
                      <div className="mt-4 pt-3 border-t border-slate-100">
                        <div className="flex justify-between text-xs mb-1">
                          <span className="text-slate-400">数据置信度</span>
                          <span className={`font-medium ${score.overall_confidence >= 0.6 ? "text-success" : score.overall_confidence >= 0.3 ? "text-warning" : "text-danger"}`}>
                            {(score.overall_confidence * 100).toFixed(0)}%
                          </span>
                        </div>
                        <div className="h-1.5 bg-slate-100 rounded-full overflow-hidden">
                          <div className={`h-full rounded-full ${score.overall_confidence >= 0.6 ? "bg-success" : score.overall_confidence >= 0.3 ? "bg-warning" : "bg-danger"}`} style={{ width: `${score.overall_confidence * 100}%` }} />
                        </div>
                        {score.recommendation && (
                          <p className="text-xs text-slate-500 mt-2">{score.recommendation}</p>
                        )}
                      </div>
                      {/* Missing fields */}
                      {score.missing_fields && score.missing_fields.length > 0 && (
                        <div className="mt-3 pt-3 border-t border-slate-100">
                          <p className="text-xs text-slate-400 mb-1">缺失数据：</p>
                          <div className="flex flex-wrap gap-1">
                            {score.missing_fields.slice(0, 6).map(f => (
                              <span key={f} className="text-xs px-1.5 py-0.5 bg-slate-50 text-slate-400 rounded">{f.replace(/\[.*?\]\s*/, "")}</span>
                            ))}
                            {score.missing_fields.length > 6 && (
                              <span className="text-xs text-slate-300">+{score.missing_fields.length - 6} 项</span>
                            )}
                          </div>
                        </div>
                      )}
                    </div>
                  ) : (
                    <div className="bg-white rounded-xl border border-slate-200 p-5">
                      <h3 className="text-sm font-semibold text-slate-700 mb-3 flex items-center gap-2">
                        <Target size={16} className="text-primary" />综合评分
                      </h3>
                      <div className="text-center py-6">
                        <span className="text-2xl font-bold text-amber-500">待补数据</span>
                        <p className="text-xs text-slate-400 mt-2">缺失搜索量、成本、竞品等核心数据</p>
                        <p className="text-xs text-slate-400">无法生成可靠评分</p>
                      </div>
                      {score.missing_fields && score.missing_fields.length > 0 && (
                        <div className="mt-2 pt-3 border-t border-slate-100">
                          <p className="text-xs text-slate-400 mb-1">缺失数据：</p>
                          <div className="flex flex-wrap gap-1">
                            {score.missing_fields.slice(0, 8).map(f => (
                              <span key={f} className="text-xs px-1.5 py-0.5 bg-slate-50 text-slate-400 rounded">{f.replace(/\[.*?\]\s*/, "")}</span>
                            ))}
                            {score.missing_fields.length > 8 && (
                              <span className="text-xs text-slate-300">+{score.missing_fields.length - 8} 项</span>
                            )}
                          </div>
                        </div>
                      )}
                    </div>
                  )}

                  {/* Risk Quick */}
                  {riskData && (
                    <div className="bg-white rounded-xl border border-slate-200 p-5">
                      <h3 className="text-sm font-semibold text-slate-700 mb-3 flex items-center gap-2">
                        <Shield size={16} className="text-danger" />快速风险评估
                      </h3>
                      <div className="flex items-center gap-3 mb-3">
                        <span className="text-2xl font-bold text-slate-900">{riskData.risk_score}</span>
                        <span className={`px-2 py-0.5 rounded text-xs font-medium ${riskLevelColors[riskData.risk_level] || "bg-slate-100"}`}>
                          {riskLevelLabels[riskData.risk_level] || riskData.risk_level}
                        </span>
                        {riskData.is_blocked && (
                          <Tag color="danger" size="sm">阻断</Tag>
                        )}
                      </div>
                      <p className="text-xs text-slate-500 mb-2">{riskData.summary}</p>
                      {riskData.warning_flags.length > 0 && (
                        <div className="flex flex-wrap gap-1">
                          {riskData.warning_flags.map(f => (
                            <span key={f} className="text-xs px-2 py-0.5 bg-amber-50 text-amber-700 rounded border border-amber-200">{f}</span>
                          ))}
                        </div>
                      )}
                    </div>
                  )}

                  {/* Trend Chart */}
                  {trendData.length > 0 && (
                    <div className="bg-white rounded-xl border border-slate-200 p-5">
                      <h3 className="text-sm font-semibold text-slate-700 mb-3 flex items-center gap-2">
                        <TrendingUp size={16} className="text-ai" />30天趋势
                      </h3>
                      <SimpleBarChart
                        data={trendData.slice(-14).map(d => ({
                          label: d.date.slice(5),
                          value: d.value,
                          color: d.value > 60 ? "#2563EB" : d.value > 40 ? "#7C3AED" : "#94A3B8",
                        }))}
                        height={150}
                      />
                    </div>
                  )}
                </>
              )}
            </div>
          )}
        </div>
      )}

      {/* Empty state */}
      {!searched && (
        <div className="text-center py-16">
          <Search size={64} className="mx-auto mb-6 text-slate-200" />
          <p className="text-slate-400 text-lg">输入关键词开始探索市场机会</p>
          <p className="text-slate-300 text-sm mt-2">支持产品名称、品类、ASIN 等搜索，点击产品查看多维度分析</p>
        </div>
      )}
    </div>
  );
}