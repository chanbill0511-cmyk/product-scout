"use client";

import React, { useState, useCallback } from "react";
import {
  Compass, TrendingUp, Target, DollarSign, BarChart3, AlertCircle, Shield,
  ArrowUp, ArrowDown, Minus, X, Search, ChevronRight, ExternalLink, Zap,
} from "lucide-react";
import Tag from "@/components/ui/Tag";
import ProgressBar from "@/components/ui/ProgressBar";
import LoadingState, { EmptyState } from "@/components/ui/LoadingState";

// ─── Types ───────────────────────────────────────────────

interface NicheItem {
  keyword: string; category: string; search_volume: number; avg_price: number;
  competition: string; margin: number; growth: number; opportunity_score: number;
  seasonality: string; trend: string; niche_level: string;
}

interface NicheDetail {
  keyword: string; category: string; niche_level: string;
  scores: { demand_score: number; competition_score: number; profit_score: number; trend_score: number; barrier_score: number; overall_score: number };
  analysis: { market_size: string; growth_rate: string; competitor_count: number; avg_price: number; avg_margin: string; seasonality: string; entry_difficulty: string; niche_level: string };
  recommendation: string;
  trends?: { source: string; points: { date: string; value: number }[]; avg_value: number; trend_direction: string };
  top_products: { asin: string; title: string; price: number; rating: number; reviews: number; url: string; rank: number }[];
}

interface DiscoverResponse {
  niches: NicheItem[];
  total: number;
  stats: { total_niches: number; filtered_count: number; blue_ocean: number; red_ocean: number; avg_opportunity: number; avg_growth: number };
  filters: { price_range: string; max_competition: string; sort_by: string };
}

const CATEGORY_OPTIONS = [
  { value: "", label: "全部" }, { value: "kitchen", label: "厨房" }, { value: "office", label: "办公" },
  { value: "pet_supplies", label: "宠物" }, { value: "sports", label: "运动" }, { value: "baby", label: "母婴" },
  { value: "electronics", label: "电子" }, { value: "home", label: "家居" },
];
const COMPETITION_OPTIONS = [
  { value: "", label: "不限" }, { value: "low", label: "低" }, { value: "medium", label: "中" }, { value: "high", label: "高" },
];
const SORT_OPTIONS = [
  { value: "opportunity", label: "机会评分" }, { value: "demand", label: "搜索量" }, { value: "growth", label: "增长率" }, { value: "margin", label: "利润率" },
];
const NICHE_LEVELS = [
  { value: "", label: "全部" }, { value: "蓝海", label: "蓝海" }, { value: "红海", label: "红海" },
];
const CATEGORY_LABELS: Record<string, string> = {
  kitchen: "厨房", office: "办公", pet_supplies: "宠物", sports: "运动", baby: "母婴", electronics: "电子", home: "家居",
};
const SCORE_BAR_CONFIG: { key: keyof NicheDetail["scores"]; label: string; color: string }[] = [
  { key: "demand_score", label: "市场需求", color: "bg-blue-500" },
  { key: "competition_score", label: "竞争强度", color: "bg-orange-500" },
  { key: "profit_score", label: "利润空间", color: "bg-green-500" },
  { key: "trend_score", label: "趋势增长", color: "bg-purple-500" },
  { key: "barrier_score", label: "进入壁垒", color: "bg-amber-500" },
  { key: "overall_score", label: "综合评分", color: "bg-primary" },
];

function competitionLabel(level: string) { return level === "low" ? "低" : level === "medium" ? "中" : level === "high" ? "高" : level; }
function compColor(level: string): "success" | "warning" | "danger" | "slate" {
  if (level === "低" || level === "low") return "success";
  if (level === "中" || level === "medium") return "warning";
  if (level === "高" || level === "high") return "danger";
  return "slate";
}
function renderStars(rating: number) {
  const full = Math.floor(rating);
  return <span className="text-amber-400 text-xs">{"★".repeat(full)}{"☆".repeat(Math.max(0, 5 - full))}</span>;
}

