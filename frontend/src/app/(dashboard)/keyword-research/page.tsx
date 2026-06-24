"use client";

import React, { useState, useRef, useEffect, useCallback } from "react";
import { Search, TrendingUp, BarChart3, DollarSign, Target, Calendar, X, ExternalLink } from "lucide-react";
import Tag from "@/components/ui/Tag";
import ProgressBar from "@/components/ui/ProgressBar";
import LoadingState from "@/components/ui/LoadingState";
import DataSourceBadge from "@/components/ui/DataSourceBadge";

interface TrendPoint {
  month?: string;
  date?: string;
  volume?: number;
  value?: number;
}

interface RelatedKeyword {
  keyword: string;
  search_volume: number;
  competition: string;
}

interface TopProduct {
  asin: string;
  title: string;
  price: number;
  rating: number;
  reviews: number;
  url: string;
  data_accuracy?: string;
}

interface KeywordResult {
  keyword: string;
  search_volume: number;
  search_volume_trend: TrendPoint[];
  trend_source?: string;
  competition_index: number;
  competition_level: string;
  cpc: number;
  opportunity_score: number;
  seasonality: string;
  related_keywords: RelatedKeyword[];
  top_products: TopProduct[];
}

export default function KeywordResearchPage() {
  const [query, setQuery] = useState("");
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [suggestionsOpen, setSuggestionsOpen] = useState(false);
  const [suggestionsLoading, setSuggestionsLoading] = useState(false);
  const [results, setResults] = useState<KeywordResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dataSource, setDataSource] = useState<{ source: string; timestamp: string | null }>({ source: "mock", timestamp: null });
  const inputRef = useRef<HTMLInputElement>(null);
  const suggestionsRef = useRef<HTMLDivElement>(null);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Fetch suggestions with debounce
  useEffect(() => {
    if (!query.trim() || query.length < 2) {
      setSuggestions([]);
      setSuggestionsOpen(false);
      return;
    }

    if (debounceRef.current) clearTimeout(debounceRef.current);

    debounceRef.current = setTimeout(async () => {
      setSuggestionsLoading(true);
      try {
        const res = await fetch(`/api/v1/keyword-research/suggestions?q=${encodeURIComponent(query.trim())}`);
        const data = await res.json();
        if (data.success && Array.isArray(data.data)) {
          setSuggestions(data.data.slice(0, 8));
          setSuggestionsOpen(true);
        }
      } catch {
        setSuggestions([]);
      } finally {
        setSuggestionsLoading(false);
      }
    }, 300);

    return () => {
      if (debounceRef.current) clearTimeout(debounceRef.current);
    };
  }, [query]);

  // Close suggestions on outside click
  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (
        suggestionsRef.current &&
        !suggestionsRef.current.contains(e.target as Node) &&
        inputRef.current &&
        !inputRef.current.contains(e.target as Node)
      ) {
        setSuggestionsOpen(false);
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  const handleSearch = useCallback(async (keyword: string) => {
    if (!keyword.trim()) return;
    setQuery(keyword);
    setSuggestionsOpen(false);
    setLoading(true);
    setError(null);
    setResults(null);
    try {
      const res = await fetch("/api/v1/keyword-research/search", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ keyword: keyword.trim() }),
      });
      const data = await res.json();
      if (data.success) {
        setResults(data.data);
        setDataSource({ source: data.source || "mock", timestamp: data.data_timestamp || null });
      } else {
        setError(data.message || "搜索失败，请重试");
      }
    } catch {
      setError("网络错误，请检查连接后重试");
    } finally {
      setLoading(false);
    }
  }, []);

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter") {
      handleSearch(query);
    }
  };

  const handleSelectSuggestion = (suggestion: string) => {
    handleSearch(suggestion);
  };

  const handleClear = () => {
    setQuery("");
    setResults(null);
    setError(null);
    setSuggestions([]);
    setSuggestionsOpen(false);
    inputRef.current?.focus();
  };

  const competitionColor = (level: string) => {
    if (level === "低") return "success";
    if (level === "中") return "warning";
    return "danger";
  };

  const renderStars = (rating: number) => {
    const full = Math.floor(rating);
    const hasHalf = rating - full >= 0.25;
    return (
      <span className="text-amber-400 text-sm">
        {"★".repeat(full)}
        {hasHalf ? "☆" : ""}
        {"☆".repeat(Math.max(0, 5 - full - (hasHalf ? 1 : 0)))}
      </span>
    );
  };

  return (
    <div className="max-w-6xl mx-auto">
      <div className="flex items-center justify-between mb-3">
        <div>
          <h2 className="text-3xl font-bold text-slate-900">关键词研究</h2>
          <p className="text-slate-500">搜索亚马逊关键词，分析搜索量、竞争度、CPC 和机会评分</p>
        </div>
        {results && <DataSourceBadge source={dataSource.source as "real" | "ai" | "mock"} timestamp={dataSource.timestamp} />}
      </div>

      {/* Search */}
      <div className="bg-white rounded-xl border border-slate-200 p-6 mb-8">
        <div className="relative max-w-2xl">
          <div className="flex gap-3">
            <div className="flex-1 relative">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" size={18} />
              <input
                ref={inputRef}
                type="text"
                value={query}
                onChange={e => setQuery(e.target.value)}
                onKeyDown={handleKeyDown}
                onFocus={() => { if (suggestions.length > 0) setSuggestionsOpen(true); }}
                placeholder="输入关键词，如 blender、yoga mat、phone case..."
                className="w-full pl-10 pr-10 py-3 rounded-lg border border-slate-200 focus:outline-none focus:ring-2 focus:ring-primary/20 text-slate-900"
              />
              {query && (
                <button
                  onClick={handleClear}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600"
                >
                  <X size={16} />
                </button>
              )}
            </div>
            <button
              onClick={() => handleSearch(query)}
              disabled={!query.trim() || loading}
              className="px-6 py-3 bg-primary text-white rounded-lg font-medium hover:bg-primary-700 disabled:opacity-50 transition flex items-center gap-2 whitespace-nowrap"
            >
              <Search size={18} />
              搜索
            </button>
          </div>

          {/* Suggestions dropdown */}
          {suggestionsOpen && suggestions.length > 0 && (
            <div
              ref={suggestionsRef}
              className="absolute z-10 mt-1 w-full bg-white rounded-lg border border-slate-200 shadow-lg overflow-hidden"
            >
              {suggestionsLoading ? (
                <div className="px-4 py-3 text-sm text-slate-400 flex items-center gap-2">
                  <span className="animate-spin w-3 h-3 border border-slate-300 border-t-transparent rounded-full" />
                  加载中...
                </div>
              ) : (
                suggestions.map((s, i) => (
                  <button
                    key={i}
                    onClick={() => handleSelectSuggestion(s)}
                    className="w-full text-left px-4 py-2.5 text-sm text-slate-700 hover:bg-primary-50 hover:text-primary transition flex items-center gap-2"
                  >
                    <Search size={14} className="text-slate-400 shrink-0" />
                    {s}
                  </button>
                ))
              )}
            </div>
          )}
        </div>
      </div>

      {/* Loading */}
      {loading && <LoadingState text="正在分析关键词数据..." />}

      {/* Error */}
      {error && (
        <div className="bg-danger-50 border border-danger/20 rounded-xl p-4 text-danger text-sm mb-8">
          {error}
        </div>
      )}

      {/* Results */}
      {results && !loading && (
        <div className="space-y-6">
          {/* Keyword header */}
          <div className="flex items-center gap-3">
            <TrendingUp size={24} className="text-primary" />
            <h3 className="text-2xl font-bold text-slate-900">
              关键词: <span className="text-primary">{results.keyword}</span>
            </h3>
            <Tag color={competitionColor(results.competition_level)}>
              竞争度: {results.competition_level}
            </Tag>
          </div>

          {/* Key metrics */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            {/* Search Volume */}
            <div className="bg-white rounded-xl border border-slate-200 p-5">
              <div className="flex items-center gap-2 text-slate-400 mb-2">
                <BarChart3 size={16} />
                <span className="text-xs font-medium">月搜索量</span>
              </div>
              <div className="text-2xl font-bold text-slate-900">
                {results.search_volume.toLocaleString()}
              </div>
            </div>

            {/* CPC */}
            <div className="bg-white rounded-xl border border-slate-200 p-5">
              <div className="flex items-center gap-2 text-slate-400 mb-2">
                <DollarSign size={16} />
                <span className="text-xs font-medium">CPC</span>
              </div>
              <div className="text-2xl font-bold text-slate-900">
                ${results.cpc.toFixed(2)}
              </div>
            </div>

            {/* Opportunity Score */}
            <div className="bg-white rounded-xl border border-slate-200 p-5">
              <div className="flex items-center gap-2 text-slate-400 mb-2">
                <Target size={16} />
                <span className="text-xs font-medium">机会评分</span>
              </div>
              <div className="text-2xl font-bold text-slate-900 mb-2">
                {results.opportunity_score}
              </div>
              <ProgressBar value={results.opportunity_score} max={100} size="sm" />
            </div>

            {/* Seasonality */}
            <div className="bg-white rounded-xl border border-slate-200 p-5">
              <div className="flex items-center gap-2 text-slate-400 mb-2">
                <Calendar size={16} />
                <span className="text-xs font-medium">季节性</span>
              </div>
              <div className="text-2xl font-bold text-slate-900">
                {results.seasonality}
              </div>
            </div>
          </div>

          {/* 12-month trend chart */}
          <div className="bg-white rounded-xl border border-slate-200 p-6">
            <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2">
              <BarChart3 size={18} className="text-primary" />
              搜索量趋势
              {results.trend_source && (
                <span className="text-xs text-slate-400 font-normal ml-1">({results.trend_source})</span>
              )}
            </h3>
            <div className="flex items-end gap-2" style={{ height: 220 }}>
              {(() => {
                const points = results.search_volume_trend || [];
                const values = points.map(p => p.volume ?? p.value ?? 0);
                const maxVol = Math.max(...values, 1);
                return points.map((point, i) => {
                  const v = point.volume ?? point.value ?? 0;
                  const h = (v / maxVol) * 200;
                  const label = point.month || (point.date ? point.date.slice(5) : "");
                  return (
                    <div key={i} className="flex flex-col items-center flex-1 min-w-0">
                      <span className="text-xs font-medium text-slate-700 mb-1">
                        {v >= 1000 ? `${(v / 1000).toFixed(1)}k` : v}
                      </span>
                      <div
                        className="w-full rounded-t-md transition-all duration-500"
                        style={{
                          height: `${Math.max(h, 4)}px`,
                          backgroundColor: v >= maxVol * 0.8 ? "#2563EB" : "#93C5FD",
                          maxWidth: 40,
                        }}
                      />
                      <span className="text-xs text-slate-500 mt-1 truncate w-full text-center">
                        {label}
                      </span>
                    </div>
                  );
                });
              })()}
            </div>
          </div>

          {/* Tables row */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            {/* Related Keywords */}
            <div className="bg-white rounded-xl border border-slate-200 p-6">
              <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2">
                <TrendingUp size={18} className="text-primary" />
                相关关键词
              </h3>
              {results.related_keywords.length === 0 ? (
                <p className="text-sm text-slate-400 py-4 text-center">暂无相关关键词</p>
              ) : (
                <div className="overflow-hidden">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="border-b border-slate-100">
                        <th className="text-left py-2 text-slate-500 font-medium">关键词</th>
                        <th className="text-right py-2 text-slate-500 font-medium">搜索量</th>
                        <th className="text-right py-2 text-slate-500 font-medium">竞争度</th>
                      </tr>
                    </thead>
                    <tbody>
                      {results.related_keywords.slice(0, 10).map((kw, i) => (
                        <tr key={i} className="border-b border-slate-50 last:border-0">
                          <td className="py-2.5 text-slate-800 font-medium">
                            <button
                              onClick={() => handleSearch(kw.keyword)}
                              className="text-left hover:text-primary transition"
                            >
                              {kw.keyword}
                            </button>
                          </td>
                          <td className="py-2.5 text-right text-slate-600">
                            {kw.search_volume.toLocaleString()}
                          </td>
                          <td className="py-2.5 text-right">
                            <Tag size="sm" color={competitionColor(kw.competition)}>
                              {kw.competition}
                            </Tag>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            {/* Top Products */}
            <div className="bg-white rounded-xl border border-slate-200 p-6">
              <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2">
                <Target size={18} className="text-primary" />
                头部产品
                {results.top_products.length > 0 && results.top_products[0].data_accuracy && (
                  <span className="text-xs font-normal text-amber-500 bg-amber-50 px-2 py-0.5 rounded-full">
                    {results.top_products[0].data_accuracy}
                  </span>
                )}
              </h3>
              {results.top_products.length === 0 ? (
                <p className="text-sm text-slate-400 py-4 text-center">暂无产品数据</p>
              ) : (
                <div className="space-y-3">
                  {results.top_products.slice(0, 8).map((product, i) => (
                    <a
                      key={i}
                      href={product.url || `https://www.amazon.com/dp/${product.asin}`}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="flex items-center gap-3 p-3 bg-slate-50 rounded-lg hover:bg-primary-50 hover:border-primary/20 border border-transparent transition group/product cursor-pointer"
                    >
                      <div className="w-8 h-8 rounded-lg bg-slate-200 group-hover/product:bg-primary/20 flex items-center justify-center text-xs font-bold text-slate-500 group-hover/product:text-primary shrink-0">
                        {i + 1}
                      </div>
                      <div className="flex-1 min-w-0">
                        <p className="text-sm font-medium text-slate-800 truncate group-hover/product:text-primary transition">
                          {product.title}
                        </p>
                        <div className="flex items-center gap-3 mt-0.5">
                          <span className="text-xs text-slate-500">
                            ${product.price.toFixed(2)}
                          </span>
                          <span className="text-xs text-slate-500 flex items-center gap-0.5">
                            {renderStars(product.rating)}
                            <span className="ml-0.5">{product.rating.toFixed(1)}</span>
                          </span>
                          <span className="text-xs text-slate-400">
                            {product.reviews.toLocaleString()} 评论
                          </span>
                        </div>
                      </div>
                      <ExternalLink size={14} className="text-slate-300 group-hover/product:text-primary shrink-0 opacity-0 group-hover/product:opacity-100 transition" />
                    </a>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Empty state */}
      {!results && !loading && !error && (
        <div className="flex flex-col items-center justify-center py-20 text-slate-400">
          <Search size={64} className="mb-4 opacity-20" />
          <p className="text-lg font-medium mb-1">输入关键词开始研究</p>
          <p className="text-sm">搜索任意亚马逊关键词，获取搜索量、竞争度、CPC 等数据</p>
        </div>
      )}
    </div>
  );
}