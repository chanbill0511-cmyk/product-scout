"use client";

import React, { useState, useRef, useEffect } from "react";
import OpportunityToolContext from "@/components/research/OpportunityToolContext";
import { apiFetch as fetch } from "@/lib/api";
import ResearchSave from "@/components/research/ResearchSave";
import {
  Upload, FileText, Clipboard, ChevronDown, Loader2, AlertCircle,
  CheckCircle2, BarChart3, TrendingUp, DollarSign, Search, Shield,
  Users, Star, Activity, ArrowRight, Target,
} from "lucide-react";
import Tag from "@/components/ui/Tag";
import StatCard from "@/components/ui/StatCard";
import DataSourceBadge from "@/components/ui/DataSourceBadge";

// ============================================================================
// Types
// ============================================================================

interface ParsedCompetitor {
  asin: string;
  title: string;
  brand: string;
  price: number;
  rating: number;
  review_count: number;
  is_amazon_brand: boolean;
}

interface ReverseKeywordItem {
  keyword: string;
  frequency: number;
  competitor_count: number;
  sample_asins: string[];
  avg_price: number | null;
  score: number;
  intent: string;
  reason_codes: string[];
  data_source?: "real_traffic" | "listing_inferred";
  search_volume?: number | null;
  search_frequency_rank?: number | null;
  click_share?: number | null;
  conversion_share?: number | null;
  organic_rank?: number | null;
  traffic_source?: string;
}

interface ReverseKeywords {
  status: "present" | "missing";
  data_source?: "real_traffic" | "listing_inferred" | null;
  source?: string | null;
  saved_at?: string;
  items: ReverseKeywordItem[];
  summary: string;
  next_action: string;
}

interface MarketCapacity {
  status: "present" | "missing";
  keyword?: string;
  capacity_score: number;
  entry_window: "OPEN" | "TESTABLE" | "NARROW" | "CLOSED" | "UNKNOWN";
  price_band?: { min: number | null; median: number | null; max: number | null; spread: number | null };
  review_barrier?: { median: number | null; level: string };
  market_structure?: {
    brand_hhi?: number;
    top3_review_share?: number;
    low_review_ratio?: number;
    amazon_brand_share?: number | null;
    market_dominance?: string | null;
  };
  summary: string;
  reason_codes?: string[];
  next_actions?: string[];
}

interface CompetitionReport {
  total_competitors: number;
  avg_price: number;
  avg_rating: number;
  brand_hhi: number;
  top3_review_share: number;
  amazon_brand_share: number;
  low_review_ratio: number;
  price_dispersion: number;
  rating_gap: number;
  market_dominance: string;
  market_dominance_label: string;
  entry_barrier: string;
  entry_barrier_label: string;
  opportunity_score: number;
  confidence: number;
  data_source: string;
  import_count: number;
  traffic_keyword_count?: number;
  warnings: string[];
  parsed_competitors: ParsedCompetitor[];
  traffic_keywords?: ReverseKeywordItem[];
  reverse_keywords?: ReverseKeywords;
  market_capacity?: MarketCapacity;
  evaluation?: EvaluationResult;
}

interface EvaluationResult {
  risk_gate: string;
  risk_gate_reason: string;
  opportunity_score: number | null;
  execution_score: number | null;
  composite_score: number | null;
  overall_confidence: number;
  grade: string;
  decision: string;
  entry_reasons: string[];
  veto_reasons: { reason: string; level: string }[];
  must_fill_data: { field: string; detail: string; priority: string; how_to_get: string }[];
  next_verification_actions: { action: string; detail: string; priority: string; cost: string; timeline: string }[];
  profit: { profit_margin: number; net_profit: number; break_even_acos: number } | null;
  sensitivity: any;
  missing_fields: string[];
}

// ============================================================================
// Component
// ============================================================================