export default function NicheFinderPage() {
  const [category, setCategory] = useState("");
  const [minPrice, setMinPrice] = useState(0);
  const [maxPrice, setMaxPrice] = useState(100);
  const [maxCompetition, setMaxCompetition] = useState("");
  const [sortBy, setSortBy] = useState("opportunity");
  const [nicheLevel, setNicheLevel] = useState("");
  const [niches, setNiches] = useState<NicheItem[]>([]);
  const [stats, setStats] = useState<DiscoverResponse["stats"] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [searched, setSearched] = useState(false);
  const [selectedKeyword, setSelectedKeyword] = useState<string | null>(null);
  const [detail, setDetail] = useState<NicheDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);

  const handleDiscover = useCallback(async () => {
    setLoading(true); setError(null); setSearched(true); setNiches([]); setStats(null); setSelectedKeyword(null); setDetail(null);
    const params = new URLSearchParams();
    if (category) params.set("category", category);
    if (minPrice > 0) params.set("min_price", String(minPrice));
    if (maxPrice < 100) params.set("max_price", String(maxPrice));
    if (maxCompetition) params.set("max_competition", maxCompetition);
    params.set("sort_by", sortBy);
    if (nicheLevel) params.set("niche_level", nicheLevel);
    try {
      const res = await fetch(`/api/v1/niche-finder/discover?${params}`);
      const data = await res.json();
      if (data.success) {
        setNiches(data.data.niches || []);
        setStats(data.data.stats || null);
      } else setError(data.message || "查询失败");
    } catch { setError("网络错误"); }
    finally { setLoading(false); }
  }, [category, minPrice, maxPrice, maxCompetition, sortBy, nicheLevel]);

  const handleOpenDetail = useCallback(async (keyword: string) => {
    setSelectedKeyword(keyword); setDetailLoading(true); setDetail(null);
    try {
      const res = await fetch(`/api/v1/niche-finder/score?keyword=${encodeURIComponent(keyword)}`);
      const data = await res.json();
      if (data.success) setDetail(data.data);
    } catch {} finally { setDetailLoading(false); }
  }, []);

  return (
    <div className="max-w-6xl mx-auto">
      <h2 className="text-3xl font-bold text-slate-900 mb-3">机会发现</h2>
      <p className="text-slate-500 mb-8">基于多维数据智能发现高潜力细分市场，快速定位蓝海机会</p>

      {/* Filters */}
      <div className="bg-white rounded-xl border border-slate-200 p-6 mb-6">
        <div className="flex flex-wrap items-end gap-4">
          <div className="flex flex-col gap-1.5">
            <label className="text-xs font-medium text-slate-500">品类</label>
            <select value={category} onChange={e => setCategory(e.target.value)} className="h-10 px-3 rounded-lg border border-slate-200 bg-white text-sm text-slate-700 focus:outline-none focus:ring-2 focus:ring-primary/20 min-w-[110px]">
              {CATEGORY_OPTIONS.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          </div>
          <div className="flex flex-col gap-1.5">
            <label className="text-xs font-medium text-slate-500">最低价格</label>
            <input type="range" min={0} max={100} value={minPrice} onChange={e => { const v = +e.target.value; setMinPrice(v); if (v > maxPrice) setMaxPrice(v); }} className="w-28 accent-primary" />
            <span className="text-xs text-slate-600">${minPrice}</span>
          </div>
          <div className="flex flex-col gap-1.5">
            <label className="text-xs font-medium text-slate-500">最高价格</label>
            <input type="range" min={0} max={100} value={maxPrice} onChange={e => { const v = +e.target.value; setMaxPrice(v); if (v < minPrice) setMinPrice(v); }} className="w-28 accent-primary" />
            <span className="text-xs text-slate-600">${maxPrice}</span>
          </div>
          <div className="flex flex-col gap-1.5">
            <label className="text-xs font-medium text-slate-500">最大竞争</label>
            <select value={maxCompetition} onChange={e => setMaxCompetition(e.target.value)} className="h-10 px-3 rounded-lg border border-slate-200 bg-white text-sm text-slate-700 focus:outline-none focus:ring-2 focus:ring-primary/20 min-w-[100px]">
              {COMPETITION_OPTIONS.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          </div>
          <div className="flex flex-col gap-1.5">
            <label className="text-xs font-medium text-slate-500">排序</label>
            <select value={sortBy} onChange={e => setSortBy(e.target.value)} className="h-10 px-3 rounded-lg border border-slate-200 bg-white text-sm text-slate-700 focus:outline-none focus:ring-2 focus:ring-primary/20 min-w-[110px]">
              {SORT_OPTIONS.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          </div>
          <div className="flex flex-col gap-1.5">
            <label className="text-xs font-medium text-slate-500">市场类型</label>
            <select value={nicheLevel} onChange={e => setNicheLevel(e.target.value)} className="h-10 px-3 rounded-lg border border-slate-200 bg-white text-sm text-slate-700 focus:outline-none focus:ring-2 focus:ring-primary/20 min-w-[100px]">
              {NICHE_LEVELS.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          </div>
          <button onClick={handleDiscover} disabled={loading} className="h-10 px-6 bg-primary text-white rounded-lg font-medium hover:bg-primary-700 disabled:opacity-50 transition flex items-center gap-2 whitespace-nowrap">
            <Compass size={18} />发现机会
          </button>
        </div>
      </div>

      {/* Stats */}
      {stats && !loading && (
        <div className="grid grid-cols-2 md:grid-cols-5 gap-3 mb-6">
          <div className="bg-white rounded-xl border border-slate-200 p-3 text-center"><p className="text-xs text-slate-400">发现机会</p><p className="text-xl font-bold text-primary">{stats.filtered_count}</p></div>
          <div className="bg-white rounded-xl border border-slate-200 p-3 text-center"><p className="text-xs text-slate-400">蓝海市场</p><p className="text-xl font-bold text-success">{stats.blue_ocean}</p></div>
          <div className="bg-white rounded-xl border border-slate-200 p-3 text-center"><p className="text-xs text-slate-400">红海市场</p><p className="text-xl font-bold text-danger">{stats.red_ocean}</p></div>
          <div className="bg-white rounded-xl border border-slate-200 p-3 text-center"><p className="text-xs text-slate-400">平均机会</p><p className="text-xl font-bold text-slate-800">{stats.avg_opportunity}</p></div>
          <div className="bg-white rounded-xl border border-slate-200 p-3 text-center"><p className="text-xs text-slate-400">平均增长</p><p className="text-xl font-bold text-slate-800">{stats.avg_growth}%</p></div>
        </div>
      )}

      {loading && <LoadingState text="正在分析市场机会..." />}
      {error && <div className="bg-danger-50 border border-danger/20 rounded-xl p-4 text-danger text-sm mb-8">{error}</div>}

      {/* Results Grid */}
      {!loading && niches.length > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4 mb-8">
          {niches.map(niche => (
            <button key={niche.keyword} onClick={() => handleOpenDetail(niche.keyword)}
              className={`text-left bg-white rounded-xl border transition-all hover:shadow-md hover:border-primary/30 p-5 group ${selectedKeyword === niche.keyword ? "border-primary ring-2 ring-primary/20" : "border-slate-200"}`}>
              <div className="flex items-start justify-between mb-3">
                <div className="flex-1 min-w-0">
                  <h3 className="font-bold text-slate-900 truncate group-hover:text-primary">{niche.keyword}</h3>
                  <div className="flex items-center gap-2 mt-1">
                    <Tag color="slate" size="sm">{CATEGORY_LABELS[niche.category] || niche.category}</Tag>
                    <Tag color={compColor(competitionLabel(niche.competition))} size="sm">{competitionLabel(niche.competition)}竞争</Tag>
                    {niche.niche_level === "蓝海" && <Tag color="success" size="sm">蓝海</Tag>}
                    {niche.niche_level === "红海" && <Tag color="danger" size="sm">红海</Tag>}
                  </div>
                </div>
                <ChevronRight size={18} className="text-slate-300 group-hover:text-primary shrink-0 mt-1" />
              </div>
              <div className="grid grid-cols-2 gap-3 mb-3">
                <div><div className="flex items-center gap-1 text-slate-400 mb-0.5"><BarChart3 size={12} /><span className="text-xs">搜索量</span></div><p className="text-sm font-semibold text-slate-800">{niche.search_volume >= 1000 ? `${(niche.search_volume / 1000).toFixed(1)}k` : niche.search_volume}</p></div>
                <div><div className="flex items-center gap-1 text-slate-400 mb-0.5"><DollarSign size={12} /><span className="text-xs">均价</span></div><p className="text-sm font-semibold text-slate-800">${niche.avg_price.toFixed(2)}</p></div>
                <div><div className="flex items-center gap-1 text-slate-400 mb-0.5"><TrendingUp size={12} /><span className="text-xs">利润率</span></div><p className="text-sm font-semibold text-green-600">{niche.margin}%</p></div>
                <div><div className="flex items-center gap-1 text-slate-400 mb-0.5"><Target size={12} /><span className="text-xs">增长率</span></div>
                  <p className="text-sm font-semibold text-slate-800 flex items-center gap-0.5">
                    {niche.trend === "up" ? <ArrowUp size={12} className="text-green-500" /> : niche.trend === "down" ? <ArrowDown size={12} className="text-red-500" /> : <Minus size={12} className="text-amber-500" />}
                    {niche.growth > 0 ? "+" : ""}{niche.growth}%
                  </p>
                </div>
              </div>
              <div className="mb-2">
                <div className="flex justify-between text-xs mb-1"><span className="text-slate-500">机会评分</span><span className="font-bold text-primary">{niche.opportunity_score}</span></div>
                <ProgressBar value={niche.opportunity_score} max={100} size="sm" />
              </div>
              <div className="flex items-center gap-2 text-xs text-slate-400">
                <span>季节性: {niche.seasonality}</span>
                <span className="text-slate-300">|</span>
                <span className="flex items-center gap-0.5">趋势 {niche.trend === "up" ? <ArrowUp size={10} className="text-green-500" /> : niche.trend === "stable" ? <Minus size={10} className="text-amber-500" /> : <ArrowDown size={10} className="text-red-500" />}</span>
              </div>
            </button>
          ))}
        </div>
      )}
      {!loading && !error && searched && niches.length === 0 && <EmptyState icon={Compass} text="未发现匹配的市场机会，请调整筛选条件" />}
      {!loading && !error && !searched && (
        <div className="flex flex-col items-center justify-center py-20 text-slate-400">
          <Compass size={64} className="mb-4 opacity-20" />
          <p className="text-lg font-medium mb-1">发现高潜力细分市场</p>
          <p className="text-sm">设置筛选条件，点击「发现机会」开始探索蓝海市场</p>
        </div>
      )}

      {/* Detail Modal */}
      {selectedKeyword && (
        <div className="fixed inset-0 z-50 flex items-start justify-center pt-16 pb-8 px-4">
          <div className="absolute inset-0 bg-black/40" onClick={() => { setSelectedKeyword(null); setDetail(null); }} />
          <div className="relative bg-white rounded-2xl shadow-xl w-full max-w-3xl max-h-[85vh] overflow-auto">
            <div className="sticky top-0 bg-white border-b border-slate-100 px-6 py-4 flex items-center justify-between rounded-t-2xl z-10">
              <div className="flex items-center gap-3">
                <Target size={22} className="text-primary" />
                <h3 className="text-xl font-bold text-slate-900">细分市场分析: {selectedKeyword}</h3>
              </div>
              <button onClick={() => { setSelectedKeyword(null); setDetail(null); }} className="p-2 hover:bg-slate-100 rounded-lg"><X size={20} className="text-slate-500" /></button>
            </div>
            <div className="p-6">
              {detailLoading && <LoadingState text="正在加载详细数据..." />}
              {detail && !detailLoading && (
                <div className="space-y-6">
                  {/* Scores */}
                  <div className="bg-slate-50 rounded-xl p-5">
                    <h4 className="font-semibold text-slate-900 mb-4 flex items-center gap-2"><BarChart3 size={18} className="text-primary" />多维评分</h4>
                    <div className="space-y-3">
                      {SCORE_BAR_CONFIG.map(({ key, label, color }) => (
                        <div key={key}><div className="flex justify-between text-sm mb-1"><span className="text-slate-600">{label}</span><span className="font-semibold text-slate-800">{detail.scores[key]}</span></div>
                          <div className="h-2.5 bg-slate-200 rounded-full overflow-hidden"><div className={`h-full rounded-full transition-all duration-500 ${color}`} style={{ width: `${Math.min(detail.scores[key], 100)}%` }} /></div></div>
                      ))}
                    </div>
                  </div>
                  {/* Market Analysis */}
                  <div className="bg-white rounded-xl border border-slate-200 p-5">
                    <h4 className="font-semibold text-slate-900 mb-4 flex items-center gap-2"><Shield size={18} className="text-primary" />市场分析</h4>
                    <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                      <div><p className="text-xs text-slate-400 mb-0.5">市场规模</p><p className="text-sm font-semibold text-slate-800">{detail.analysis.market_size}</p></div>
                      <div><p className="text-xs text-slate-400 mb-0.5">增长率</p><p className="text-sm font-semibold text-slate-800">{detail.analysis.growth_rate}</p></div>
                      <div><p className="text-xs text-slate-400 mb-0.5">竞品数量</p><p className="text-sm font-semibold text-slate-800">{detail.analysis.competitor_count}</p></div>
                      <div><p className="text-xs text-slate-400 mb-0.5">均价</p><p className="text-sm font-semibold text-slate-800">${detail.analysis.avg_price.toFixed(2)}</p></div>
                      <div><p className="text-xs text-slate-400 mb-0.5">利润率</p><p className="text-sm font-semibold text-green-600">{detail.analysis.avg_margin}</p></div>
                      <div><p className="text-xs text-slate-400 mb-0.5">季节性</p><p className="text-sm font-semibold text-slate-800">{detail.analysis.seasonality}</p></div>
                      <div><p className="text-xs text-slate-400 mb-0.5">进入难度</p><Tag color={compColor(detail.analysis.entry_difficulty)} size="sm">{detail.analysis.entry_difficulty}</Tag></div>
                      <div><p className="text-xs text-slate-400 mb-0.5">市场类型</p><Tag color={detail.analysis.niche_level === "蓝海" ? "success" : "danger"} size="sm">{detail.analysis.niche_level}</Tag></div>
                    </div>
                  </div>
                  {/* Google Trends */}
                  {detail.trends && (
                    <div className="bg-white rounded-xl border border-slate-200 p-5">
                      <h4 className="font-semibold text-slate-900 mb-4 flex items-center gap-2"><Zap size={18} className="text-primary" />Google Trends</h4>
                      <p className="text-xs text-slate-400 mb-3">数据来源: {detail.trends.source} · 平均热度: {detail.trends.avg_value} · 趋势: {detail.trends.trend_direction}</p>
                      <div className="flex items-end gap-1" style={{ height: 120 }}>
                        {detail.trends.points.slice(-30).map((p, i) => {
                          const maxV = Math.max(...detail.trends!.points.slice(-30).map(x => x.value), 1);
                          const h = (p.value / maxV) * 110;
                          return <div key={i} className="flex-1 min-w-0" title={`${p.date}: ${p.value}`}><div className="w-full rounded-t-sm bg-primary/60 hover:bg-primary transition" style={{ height: `${Math.max(h, 2)}px` }} /></div>;
                        })}
                      </div>
                    </div>
                  )}
                  {/* Recommendation */}
                  <div className="bg-primary-50 border border-primary/20 rounded-xl p-5">
                    <h4 className="font-semibold text-slate-900 mb-2 flex items-center gap-2"><AlertCircle size={18} className="text-primary" />推荐建议</h4>
                    <p className="text-sm text-slate-700 leading-relaxed">{detail.recommendation}</p>
                  </div>
                  {/* Top Products */}
                  <div className="bg-white rounded-xl border border-slate-200 p-5">
                    <h4 className="font-semibold text-slate-900 mb-4 flex items-center gap-2"><TrendingUp size={18} className="text-primary" />头部产品 TOP 5</h4>
                    <div className="space-y-3">
                      {detail.top_products.slice(0, 5).map((product, i) => (
                        <a key={i} href={product.url || `https://www.amazon.com/dp/${product.asin}`} target="_blank" rel="noopener noreferrer"
                          className="flex items-center gap-3 p-3 bg-slate-50 rounded-lg hover:bg-primary-50 hover:border-primary/20 border border-transparent transition group/product">
                          <div className="w-8 h-8 rounded-lg bg-slate-200 group-hover/product:bg-primary/20 flex items-center justify-center text-xs font-bold text-slate-500 group-hover/product:text-primary shrink-0">{i + 1}</div>
                          <div className="flex-1 min-w-0">
                            <p className="text-sm font-medium text-slate-800 truncate group-hover/product:text-primary">{product.title}</p>
                            <div className="flex items-center gap-3 mt-0.5">
                              <span className="text-xs text-slate-500">${product.price.toFixed(2)}</span>
                              <span className="text-xs text-slate-500 flex items-center gap-0.5">{renderStars(product.rating)}<span className="ml-0.5">{product.rating.toFixed(1)}</span></span>
                              <span className="text-xs text-slate-400">{product.reviews.toLocaleString()} 评论</span>
                              <span className="text-xs text-slate-400">#{product.rank}</span>
                            </div>
                          </div>
                          <ExternalLink size={14} className="text-slate-300 group-hover/product:text-primary shrink-0 opacity-0 group-hover/product:opacity-100 transition" />
                        </a>
                      ))}
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}