export default function CompetitorsPage() {
  const [tab, setTab] = useState<"csv" | "paste">("csv");
  const [keyword, setKeyword] = useState("");
  const [analyzedKeyword, setAnalyzedKeyword] = useState("");
  const [marketplace, setMarketplace] = useState("");
  const [csvFile, setCsvFile] = useState<File | null>(null);
  const [pasteText, setPasteText] = useState("");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<CompetitionReport | null>(null);
  const [error, setError] = useState("");
  const [showDetail, setShowDetail] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  useEffect(() => { const query=new URLSearchParams(window.location.search);const value=query.get("keyword");if(value)setKeyword(value);if(query.get("marketplace")==="US")setMarketplace("US"); }, []);

  // ==========================================================================
  // Handlers
  // ==========================================================================

  const handleFileDrop = (e: React.DragEvent) => {
    e.preventDefault();
    const file = e.dataTransfer.files[0];
    if (file && (file.name.endsWith(".csv") || file.type === "text/csv")) {
      setCsvFile(file);
      setError("");
    } else {
      setError("请上传 CSV 格式文件");
    }
  };

  const handleFileSelect = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) {
      setCsvFile(file);
      setError("");
    }
  };

  const handleAnalyze = async () => {
    if (!keyword.trim()) {
      setError("请输入搜索关键词");
      return;
    }

    if (!marketplace) { setError("请选择数据所属的 Amazon 站点"); return; }
    setLoading(true);
    setError("");
    setResult(null);

    try {
      if (tab === "csv") {
        if (!csvFile) {
          setError("请选择 CSV 文件");
          setLoading(false);
          return;
        }
        const formData = new FormData();
        formData.append("keyword", keyword.trim());
        formData.append("platform", "amazon");
        formData.append("marketplace", marketplace);
        formData.append("file", csvFile);
        formData.append("top_n", "10");

        const res = await fetch("/api/v1/competition/import/csv", {
          method: "POST",
          body: formData,
        });
        const data = await res.json();
        if (data.success) {
          setResult(data.data);
          setAnalyzedKeyword(keyword.trim());
        } else {
          setError(data.message || "CSV 导入失败");
        }
      } else {
        if (!pasteText.trim()) {
          setError("请粘贴竞品数据");
          setLoading(false);
          return;
        }
        let competitors;
        try {
          competitors = JSON.parse(pasteText);
        } catch {
          setError("JSON 格式错误，请检查粘贴内容");
          setLoading(false);
          return;
        }

        const res = await fetch("/api/v1/competition/import/paste", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            keyword: keyword.trim(),
            platform: "amazon", marketplace,
            competitors,
            top_n: 10,
            run_evaluation: true,
            selling_price: null,
            product_cost: null,
          }),
        });
        const data = await res.json();
        if (data.success) {
          setResult(data.data);
          setAnalyzedKeyword(keyword.trim());
        } else {
          setError(data.message || "数据导入失败");
        }
      }
    } catch (err: any) {
      setError(err.message || "请求失败");
    } finally {
      setLoading(false);
    }
  };

  // ==========================================================================
  // Helpers
  // ==========================================================================

  const getRiskColor = (gate: string) => {
    switch (gate) {
      case "BLOCKED": return "text-red-600 bg-red-50";
      case "HIGH_RISK": return "text-orange-600 bg-orange-50";
      case "NEEDS_REVIEW": return "text-yellow-600 bg-yellow-50";
      case "PASS": return "text-green-600 bg-green-50";
      default: return "text-slate-500 bg-slate-50";
    }
  };

  const getRiskLabel = (gate: string) => {
    switch (gate) {
      case "BLOCKED": return "已拦截";
      case "HIGH_RISK": return "高风险";
      case "NEEDS_REVIEW": return "需补数";
      case "PASS": return "通过";
      default: return gate;
    }
  };

  const getPriorityColor = (p: string) => {
    switch (p) {
      case "BLOCKING": return "bg-red-100 text-red-700";
      case "HIGH": return "bg-orange-100 text-orange-700";
      case "MEDIUM": return "bg-yellow-100 text-yellow-700";
      case "LOW": return "bg-blue-100 text-blue-700";
      default: return "bg-slate-100 text-slate-600";
    }
  };

  const getHhiLabel = (hhi: number) => {
    if (hhi < 1000) return { text: "高度分散", color: "text-green-600" };
    if (hhi < 1500) return { text: "较分散", color: "text-emerald-600" };
    if (hhi < 2500) return { text: "适度集中", color: "text-yellow-600" };
    if (hhi < 4000) return { text: "较集中", color: "text-orange-600" };
    return { text: "高度集中", color: "text-red-600" };
  };

  const getEntryWindowTag = (window: string): { label: string; color: "success" | "warning" | "danger" | "slate" } => {
    switch (window) {
      case "OPEN": return { label: "窗口较好", color: "success" };
      case "TESTABLE": return { label: "可测试", color: "warning" };
      case "NARROW": return { label: "窗口较窄", color: "warning" };
      case "CLOSED": return { label: "暂缓进入", color: "danger" };
      default: return { label: "待补数", color: "slate" };
    }
  };

  const intentLabel = (intent: string) => {
    if (intent === "long_tail") return "长尾词";
    if (intent === "use_case") return "场景词";
    if (intent === "accessory") return "配件词";
    return "品类词";
  };

  const percentLabel = (value?: number | null) => {
    if (value === null || value === undefined) return "-";
    return `${(value * 100).toFixed(value * 100 >= 10 ? 0 : 1)}%`;
  };

  // ==========================================================================
  // Render
  // ==========================================================================

  return (
    <div className="max-w-6xl mx-auto space-y-6">
      <OpportunityToolContext />
      {/* Header */}
      <div>
        <h1 className="text-2xl font-bold text-slate-900">竞品数据导入</h1>
        <p className="text-sm text-slate-500 mt-1">
          上传 CSV 或手动粘贴 Top10 竞品数据，自动分析竞争格局和选品机会
        </p>
      </div>

      {/* Input Card */}
      <div className="bg-white rounded-xl border border-slate-200 p-6 space-y-4">
        {/* Keyword */}
        <div>
          <label className="block text-sm font-medium text-slate-700 mb-1">搜索关键词</label>
          <div className="relative">
            <Search size={18} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              placeholder="输入 Amazon 搜索关键词，如 bluetooth speaker"
              value={keyword}
              onChange={(e) => setKeyword(e.target.value)}
              className="w-full pl-10 pr-4 py-2.5 border border-slate-300 rounded-lg text-sm focus:ring-2 focus:ring-primary/20 focus:border-primary outline-none"
            />
          </div>
        </div>

        <label className="block text-sm font-medium text-slate-700">数据所属站点<select value={marketplace} onChange={e => setMarketplace(e.target.value)} className="mt-1 block w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm"><option value="">请选择站点</option><option value="US">Amazon 美国站</option></select></label>

        {/* Tabs */}
        <div className="flex gap-1 bg-slate-100 rounded-lg p-1">
          <button
            onClick={() => setTab("csv")}
            className={`flex items-center gap-2 px-4 py-2 rounded-md text-sm font-medium transition ${
              tab === "csv" ? "bg-white shadow-sm text-slate-900" : "text-slate-500 hover:text-slate-700"
            }`}
          >
            <Upload size={16} />
            CSV 上传
          </button>
          <button
            onClick={() => setTab("paste")}
            className={`flex items-center gap-2 px-4 py-2 rounded-md text-sm font-medium transition ${
              tab === "paste" ? "bg-white shadow-sm text-slate-900" : "text-slate-500 hover:text-slate-700"
            }`}
          >
            <Clipboard size={16} />
            手动粘贴
          </button>
        </div>

        {/* CSV Upload */}
        {tab === "csv" && (
          <div
            className={`border-2 border-dashed rounded-xl p-8 text-center transition cursor-pointer ${
              csvFile ? "border-primary bg-primary-50/30" : "border-slate-300 hover:border-primary hover:bg-primary-50/20"
            }`}
            onDragOver={(e) => e.preventDefault()}
            onDrop={handleFileDrop}
            onClick={() => fileInputRef.current?.click()}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept=".csv"
              className="hidden"
              onChange={handleFileSelect}
            />
            {csvFile ? (
              <div className="space-y-2">
                <FileText size={32} className="mx-auto text-primary" />
                <p className="text-sm font-medium text-slate-700">{csvFile.name}</p>
                <p className="text-xs text-slate-400">{(csvFile.size / 1024).toFixed(1)} KB</p>
              </div>
            ) : (
              <div className="space-y-2">
                <Upload size={32} className="mx-auto text-slate-400" />
                <p className="text-sm text-slate-600">拖拽 CSV 文件到此处，或点击选择</p>
                <p className="text-xs text-slate-400">
                  竞品列: asin, title, brand, price, review_count, rating；流量词列: keyword, search_volume, ABA Rank, click_share, conversion_share
                </p>
              </div>
            )}
          </div>
        )}

        {/* Manual Paste */}
        {tab === "paste" && (
          <div className="space-y-2">
            <textarea
              placeholder={`粘贴 JSON 格式竞品数据，例如：
[
  {"asin": "B0XXX", "title": "Product A", "brand": "BrandX",
   "price": 29.99, "review_count": 1500, "rating": 4.5, "is_amazon_brand": false},
  {"asin": "B0YYY", "title": "Product B", "brand": "BrandY",
   "price": 39.99, "review_count": 800, "rating": 4.2, "is_amazon_brand": true}
]`}
              value={pasteText}
              onChange={(e) => setPasteText(e.target.value)}
              rows={10}
              className="w-full px-4 py-3 border border-slate-300 rounded-lg text-sm font-mono focus:ring-2 focus:ring-primary/20 focus:border-primary outline-none resize-y"
            />
          </div>
        )}

        {/* Error */}
        {error && (
          <div className="flex items-center gap-2 p-3 bg-red-50 text-red-700 rounded-lg text-sm">
            <AlertCircle size={16} />
            {error}
          </div>
        )}

        {/* Submit */}
        <button
          onClick={handleAnalyze}
          disabled={loading || !keyword.trim()}
          className="w-full flex items-center justify-center gap-2 py-2.5 bg-primary text-white rounded-lg text-sm font-medium hover:bg-primary-600 disabled:opacity-50 disabled:cursor-not-allowed transition"
        >
          {loading ? (
            <>
              <Loader2 size={16} className="animate-spin" />
              分析中...
            </>
          ) : (
            <>
              <BarChart3 size={16} />
              开始分析
            </>
          )}
        </button>
      </div>

      {/* Results */}
      {result && (
        <div className="space-y-6">
          <ResearchSave entrypoint="competition" keyword={analyzedKeyword} title={`${analyzedKeyword} 竞品研究`} summary={`围绕 ${analyzedKeyword} 的竞品结构研究线索，需要结合来源和销售规格复核。`} />
          {/* Competition Overview */}
          <div className="bg-white rounded-xl border border-slate-200 p-6">
            <div className="flex items-center justify-between mb-4">
              <h2 className="text-lg font-bold text-slate-900">竞争分析结果</h2>
              <div className="flex items-center gap-2">
                <DataSourceBadge source={result.data_source as "real" | "ai" | "mock"} />
                <Tag color="slate" size="sm">
                  置信度 {Math.round(result.confidence * 100)}%
                </Tag>
              </div>
            </div>

            {/* Stats Grid */}
            <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-6">
              <StatCard
                icon={<Users size={20} />}
                title="竞品数量"
                value={`${result.total_competitors} 个`}
                color="primary"
              />
              <StatCard
                icon={<DollarSign size={20} />}
                title="均价"
                value={`$${result.avg_price.toFixed(2)}`}
                color="success"
              />
              <StatCard
                icon={<Star size={20} />}
                title="平均评分"
                value={result.avg_rating.toFixed(1)}
                color="warning"
              />
              <StatCard
                icon={<Activity size={20} />}
                title="机会评分"
                value={`${result.opportunity_score}/100`}
                color={result.opportunity_score >= 60 ? "success" : "warning"}
              />
            </div>

            {(result.import_count > 0 || (result.traffic_keyword_count || 0) > 0) && (
              <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-6">
                <div className="p-3 bg-blue-50 rounded-lg border border-blue-100">
                  <p className="text-xs text-blue-600 mb-1">竞品结构行</p>
                  <p className="text-xl font-bold text-blue-900">{result.import_count}</p>
                  <p className="text-xs text-blue-500">用于价格带/评论门槛</p>
                </div>
                <div className="p-3 bg-emerald-50 rounded-lg border border-emerald-100">
                  <p className="text-xs text-emerald-600 mb-1">真实流量词</p>
                  <p className="text-xl font-bold text-emerald-900">{result.traffic_keyword_count || 0}</p>
                  <p className="text-xs text-emerald-500">优先用于反查</p>
                </div>
              </div>
            )}

            {/* v3 Real Metrics */}
            <div className="grid grid-cols-2 md:grid-cols-3 gap-4 mb-4">
              <div className="p-3 bg-slate-50 rounded-lg">
                <p className="text-xs text-slate-500 mb-1">品牌 HHI</p>
                <p className={`text-lg font-bold ${getHhiLabel(result.brand_hhi).color}`}>
                  {result.brand_hhi.toFixed(0)}
                </p>
                <p className="text-xs text-slate-400">{getHhiLabel(result.brand_hhi).text}</p>
              </div>
              <div className="p-3 bg-slate-50 rounded-lg">
                <p className="text-xs text-slate-500 mb-1">Top3 评论占比</p>
                <p className="text-lg font-bold text-slate-900">
                  {(result.top3_review_share * 100).toFixed(0)}%
                </p>
                <p className="text-xs text-slate-400">
                  {result.top3_review_share < 0.3 ? "不集中" : result.top3_review_share < 0.5 ? "适中" : "较集中"}
                </p>
              </div>
              <div className="p-3 bg-slate-50 rounded-lg">
                <p className="text-xs text-slate-500 mb-1">Amazon 自营占比</p>
                <p className={`text-lg font-bold ${result.amazon_brand_share > 0.3 ? "text-red-600" : "text-green-600"}`}>
                  {(result.amazon_brand_share * 100).toFixed(0)}%
                </p>
                <p className="text-xs text-slate-400">
                  {result.amazon_brand_share === 0 ? "无自营" : result.amazon_brand_share > 0.3 ? "占比高" : "正常"}
                </p>
              </div>
              <div className="p-3 bg-slate-50 rounded-lg">
                <p className="text-xs text-slate-500 mb-1">低评论首页比</p>
                <p className={`text-lg font-bold ${result.low_review_ratio >= 0.15 ? "text-green-600" : "text-slate-900"}`}>
                  {(result.low_review_ratio * 100).toFixed(0)}%
                </p>
                <p className="text-xs text-slate-400">
                  {result.low_review_ratio >= 0.2 ? "新卖家机会" : "壁垒较高"}
                </p>
              </div>
              <div className="p-3 bg-slate-50 rounded-lg">
                <p className="text-xs text-slate-500 mb-1">价格离散度</p>
                <p className="text-lg font-bold text-slate-900">
                  {result.price_dispersion.toFixed(2)}
                </p>
                <p className="text-xs text-slate-400">
                  {result.price_dispersion > 0.3 ? "定价空间大" : result.price_dispersion > 0.15 ? "有一定空间" : "价格统一"}
                </p>
              </div>
              <div className="p-3 bg-slate-50 rounded-lg">
                <p className="text-xs text-slate-500 mb-1">评分缺口</p>
                <p className="text-lg font-bold text-slate-900">
                  {result.rating_gap.toFixed(2)}
                </p>
                <p className="text-xs text-slate-400">
                  {result.rating_gap >= 0.5 ? "差异化空间" : "差距小"}
                </p>
              </div>
            </div>
          </div>

          {/* SellerSprite-style Opportunity Add-ons */}
          {(result.market_capacity || result.reverse_keywords) && (
            <div className="grid grid-cols-1 lg:grid-cols-5 gap-6">
              {result.market_capacity && (
                <div className="lg:col-span-2 bg-white rounded-xl border border-slate-200 p-6">
                  <div className="flex items-start justify-between gap-3 mb-4">
                    <div>
                      <h2 className="text-lg font-bold text-slate-900">市场容量卡</h2>
                      <p className="text-xs text-slate-500 mt-1">{result.market_capacity.summary}</p>
                    </div>
                    <Tag color={getEntryWindowTag(result.market_capacity.entry_window).color} size="sm">
                      {getEntryWindowTag(result.market_capacity.entry_window).label}
                    </Tag>
                  </div>

                  <div className="grid grid-cols-2 gap-3 mb-4">
                    <div className="p-3 bg-slate-50 rounded-lg">
                      <p className="text-xs text-slate-500 mb-1">容量分</p>
                      <p className="text-2xl font-bold text-slate-900">{result.market_capacity.capacity_score}</p>
                    </div>
                    <div className="p-3 bg-slate-50 rounded-lg">
                      <p className="text-xs text-slate-500 mb-1">评论门槛</p>
                      <p className="text-lg font-bold text-slate-900">{result.market_capacity.review_barrier?.level || "UNKNOWN"}</p>
                      <p className="text-xs text-slate-400">
                        中位数 {result.market_capacity.review_barrier?.median?.toLocaleString() ?? "-"}
                      </p>
                    </div>
                    <div className="p-3 bg-slate-50 rounded-lg">
                      <p className="text-xs text-slate-500 mb-1">价格带</p>
                      <p className="text-sm font-semibold text-slate-900">
                        ${result.market_capacity.price_band?.min ?? "-"} - ${result.market_capacity.price_band?.max ?? "-"}
                      </p>
                      <p className="text-xs text-slate-400">
                        中位 ${result.market_capacity.price_band?.median ?? "-"}
                      </p>
                    </div>
                    <div className="p-3 bg-slate-50 rounded-lg">
                      <p className="text-xs text-slate-500 mb-1">低评论首页比</p>
                      <p className="text-lg font-bold text-slate-900">
                        {(((result.market_capacity.market_structure?.low_review_ratio || 0) * 100)).toFixed(0)}%
                      </p>
                    </div>
                  </div>

                  <div className="flex flex-wrap gap-1.5 mb-4">
                    {(result.market_capacity.reason_codes || []).map((code) => (
                      <Tag key={code} color="slate" size="sm">{code}</Tag>
                    ))}
                  </div>

                  <div className="space-y-2">
                    <p className="text-xs font-semibold text-slate-500">下一步动作</p>
                    {(result.market_capacity.next_actions || []).map((action) => (
                      <div key={action} className="flex items-start gap-2 text-sm text-slate-600">
                        <ArrowRight size={14} className="text-primary mt-0.5 shrink-0" />
                        <span>{action}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {result.reverse_keywords && (
                <div className="lg:col-span-3 bg-white rounded-xl border border-slate-200 p-6">
                  <div className="flex items-start justify-between gap-3 mb-4">
                    <div>
                      <h2 className="text-lg font-bold text-slate-900">竞品关键词反查</h2>
                      <p className="text-xs text-slate-500 mt-1">{result.reverse_keywords.summary}</p>
                    </div>
                    <Tag color={result.reverse_keywords.status === "present" ? "success" : "slate"} size="sm">
                      {result.reverse_keywords.data_source === "real_traffic"
                        ? "真实流量词"
                        : result.reverse_keywords.status === "present" ? "Listing 推断" : "待导入"}
                    </Tag>
                  </div>

                  {result.reverse_keywords.items.length > 0 ? (
                    <div className="overflow-x-auto">
                      <table className="w-full text-sm">
                        <thead>
                          <tr className="border-b border-slate-200">
                            <th className="text-left py-2 pr-3 text-slate-500 font-medium">关键词</th>
                            <th className="text-right py-2 px-3 text-slate-500 font-medium">搜索量</th>
                            <th className="text-right py-2 px-3 text-slate-500 font-medium">点击/转化</th>
                            <th className="text-right py-2 px-3 text-slate-500 font-medium">分数</th>
                            <th className="text-right py-2 px-3 text-slate-500 font-medium">覆盖竞品</th>
                            <th className="text-left py-2 px-3 text-slate-500 font-medium">意图</th>
                            <th className="text-left py-2 pl-3 text-slate-500 font-medium">证据</th>
                          </tr>
                        </thead>
                        <tbody>
                          {result.reverse_keywords.items.slice(0, 10).map((item) => (
                            <tr key={item.keyword} className="border-b border-slate-100 hover:bg-slate-50">
                              <td className="py-2 pr-3 font-medium text-slate-800">
                                <a
                                  href={`https://www.amazon.com/s?k=${encodeURIComponent(item.keyword)}`}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="hover:text-primary"
                                >
                                  {item.keyword}
                                </a>
                              </td>
                              <td className="py-2 px-3 text-right text-slate-700">
                                {item.search_volume != null ? item.search_volume.toLocaleString() : "未知"}
                                {item.search_frequency_rank ? (
                                  <div className="text-[11px] text-slate-400">SFR {item.search_frequency_rank.toLocaleString()}</div>
                                ) : null}
                              </td>
                              <td className="py-2 px-3 text-right text-slate-700">
                                {percentLabel(item.click_share)} / {percentLabel(item.conversion_share)}
                                {item.organic_rank ? (
                                  <div className="text-[11px] text-slate-400">自然 {item.organic_rank}</div>
                                ) : null}
                              </td>
                              <td className="py-2 px-3 text-right text-slate-700">{item.score.toFixed(1)}</td>
                              <td className="py-2 px-3 text-right text-slate-600">{item.competitor_count}</td>
                              <td className="py-2 px-3">
                                <Tag color="primary" size="sm">{intentLabel(item.intent)}</Tag>
                              </td>
                              <td className="py-2 pl-3">
                                <div className="flex flex-wrap gap-1">
                                  {item.reason_codes.slice(0, 2).map((code) => (
                                    <span key={code} className="text-[11px] text-slate-500 bg-slate-100 px-1.5 py-0.5 rounded">
                                      {code}
                                    </span>
                                  ))}
                                </div>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : (
                    <p className="text-sm text-slate-500">{result.reverse_keywords.next_action}</p>
                  )}
                </div>
              )}
            </div>
          )}

          {/* v4 Evaluation (if available) */}
          {result.evaluation && (
            <div className="bg-white rounded-xl border border-slate-200 p-6">
              <h2 className="text-lg font-bold text-slate-900 mb-4 flex items-center gap-2">
                <Target size={20} />
                选品评估 v4
              </h2>

              {/* Risk Gate */}
              <div className="flex items-center gap-3 mb-6 p-4 rounded-lg bg-slate-50">
                <span className={`px-3 py-1 rounded-full text-sm font-bold ${getRiskColor(result.evaluation.risk_gate)}`}>
                  {getRiskLabel(result.evaluation.risk_gate)}
                </span>
                <span className="text-sm text-slate-600">{result.evaluation.risk_gate_reason}</span>
              </div>

              {/* Scores */}
              {result.evaluation.opportunity_score !== null && (
                <div className="grid grid-cols-2 gap-4 mb-6">
                  <div className="text-center p-4 bg-blue-50 rounded-lg">
                    <p className="text-xs text-slate-500 mb-1">机会评分</p>
                    <p className="text-2xl font-bold text-blue-700">{result.evaluation.opportunity_score}</p>
                    <p className="text-xs text-slate-400">需求 + 低评论窗口 + 品牌分散 + 价格空间</p>
                  </div>
                  <div className="text-center p-4 bg-emerald-50 rounded-lg">
                    <p className="text-xs text-slate-500 mb-1">执行评分</p>
                    <p className="text-2xl font-bold text-emerald-700">{result.evaluation.execution_score}</p>
                    <p className="text-xs text-slate-400">毛利安全垫 + 资金 + 供应链 + 广告</p>
                  </div>
                </div>
              )}

              {/* Entry Reasons */}
              {result.evaluation.entry_reasons.length > 0 && (
                <div className="mb-4">
                  <h3 className="text-sm font-semibold text-green-700 mb-2 flex items-center gap-1">
                    <CheckCircle2 size={16} /> 进入理由
                  </h3>
                  <ul className="space-y-1">
                    {result.evaluation.entry_reasons.map((r, i) => (
                      <li key={i} className="text-sm text-slate-600 flex items-start gap-2">
                        <span className="text-green-500 mt-0.5">•</span>
                        {r}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {/* Veto Reasons */}
              {result.evaluation.veto_reasons.length > 0 && (
                <div className="mb-4">
                  <h3 className="text-sm font-semibold text-red-700 mb-2 flex items-center gap-1">
                    <AlertCircle size={16} /> 否决理由
                  </h3>
                  <ul className="space-y-2">
                    {result.evaluation.veto_reasons.map((v, i) => (
                      <li key={i} className="flex items-center gap-2">
                        <span className={`px-1.5 py-0.5 rounded text-xs font-medium ${getPriorityColor(v.level)}`}>
                          {v.level}
                        </span>
                        <span className="text-sm text-slate-600">{v.reason}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {/* Must-Fill Data */}
              {result.evaluation.must_fill_data.length > 0 && (
                <div className="mb-4">
                  <h3 className="text-sm font-semibold text-orange-700 mb-2 flex items-center gap-1">
                    <AlertCircle size={16} /> 必须补数项
                  </h3>
                  <div className="space-y-2">
                    {result.evaluation.must_fill_data.map((m, i) => (
                      <div key={i} className="flex items-start gap-2 p-2 bg-orange-50 rounded-lg">
                        <span className={`px-1.5 py-0.5 rounded text-xs font-medium shrink-0 mt-0.5 ${getPriorityColor(m.priority)}`}>
                          {m.priority}
                        </span>
                        <div>
                          <p className="text-sm font-medium text-slate-700">{m.field}</p>
                          <p className="text-xs text-slate-500">{m.detail}</p>
                          <p className="text-xs text-blue-600 mt-0.5">{m.how_to_get}</p>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Next Actions */}
              {result.evaluation.next_verification_actions.length > 0 && (
                <div>
                  <h3 className="text-sm font-semibold text-blue-700 mb-2 flex items-center gap-1">
                    <ArrowRight size={16} /> 下一步验证动作
                  </h3>
                  <div className="space-y-2">
                    {result.evaluation.next_verification_actions.map((a, i) => (
                      <div key={i} className="flex items-start gap-2 p-2 bg-blue-50 rounded-lg">
                        <span className={`px-1.5 py-0.5 rounded text-xs font-medium shrink-0 mt-0.5 ${getPriorityColor(a.priority)}`}>
                          {a.priority}
                        </span>
                        <div className="flex-1">
                          <p className="text-sm font-medium text-slate-700">{a.action}</p>
                          <p className="text-xs text-slate-500">{a.detail}</p>
                          <div className="flex gap-3 mt-1 text-xs text-slate-400">
                            <span>成本: {a.cost}</span>
                            <span>时间: {a.timeline}</span>
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Parsed Competitors */}
          <div className="bg-white rounded-xl border border-slate-200 p-6">
            <div className="flex items-center justify-between mb-4">
              <h2 className="text-lg font-bold text-slate-900">已解析竞品 ({result.import_count ?? result.parsed_competitors?.length ?? 0})</h2>
              {(result.warnings || []).length > 0 && (
                <span className="text-xs text-orange-600 flex items-center gap-1">
                  <AlertCircle size={14} />
                  {(result.warnings || []).length} 条警告
                </span>
              )}
            </div>

            {(result.warnings || []).length > 0 && (
              <div className="mb-4 p-3 bg-orange-50 rounded-lg space-y-1">
                {(result.warnings || []).map((w, i) => (
                  <p key={i} className="text-xs text-orange-700">{w}</p>
                ))}
              </div>
            )}

            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-slate-200">
                    <th className="text-left py-2 px-3 text-slate-500 font-medium">ASIN</th>
                    <th className="text-left py-2 px-3 text-slate-500 font-medium">标题</th>
                    <th className="text-left py-2 px-3 text-slate-500 font-medium">品牌</th>
                    <th className="text-right py-2 px-3 text-slate-500 font-medium">价格</th>
                    <th className="text-right py-2 px-3 text-slate-500 font-medium">评论</th>
                    <th className="text-right py-2 px-3 text-slate-500 font-medium">评分</th>
                    <th className="text-center py-2 px-3 text-slate-500 font-medium">Amazon 自营</th>
                  </tr>
                </thead>
                <tbody>
                  {result.parsed_competitors.map((c) => (
                    <tr key={c.asin} className="border-b border-slate-100 hover:bg-slate-50">
                      <td className="py-2 px-3 text-slate-500 font-mono text-xs">{c.asin}</td>
                      <td className="py-2 px-3 text-slate-700 max-w-[200px] truncate">{c.title}</td>
                      <td className="py-2 px-3 text-slate-600">{c.brand}</td>
                      <td className="py-2 px-3 text-right text-slate-700">${c.price.toFixed(2)}</td>
                      <td className="py-2 px-3 text-right text-slate-600">{c.review_count.toLocaleString()}</td>
                      <td className="py-2 px-3 text-right text-slate-700">{c.rating.toFixed(1)}</td>
                      <td className="py-2 px-3 text-center">
                        {c.is_amazon_brand ? (
                          <span className="text-xs text-orange-600 font-medium">是</span>
                        ) : (
                          <span className="text-xs text-slate-400">否</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
