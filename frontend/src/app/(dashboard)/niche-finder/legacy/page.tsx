"use client";

import Link from "next/link";
import React, { useState, useCallback, useEffect, useRef } from "react";
import OpportunityToolContext from "@/components/research/OpportunityToolContext";
import { apiFetch as fetch } from "@/lib/api";
import { useSearchParams } from "next/navigation";
import {
  Compass, TrendingUp, Target, DollarSign, BarChart3, AlertCircle, AlertTriangle, Shield,
  X, Search, ArrowUp, ArrowDown, ExternalLink, Zap, Brain, Minus, ChevronRight,
  Clipboard, Loader2, CheckCircle2,
} from "lucide-react";
import Tag from "@/components/ui/Tag";
import ProgressBar from "@/components/ui/ProgressBar";
import LoadingState, { EmptyState } from "@/components/ui/LoadingState";
import DataSourceBadge from "@/components/ui/DataSourceBadge";
import ResearchSave from "@/components/research/ResearchSave";
import { CategoryMatrixView } from "@/components/product/CategoryMatrix";
import { CategoryProfileCard } from "@/components/product/CategoryProfileCard";
import {
  CategoryContext,
  CategoryOption,
  SelectionDimension,
  FALLBACK_CATEGORY_OPTIONS,
  FALLBACK_SELECTION_DIMENSIONS,
  CATEGORY_LABELS,
  categoryOptionLabel,
  categoryPathLabel,
  selectionTagLabel,
} from "@/lib/amazonCategories";

// ─── Types ───────────────────────────────────────────────

interface NicheItem {
  keyword: string; category: string; search_volume: number; avg_price: number;
  competition: string; margin: number; growth: number; opportunity_score: number;
  seasonality: string; trend: string; niche_level: string;
  data_source?: string; confidence?: number; evidence?: string[]; missing_data?: string[];
  category_context?: CategoryContext;
  selection_tags?: string[];
  final_opportunity?: FinalOpportunity;
}

interface FinalOpportunity {
  decision: string; opportunity_score: number; confidence: number;
  summary: string; reason_codes: string[]; blocking_risks: string[];
  data_completeness?: { score: number; missing: string[]; missing_reasons?: string[] };
  evidence_confidence?: number;
  explanation?: {
    headline: string; primary_reasons: string[]; blocking_reasons: string[];
    missing_data: Array<{ key: string; label: string; reason: string; source: string; status: string }>;
    next_actions: string[]; confidence_warning?: string | null;
  };
}

interface NicheDetail {
  keyword: string; category: string; niche_level: string;
  scores: { demand_score: number; competition_score: number; profit_score: number; trend_score: number; execution_score: number; overall_score: number };
  analysis: { market_size: string; growth_rate: string; competitor_count: number; avg_price: number; avg_margin: string; seasonality: string; entry_difficulty: string; niche_level: string; evidence?: string[] };
  recommendation: string;
  trends?: { source: string; points: { date: string; value: number }[]; avg_value: number; trend_direction: string; analysis?: { headline?: string; actions?: string[]; risk_notes?: string[] }; ai_meta?: { source?: string; confidence?: number; warnings?: string[] } };
  top_products: { asin: string; title: string; price: number; rating: number; reviews: number; url: string; rank: number }[];
  data_source?: string; confidence?: number; evidence?: string[]; missing_data?: string[]; final_opportunity?: FinalOpportunity;
  category_context?: CategoryContext;
  selection_tags?: string[];
  evidence_layers?: Record<string, EvidenceLayer>;
  evidence_quality?: EvidenceQuality;
  product_directions?: ProductDirection[];
  validation_plan?: ValidationPlan;
  validation_plan_meta?: { source?: string; model?: string | null; confidence?: number; warnings?: string[]; cache_hit?: boolean };
  category_validation_checks?: CategoryValidationCheck[];
  competitor_category_analysis?: CompetitorCategoryAnalysis;
}

interface EvidenceLayer {
  key: string; status: string; source: string; confidence: number; summary: string;
  metrics?: Record<string, unknown>;
}

interface EvidenceQuality {
  coverage_score: number;
  real_dimensions: string[];
  estimated_dimensions: string[];
  missing_dimensions: string[];
  summary: string;
  evidence_confidence: number;
  decision_caps?: string[];
  score_inputs?: Array<{
    key: string;
    label: string;
    status: string;
    source: string;
    confidence: number;
    value?: unknown;
    missing_reason?: string | null;
  }>;
  data_completeness?: { score?: number; present?: number; total?: number; missing?: string[] };
}

interface ProductDirection {
  name: string;
  keyword: string;
  target_price: number;
  estimated_purchase_rmb?: number | null;
  profit_margin_pct?: number | null;
  positioning: string;
  angle?: string;
  target_customer?: string;
  differentiation?: string[];
  differentiation_hooks?: string[];
  product_spec_hypothesis?: string[];
  avoid_shapes_or_claims?: string[];
  evidence?: string[];
  evidence_strength?: number;
  confidence?: number;
  source_mix?: Record<string, string>;
  validation_actions?: string[];
  pass_criteria?: string[];
  recommendation: string;
}

interface ValidationPlan {
  headline: string;
  priority: string;
  steps: Array<{ name: string; goal: string; how_to_do: string; pass_criteria: string; fail_action: string }>;
  stop_conditions?: string[];
  data_confidence?: string;
}

interface CategoryValidationCheck {
  check_id: string;
  action: string;
  detail: string;
  priority: string;
  pass_criteria: string;
  fail_action: string;
}

interface CompetitorCategoryAnalysis {
  category_distribution: Array<{ path: string; count: number; percentage: number; of_all_competitors?: number }>;
  top_category?: string | null;
  top_category_pct?: number;
  mismatch_detected?: boolean;
  category_paths_found?: boolean;
  selected_category_path?: string | null;
  selected_matches_top_category?: boolean | null;
  summary?: string;
}

interface BatchScreenResult {
  source?: string;
  confidence?: number;
  warnings?: string[];
  data: {
    summary: string;
    items: Array<{ keyword: string; recommendation: string; priority_rank: number; reason: string; next_action: string; missing_data?: string[] }>;
    data_confidence?: string;
  };
}

interface DiscoverResponse {
  niches: NicheItem[];
  total: number;
  stats: { total_candidates: number; filtered_count: number; blue_ocean: number; red_ocean: number; avg_opportunity: number; avg_growth: number; avg_confidence?: number; mode?: string; warnings?: string[] };
  filters: { price_range: string; max_competition: string; sort_by: string; selection_tag?: string };
  meta?: { mode?: string; confidence?: number; warnings?: string[] };
}

const COMPETITION_OPTIONS = [
  { value: "", label: "不限" }, { value: "low", label: "低" }, { value: "medium", label: "中" }, { value: "high", label: "高" },
];
const SORT_OPTIONS = [
  { value: "opportunity", label: "机会评分" }, { value: "demand", label: "搜索量" }, { value: "growth", label: "增长率" }, { value: "margin", label: "利润率" },
];
const NICHE_LEVELS = [
  { value: "", label: "全部" }, { value: "蓝海", label: "蓝海" }, { value: "红海", label: "红海" },
];
const SCORE_BAR_CONFIG: { key: keyof NicheDetail["scores"]; label: string; color: string }[] = [
  { key: "demand_score", label: "市场需求", color: "bg-blue-500" },
  { key: "competition_score", label: "竞争强度", color: "bg-orange-500" },
  { key: "profit_score", label: "利润空间", color: "bg-green-500" },
  { key: "trend_score", label: "趋势增长", color: "bg-purple-500" },
  { key: "execution_score", label: "执行力", color: "bg-amber-500" },
  { key: "overall_score", label: "综合评分", color: "bg-primary" },
];
const COMPETITOR_CSV_TEMPLATE = "asin,title,brand,price,review_count,rating,bsr_rank,is_amazon_brand,category_path,browse_node,subcategory\nB0EXAMPLE1,Slow Feeder Dog Bowl,Brand A,18.99,1200,4.5,1200,false,Pet Supplies > Dogs > Feeding Supplies,,Dog Feeding Supplies\nB0EXAMPLE2,Non Slip Pet Bowl,Brand B,22.99,430,4.3,2400,false,Pet Supplies > Dogs > Feeding Supplies,,Dog Feeding Supplies\nB0EXAMPLE3,Amazon Basics Pet Bowl,Amazon Basics,14.99,5200,4.6,800,true,Pet Supplies > Dogs > Feeding Supplies,,Dog Feeding Supplies\n";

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
function decisionColor(decision?: string): "success" | "warning" | "danger" | "slate" {
  if (decision === "STRONG_BUY" || decision === "BUY") return "success";
  if (decision === "REJECT") return "danger";
  if (decision === "WATCH") return "warning";
  return "slate";
}
function evidenceColor(status?: string): "success" | "warning" | "danger" | "slate" {
  if (status === "present") return "success";
  if (status === "estimated") return "warning";
  if (status === "missing") return "danger";
  return "slate";
}
function evidenceLabel(status?: string) {
  if (status === "present") return "已验证";
  if (status === "estimated") return "估算";
  if (status === "missing") return "缺失";
  return status || "未知";
}
function evidenceTitle(key: string) {
  return ({ demand: "需求", competition: "竞争", profit: "利润", supply_chain: "供应链", risk: "风险" } as Record<string, string>)[key] || key;
}
function evidenceDimensionList(items: string[] = []) {
  return items.map(evidenceTitle).join("、") || "无";
}
function batchRecommendationColor(value?: string): "success" | "warning" | "danger" | "slate" {
  if (value === "PRIORITIZE" || value === "TEST") return "success";
  if (value === "REJECT") return "danger";
  if (value === "WATCH") return "warning";
  return "slate";
}

function matrixParentCategory(detail: NicheDetail, options: CategoryOption[]) {
  const currentId = detail.category_context?.amazon_category_id || detail.category;
  const option = options.find(item => item.id === currentId);
  if (option?.parent_id) return option.parent_id;
  if (option?.level === 1) return option.id;
  const pathHead = detail.category_context?.amazon_category_path?.[0];
  const parentByPath = options.find(item => item.level === 1 && item.label === pathHead);
  return parentByPath?.id || currentId || "home_kitchen";
}

export default function NicheFinderPage() {
  const searchParams = useSearchParams();
  const [seed, setSeed] = useState("");
  const [category, setCategory] = useState("");
  const [minPrice, setMinPrice] = useState(0);
  const [maxPrice, setMaxPrice] = useState(100);
  const [maxCompetition, setMaxCompetition] = useState("");
  const [sortBy, setSortBy] = useState("opportunity");
  const [nicheLevel, setNicheLevel] = useState("");
  const [selectionTag, setSelectionTag] = useState("");
  const [categoryOptions, setCategoryOptions] = useState<CategoryOption[]>(FALLBACK_CATEGORY_OPTIONS);
  const [selectionDimensions, setSelectionDimensions] = useState<SelectionDimension[]>(FALLBACK_SELECTION_DIMENSIONS);
  const [niches, setNiches] = useState<NicheItem[]>([]);
  const [stats, setStats] = useState<DiscoverResponse["stats"] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [searched, setSearched] = useState(false);
  const [selectedKeyword, setSelectedKeyword] = useState<string | null>(null);
  const [detail, setDetail] = useState<NicheDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [dataSource, setDataSource] = useState<"real" | "ai" | "mock" | "mixed">("mock");
  const [meta, setMeta] = useState<DiscoverResponse["meta"] | null>(null);
  const [competitorPaste, setCompetitorPaste] = useState("");
  const [competitorCsvFile, setCompetitorCsvFile] = useState<File | null>(null);
  const [competitorImporting, setCompetitorImporting] = useState(false);
  const [competitorImportError, setCompetitorImportError] = useState("");
  const [competitorImportSuccess, setCompetitorImportSuccess] = useState("");
  const [competitorFieldWarnings, setCompetitorFieldWarnings] = useState<string[]>([]);
  const [batchScreen, setBatchScreen] = useState<BatchScreenResult | null>(null);
  const [batchScreenLoading, setBatchScreenLoading] = useState(false);
  const competitorCsvRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const seedFromUrl = searchParams.get("keyword") || searchParams.get("seed");
    if (seedFromUrl) setSeed(seedFromUrl);
  }, [searchParams]);

  useEffect(() => {
    let cancelled = false;
    fetch("/api/v1/niche-finder/categories")
      .then(res => res.json())
      .then(data => {
        if (cancelled || !data.success) return;
        setCategoryOptions(data.data?.categories?.length ? data.data.categories : FALLBACK_CATEGORY_OPTIONS);
        setSelectionDimensions(data.data?.selection_dimensions?.length ? data.data.selection_dimensions : FALLBACK_SELECTION_DIMENSIONS);
      })
      .catch(() => {
        if (!cancelled) {
          setCategoryOptions(FALLBACK_CATEGORY_OPTIONS);
          setSelectionDimensions(FALLBACK_SELECTION_DIMENSIONS);
        }
      });
    return () => { cancelled = true; };
  }, []);

  const handleDiscover = useCallback(async () => {
    setLoading(true); setError(null); setSearched(true); setNiches([]); setStats(null); setMeta(null); setSelectedKeyword(null); setDetail(null); setBatchScreen(null);
    const params = new URLSearchParams();
    if (seed.trim()) params.set("seed", seed.trim());
    if (category) params.set("category", category);
    if (minPrice > 0) params.set("min_price", String(minPrice));
    if (maxPrice < 100) params.set("max_price", String(maxPrice));
    if (maxCompetition) params.set("max_competition", maxCompetition);
    params.set("sort_by", sortBy);
    if (nicheLevel) params.set("niche_level", nicheLevel);
    if (selectionTag) params.set("selection_tag", selectionTag);
    try {
      const res = await fetch(`/api/v1/niche-finder/discover?${params}`);
      const data = await res.json();
      if (data.success) {
        setNiches(data.data.niches || []);
        setStats(data.data.stats || null);
        setMeta(data.data.meta || null);
        setDataSource(data.data.source === "ai" ? "ai" : data.data.source === "real" ? "real" : "mock");
      } else setError(data.message || "查询失败");
    } catch { setError("网络错误"); }
    finally { setLoading(false); }
  }, [seed, category, minPrice, maxPrice, maxCompetition, sortBy, nicheLevel, selectionTag]);

  const handleOpenDetail = useCallback(async (keyword: string, itemCategory?: string) => {
    setSelectedKeyword(keyword); setDetailLoading(true); setDetail(null); setCompetitorPaste(""); setCompetitorCsvFile(null); setCompetitorFieldWarnings([]); setCompetitorImportError(""); setCompetitorImportSuccess("");
    try {
      const params = new URLSearchParams({ keyword });
      if (itemCategory) params.set("category", itemCategory);
      const res = await fetch(`/api/v1/niche-finder/score?${params}`);
      const data = await res.json();
      if (data.success) setDetail(data.data);
    } catch {} finally { setDetailLoading(false); }
  }, []);

  const handleImportCompetitors = useCallback(async () => {
    if (!selectedKeyword || !detail) return;
    setCompetitorImportError("");
    setCompetitorImportSuccess("");
    setCompetitorFieldWarnings([]);
    let competitors: unknown;
    try {
      competitors = JSON.parse(competitorPaste);
    } catch {
      setCompetitorImportError("JSON 格式错误");
      return;
    }
    if (!Array.isArray(competitors) || competitors.length < 3) {
      setCompetitorImportError("至少需要 3 个竞品");
      return;
    }
    setCompetitorImporting(true);
    try {
      const res = await fetch("/api/v1/niche-finder/competition-evidence", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          keyword: selectedKeyword,
          category: detail.category,
          competitors,
          top_n: Math.min(Math.max(competitors.length, 3), 30),
        }),
      });
      const data = await res.json();
      if (data.success) {
        setDetail(data.data.detail);
        setDataSource("mixed");
        setCompetitorImportSuccess(`已导入 ${data.data.competition_evidence?.competitors?.length || competitors.length} 个竞品并重算`);
      } else {
        setCompetitorImportError(data.message || "导入失败");
      }
    } catch {
      setCompetitorImportError("网络错误");
    } finally {
      setCompetitorImporting(false);
    }
  }, [competitorPaste, detail, selectedKeyword]);

  const handleImportCompetitorsCsv = useCallback(async () => {
    if (!selectedKeyword || !detail || !competitorCsvFile) return;
    setCompetitorImportError("");
    setCompetitorImportSuccess("");
    setCompetitorFieldWarnings([]);
    setCompetitorImporting(true);
    try {
      const formData = new FormData();
      formData.append("keyword", selectedKeyword);
      formData.append("category", detail.category);
      formData.append("file", competitorCsvFile);
      formData.append("top_n", "10");
      const res = await fetch("/api/v1/niche-finder/competition-evidence/csv", { method: "POST", body: formData });
      const data = await res.json();
      if (data.success) {
        setDetail(data.data.detail);
        setDataSource("mixed");
        setCompetitorFieldWarnings(data.data.field_warnings || []);
        setCompetitorImportSuccess(`已导入 ${data.data.competition_evidence?.competitors?.length || 0} 个竞品并重算`);
      } else {
        setCompetitorFieldWarnings(data.data?.warnings || []);
        setCompetitorImportError(data.message || "CSV 导入失败");
      }
    } catch {
      setCompetitorImportError("网络错误");
    } finally {
      setCompetitorImporting(false);
    }
  }, [competitorCsvFile, detail, selectedKeyword]);

  const handleBatchScreen = useCallback(async () => {
    if (!niches.length) return;
    setBatchScreenLoading(true);
    setError(null);
    try {
      const res = await fetch("/api/v1/niche-finder/batch-screen", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          candidates: niches,
          context: { seed, category, sort_by: sortBy, max_competition: maxCompetition, selection_tag: selectionTag },
        }),
      });
      const data = await res.json();
      if (data.success) setBatchScreen(data.data);
      else setError(data.message || "批量筛选失败");
    } catch {
      setError("批量筛选失败");
    } finally {
      setBatchScreenLoading(false);
    }
  }, [niches, seed, category, sortBy, maxCompetition, selectionTag]);

  return (
    <div className="max-w-6xl mx-auto">
      <OpportunityToolContext />
      <div className="flex items-center justify-between mb-3">
        <div>
          <h2 className="text-3xl font-bold text-slate-900">旧版批量研究</h2>
          <p className="text-slate-500">此入口可继续查看旧版研究、导入竞品资料，结果可能包含估算或示例。</p>
        </div>
        <div className="flex items-center gap-3"><Link href="/niche-finder" className="text-blue-700 underline">批量机会池</Link>{searched && <DataSourceBadge source={dataSource} />}</div>
      </div>

      {/* Filters */}
      <div className="bg-white rounded-xl border border-slate-200 p-6 mb-6">
        <div className="flex flex-wrap items-end gap-4">
          <div className="flex flex-col gap-1.5 min-w-[220px] flex-1">
            <label className="text-xs font-medium text-slate-500">种子词</label>
            <div className="relative">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" size={16} />
              <input
                value={seed}
                onChange={e => setSeed(e.target.value)}
                onKeyDown={e => e.key === "Enter" && handleDiscover()}
                placeholder="如 pet bowl、camping light"
                className="w-full h-10 pl-9 pr-3 rounded-lg border border-slate-200 bg-white text-sm text-slate-700 focus:outline-none focus:ring-2 focus:ring-primary/20"
              />
            </div>
          </div>
          <div className="flex flex-col gap-1.5">
            <label className="text-xs font-medium text-slate-500">品类</label>
            <select value={category} onChange={e => setCategory(e.target.value)} className="h-10 px-3 rounded-lg border border-slate-200 bg-white text-sm text-slate-700 focus:outline-none focus:ring-2 focus:ring-primary/20 min-w-[260px] max-w-[320px]">
              <option value="">全部类目 / All Categories</option>
              {categoryOptions.map(o => <option key={o.id} value={o.id}>{categoryOptionLabel(o)}</option>)}
            </select>
          </div>
          <div className="flex flex-col gap-1.5">
            <label className="text-xs font-medium text-slate-500">选品维度</label>
            <select value={selectionTag} onChange={e => setSelectionTag(e.target.value)} className="h-10 px-3 rounded-lg border border-slate-200 bg-white text-sm text-slate-700 focus:outline-none focus:ring-2 focus:ring-primary/20 min-w-[170px]">
              <option value="">不限维度</option>
              {selectionDimensions.map(o => <option key={o.id} value={o.id}>{o.label_en}（{o.label}）</option>)}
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
            <Compass size={18} />生成机会池
          </button>
        </div>
      </div>

      {/* Stats */}
      {stats && !loading && (
        <div className="mb-6">
          <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
            <div className="bg-white rounded-xl border border-slate-200 p-3 text-center"><p className="text-xs text-slate-400">发现机会</p><p className="text-xl font-bold text-primary">{stats.filtered_count}</p></div>
            <div className="bg-white rounded-xl border border-slate-200 p-3 text-center"><p className="text-xs text-slate-400">蓝海市场</p><p className="text-xl font-bold text-success">{stats.blue_ocean}</p></div>
            <div className="bg-white rounded-xl border border-slate-200 p-3 text-center"><p className="text-xs text-slate-400">红海市场</p><p className="text-xl font-bold text-danger">{stats.red_ocean}</p></div>
            <div className="bg-white rounded-xl border border-slate-200 p-3 text-center"><p className="text-xs text-slate-400">平均机会</p><p className="text-xl font-bold text-slate-800">{stats.avg_opportunity}</p></div>
            <div className="bg-white rounded-xl border border-slate-200 p-3 text-center"><p className="text-xs text-slate-400">证据可信度</p><p className="text-xl font-bold text-slate-800">{Math.round((stats.avg_confidence ?? 0) * 100)}%</p></div>
          </div>
          {niches.length > 0 && (
            <div className="mt-3 flex justify-end">
              <button
                onClick={handleBatchScreen}
                disabled={batchScreenLoading}
                className="h-9 px-4 rounded-lg bg-primary text-white text-sm font-medium hover:bg-primary-700 disabled:opacity-50 transition inline-flex items-center gap-2"
              >
                {batchScreenLoading ? <Loader2 size={15} className="animate-spin" /> : <Brain size={15} />}
                批量 AI 初筛
              </button>
            </div>
          )}
        </div>
      )}
      {batchScreen?.data && !loading && (
        <div className="bg-white rounded-xl border border-slate-200 p-5 mb-6">
          <div className="flex flex-wrap items-start justify-between gap-3 mb-4">
            <div>
              <h3 className="font-semibold text-slate-900 flex items-center gap-2"><Brain size={18} className="text-primary" />批量初筛结果</h3>
              <p className="text-sm text-slate-600 mt-1">{batchScreen.data.summary}</p>
            </div>
            <Tag color={batchScreen.source === "ai" ? "success" : "warning"}>置信度 {Math.round((batchScreen.confidence ?? 0) * 100)}%</Tag>
          </div>
          <div className="space-y-2">
            {batchScreen.data.items.slice(0, 8).map(item => (
              <button key={`${item.priority_rank}-${item.keyword}`} onClick={() => handleOpenDetail(item.keyword)}
                className="w-full text-left rounded-lg border border-slate-100 bg-slate-50 hover:bg-primary-50 hover:border-primary/20 transition p-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-semibold text-slate-400">#{item.priority_rank}</span>
                  <span className="text-sm font-semibold text-slate-900">{item.keyword}</span>
                  <Tag color={batchRecommendationColor(item.recommendation)} size="sm">{item.recommendation}</Tag>
                </div>
                <div className="text-xs text-slate-500 mt-1">{item.reason}</div>
                <div className="text-xs text-primary mt-1">{item.next_action}</div>
              </button>
            ))}
          </div>
        </div>
      )}
      {searched && !seed.trim() && !loading && (
        <div className="bg-amber-50 border border-amber-200 rounded-xl p-3 text-sm text-amber-700 mb-6">
          当前为示例机会数据。输入种子词后，系统会生成可验证候选，并显示证据、缺失数据和统一机会评分；建议先在市场机会雷达完成关键词探索。
        </div>
      )}
      {meta?.warnings?.length ? (
        <div className="bg-slate-50 border border-slate-200 rounded-xl p-3 text-xs text-slate-500 mb-6">
          {meta.warnings.join(" · ")}
        </div>
      ) : null}

      {loading && <LoadingState text="正在生成机会池..." />}
      {error && <div className="bg-danger-50 border border-danger/20 rounded-xl p-4 text-danger text-sm mb-8">{error}</div>}

      {/* Results Grid */}
      {!loading && niches.length > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4 mb-8">
          {niches.map(niche => (
            <button key={niche.keyword} onClick={() => handleOpenDetail(niche.keyword, niche.category)}
              className={`text-left bg-white rounded-xl border transition-all hover:shadow-md hover:border-primary/30 p-5 group ${selectedKeyword === niche.keyword ? "border-primary ring-2 ring-primary/20" : "border-slate-200"}`}>
              <div className="flex items-start justify-between mb-3">
                <div className="flex-1 min-w-0">
                  <h3 className="font-bold text-slate-900 truncate group-hover:text-primary">{niche.keyword}</h3>
                  <div className="flex items-center gap-2 mt-1">
                    <Tag color="slate" size="sm">{niche.category_context?.amazon_category_label_zh || CATEGORY_LABELS[niche.category] || niche.category}</Tag>
                    <Tag color={compColor(competitionLabel(niche.competition))} size="sm">{competitionLabel(niche.competition)}竞争</Tag>
                    {niche.niche_level === "蓝海" && <Tag color="success" size="sm">蓝海</Tag>}
                    {niche.niche_level === "红海" && <Tag color="danger" size="sm">红海</Tag>}
                    {niche.final_opportunity?.decision && <Tag color={decisionColor(niche.final_opportunity.decision)} size="sm">{niche.final_opportunity.decision}</Tag>}
                  </div>
                  <p className="text-xs text-slate-400 mt-1 truncate">{categoryPathLabel(niche.category_context, niche.category)}</p>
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
              <div className="mb-2 flex items-center justify-between text-xs text-slate-400">
                <span>证据可信度</span>
                <span>{Math.round((niche.confidence ?? niche.final_opportunity?.confidence ?? 0) * 100)}%</span>
              </div>
              {niche.evidence?.length ? (
                <div className="mb-2 text-xs text-slate-500 line-clamp-2">{niche.evidence[0]}</div>
              ) : null}
              {niche.selection_tags?.length ? (
                <div className="mb-2 flex flex-wrap gap-1">
                  {niche.selection_tags.slice(0, 3).map(tag => (
                    <span key={tag} className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-500 text-[11px]">{selectionTagLabel(tag, selectionDimensions)}</span>
                  ))}
                </div>
              ) : null}
              {niche.final_opportunity?.explanation?.confidence_warning && (
                <div className="mb-2 text-xs text-amber-600 line-clamp-2">{niche.final_opportunity.explanation.confidence_warning}</div>
              )}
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
          <p className="text-lg font-medium mb-1">生成高潜力机会池</p>
          <p className="text-sm">设置筛选条件，点击「生成机会池」批量沉淀可验证方向</p>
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
                  <div className="bg-white rounded-xl border border-slate-200 p-5">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div>
                        <h4 className="font-semibold text-slate-900 flex items-center gap-2"><Compass size={18} className="text-primary" />类目画像</h4>
                        <p className="text-sm text-slate-700 mt-1">{categoryPathLabel(detail.category_context, detail.category)}</p>
                      </div>
                      <div className="flex flex-wrap gap-1.5 justify-end">
                        <Tag color="slate" size="sm">风险映射 {detail.category_context?.risk_category || "general"}</Tag>
                        {detail.category_context?.match_type && <Tag color="slate" size="sm">{detail.category_context.match_type}</Tag>}
                      </div>
                    </div>
                    {detail.selection_tags?.length ? (
                      <div className="mt-3 flex flex-wrap gap-1.5">
                        {detail.selection_tags.map(tag => (
                          <span key={tag} className="px-2 py-0.5 rounded bg-primary-50 text-primary border border-primary/10 text-[11px]">
                            {selectionTagLabel(tag, selectionDimensions)}
                          </span>
                        ))}
                      </div>
                    ) : null}
                  </div>
                  <CategoryProfileCard category={detail.category_context?.amazon_category_id || detail.category} />
                  <CategoryMatrixView
                    seed={selectedKeyword}
                    parentCategory={matrixParentCategory(detail, categoryOptions)}
                  />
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
                  {/* Final Opportunity */}
                  {detail.final_opportunity && (
                    <div className="bg-white rounded-xl border border-slate-200 p-5">
                      <div className="flex items-start justify-between gap-3 mb-3">
                        <h4 className="font-semibold text-slate-900 flex items-center gap-2"><Target size={18} className="text-primary" />统一机会评分</h4>
                        <div className="flex flex-wrap gap-2 justify-end">
                          <Tag color={decisionColor(detail.final_opportunity.decision)} size="sm">{detail.final_opportunity.decision}</Tag>
                          <Tag color="slate" size="sm">置信度 {Math.round(detail.final_opportunity.confidence * 100)}%</Tag>
                          {detail.final_opportunity.evidence_confidence != null && (
                            <Tag color={detail.final_opportunity.evidence_confidence >= 0.6 ? "success" : "warning"} size="sm">
                              证据 {Math.round(detail.final_opportunity.evidence_confidence * 100)}%
                            </Tag>
                          )}
                        </div>
                      </div>
                      <p className="text-sm text-slate-700 mb-3">{detail.final_opportunity.explanation?.headline || detail.final_opportunity.summary}</p>
                      {detail.final_opportunity.explanation?.confidence_warning && (
                        <div className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded-lg p-2 mb-3">
                          {detail.final_opportunity.explanation.confidence_warning}
                        </div>
                      )}
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-sm">
                        <div>
                          <div className="text-xs font-medium text-slate-400 mb-2">主要理由</div>
                          <div className="space-y-1.5">
                            {(detail.final_opportunity.explanation?.primary_reasons || detail.final_opportunity.reason_codes || []).slice(0, 4).map((reason, i) => (
                              <div key={i} className="text-slate-600 flex items-start gap-2"><span className="text-primary mt-0.5">•</span><span>{reason}</span></div>
                            ))}
                          </div>
                        </div>
                        <div>
                          <div className="text-xs font-medium text-slate-400 mb-2">下一步动作</div>
                          <div className="space-y-1.5">
                            {(detail.final_opportunity.explanation?.next_actions || []).slice(0, 4).map((action, i) => (
                              <div key={i} className="text-slate-600 flex items-start gap-2"><span className="text-amber-500 mt-0.5">•</span><span>{action}</span></div>
                            ))}
                          </div>
                        </div>
                      </div>
                    </div>
                  )}
                  {detail.evidence_quality && (
                    <div className="bg-white rounded-xl border border-slate-200 p-5">
                      <div className="flex flex-wrap items-start justify-between gap-3 mb-4">
                        <div>
                          <h4 className="font-semibold text-slate-900 flex items-center gap-2"><Shield size={18} className="text-primary" />评分证据质量</h4>
                          <p className="text-sm text-slate-600 mt-1">{detail.evidence_quality.summary}</p>
                        </div>
                        <div className="flex flex-wrap gap-2">
                          <Tag color={detail.evidence_quality.coverage_score >= 0.6 ? "success" : detail.evidence_quality.coverage_score >= 0.4 ? "warning" : "danger"} size="sm">
                            真实覆盖 {Math.round(detail.evidence_quality.coverage_score * 100)}%
                          </Tag>
                          <Tag color="slate" size="sm">证据 {Math.round((detail.evidence_quality.evidence_confidence || 0) * 100)}%</Tag>
                        </div>
                      </div>
                      <div className="grid grid-cols-1 md:grid-cols-3 gap-3 mb-4">
                        <div className="rounded-lg bg-success-50 border border-success/15 p-3">
                          <p className="text-xs text-success mb-1">真实参与评分</p>
                          <p className="text-sm font-semibold text-slate-900">{evidenceDimensionList(detail.evidence_quality.real_dimensions)}</p>
                        </div>
                        <div className="rounded-lg bg-warning-50 border border-warning/15 p-3">
                          <p className="text-xs text-warning mb-1">仍为估算</p>
                          <p className="text-sm font-semibold text-slate-900">{evidenceDimensionList(detail.evidence_quality.estimated_dimensions)}</p>
                        </div>
                        <div className="rounded-lg bg-danger-50 border border-danger/15 p-3">
                          <p className="text-xs text-danger mb-1">缺失维度</p>
                          <p className="text-sm font-semibold text-slate-900">{evidenceDimensionList(detail.evidence_quality.missing_dimensions)}</p>
                        </div>
                      </div>
                      {detail.evidence_quality.score_inputs?.length ? (
                        <div className="space-y-2">
                          {detail.evidence_quality.score_inputs.slice(0, 7).map((input) => (
                            <div key={input.key} className="rounded-lg bg-slate-50 border border-slate-100 p-3">
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <div>
                                  <p className="text-sm font-semibold text-slate-800">{input.label}</p>
                                  <p className="text-xs text-slate-400">{input.source}</p>
                                </div>
                                <div className="flex items-center gap-1.5">
                                  <Tag color={input.status === "present" || input.status === "available" ? "success" : input.status === "missing" || input.status === "unknown" ? "danger" : "warning"} size="sm">
                                    {input.status}
                                  </Tag>
                                  <Tag color="slate" size="sm">{Math.round((input.confidence || 0) * 100)}%</Tag>
                                </div>
                              </div>
                              {input.missing_reason && <p className="text-xs text-amber-700 mt-2">{input.missing_reason}</p>}
                            </div>
                          ))}
                        </div>
                      ) : null}
                      {detail.evidence_quality.decision_caps?.length ? (
                        <div className="mt-3 flex flex-wrap gap-1">
                          {detail.evidence_quality.decision_caps.map((item) => <Tag key={item} color="warning" size="sm">{item}</Tag>)}
                        </div>
                      ) : null}
                    </div>
                  )}
                  {detail.product_directions?.length ? (
                    <div className="bg-white rounded-xl border border-slate-200 p-5">
                      <h4 className="font-semibold text-slate-900 flex items-center gap-2 mb-4"><Target size={18} className="text-primary" />证据融合产品方向</h4>
                      <div className="space-y-3">
                        {detail.product_directions.slice(0, 4).map((direction) => (
                          <div key={`${direction.name}-${direction.keyword}`} className="rounded-lg border border-slate-100 bg-slate-50 p-4">
                            <div className="flex flex-wrap items-start justify-between gap-3 mb-2">
                              <div>
                                <div className="text-sm font-semibold text-slate-900">{direction.name}</div>
                                <div className="text-xs text-primary mt-1">{direction.angle || direction.keyword}</div>
                              </div>
                              <div className="flex flex-wrap gap-1.5">
                                <Tag color={direction.recommendation === "TEST_SAMPLE" ? "success" : direction.recommendation === "NEEDS_DATA" ? "danger" : "warning"} size="sm">
                                  {direction.recommendation === "TEST_SAMPLE" ? "建议验证" : direction.recommendation === "NEEDS_DATA" ? "待补资料" : "观察"}
                                </Tag>
                                <Tag color={(direction.evidence_strength || 0) >= 70 ? "success" : (direction.evidence_strength || 0) >= 50 ? "warning" : "slate"} size="sm">
                                  证据 {direction.evidence_strength ?? 0}
                                </Tag>
                              </div>
                            </div>
                            <p className="text-xs text-slate-600 leading-relaxed">{direction.positioning}</p>
                            <div className="mt-3"><ResearchSave entrypoint="niche_finder" keyword={direction.keyword || detail.keyword} directionId={JSON.stringify([direction.keyword || detail.keyword,direction.name.replace(/\s*方向\s*\d+$/u,""),direction.angle || ""])} title={direction.name} category={detail.category} summary={direction.positioning || "待核验的产品方向"} assumptions={direction.product_spec_hypothesis || []} /></div>
                            <div className="mt-3 grid grid-cols-2 md:grid-cols-4 gap-2 text-xs">
                              <div className="rounded bg-white p-2"><span className="text-slate-400">目标价</span><p className="font-semibold text-slate-800">${direction.target_price}</p></div>
                              <div className="rounded bg-white p-2"><span className="text-slate-400">采购</span><p className="font-semibold text-slate-800">¥{direction.estimated_purchase_rmb ?? "—"}</p></div>
                              <div className="rounded bg-white p-2"><span className="text-slate-400">利润</span><p className="font-semibold text-slate-800">{direction.profit_margin_pct ?? "—"}%</p></div>
                              <div className="rounded bg-white p-2"><span className="text-slate-400">置信</span><p className="font-semibold text-slate-800">{Math.round((direction.confidence || 0) * 100)}%</p></div>
                            </div>
                            {(direction.differentiation_hooks || direction.differentiation || []).length > 0 && (
                              <div className="mt-3 flex flex-wrap gap-1.5">
                                {(direction.differentiation_hooks || direction.differentiation || []).slice(0, 4).map((item) => (
                                  <span key={item} className="px-2 py-0.5 rounded bg-primary-50 text-primary border border-primary/10 text-[11px]">{item}</span>
                                ))}
                              </div>
                            )}
                            {(direction.product_spec_hypothesis || []).length > 0 && (
                              <div className="mt-3 text-xs text-slate-600">
                                <span className="text-slate-400">规格假设: </span>{(direction.product_spec_hypothesis || [])[0]}
                              </div>
                            )}
                            {(direction.validation_actions || []).length > 0 && (
                              <div className="mt-2 text-xs text-slate-600">
                                <span className="text-slate-400">下一步: </span>{(direction.validation_actions || [])[0]}
                              </div>
                            )}
                          </div>
                        ))}
                      </div>
                    </div>
                  ) : null}
                  {/* Validation Plan */}
                  {detail.validation_plan && (
                    <div className="bg-white rounded-xl border border-slate-200 p-5">
                      <div className="flex flex-wrap items-start justify-between gap-3 mb-3">
                        <div>
                          <h4 className="font-semibold text-slate-900 flex items-center gap-2"><Brain size={18} className="text-primary" />AI 验证计划</h4>
                          <p className="text-sm text-slate-700 mt-1">{detail.validation_plan.headline}</p>
                        </div>
                        <div className="flex flex-wrap gap-2">
                          <Tag color="primary" size="sm">{detail.validation_plan.data_confidence || "中"}置信</Tag>
                          {detail.validation_plan_meta && <Tag color={detail.validation_plan_meta.source === "ai" ? "success" : "warning"} size="sm">{detail.validation_plan_meta.source || "fallback"}</Tag>}
                        </div>
                      </div>
                      <div className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded-lg p-2 mb-4">
                        优先级: {detail.validation_plan.priority}
                      </div>
                      <div className="space-y-3">
                        {detail.validation_plan.steps.slice(0, 6).map((step, i) => (
                          <div key={`${step.name}-${i}`} className="rounded-lg border border-slate-100 bg-slate-50 p-3">
                            <div className="flex items-center gap-2 mb-1">
                              <span className="w-5 h-5 rounded-full bg-primary/10 text-primary text-xs font-bold flex items-center justify-center">{i + 1}</span>
                              <div className="text-sm font-semibold text-slate-800">{step.name}</div>
                            </div>
                            <div className="grid grid-cols-1 md:grid-cols-2 gap-2 text-xs text-slate-600 mt-2">
                              <div><span className="text-slate-400">目标: </span>{step.goal}</div>
                              <div><span className="text-slate-400">操作: </span>{step.how_to_do}</div>
                              <div><span className="text-slate-400">通过: </span>{step.pass_criteria}</div>
                              <div><span className="text-slate-400">失败: </span>{step.fail_action}</div>
                            </div>
                          </div>
                        ))}
                      </div>
                      {detail.validation_plan.stop_conditions?.length ? (
                        <div className="mt-4 pt-3 border-t border-slate-100">
                          <div className="text-xs font-medium text-slate-400 mb-2">停止条件</div>
                          <div className="flex flex-wrap gap-1.5">
                            {detail.validation_plan.stop_conditions.slice(0, 5).map((item, i) => <Tag key={i} color="danger" size="sm">{item}</Tag>)}
                          </div>
                        </div>
                      ) : null}
                    </div>
                  )}
                  {/* Category Validation Checklist */}
                  {detail.category_validation_checks && detail.category_validation_checks.length > 0 && (
                    <div className="bg-white rounded-xl border border-amber-200 p-5 bg-amber-50/50">
                      <h4 className="font-semibold text-slate-900 mb-3 flex items-center gap-2">
                        <AlertTriangle size={18} className="text-amber-500" />类目默认验证清单
                      </h4>
                      <div className="space-y-2">
                        {detail.category_validation_checks.filter((c) => c.priority === 'BLOCKING').map((check) => (
                          <div key={check.check_id} className="border border-red-200 bg-red-50 rounded-lg p-2.5">
                            <div className="flex items-start gap-2">
                              <X className="w-4 h-4 text-red-500 mt-0.5 flex-shrink-0" />
                              <div>
                                <p className="text-sm font-medium text-red-800">{check.action}</p>
                                <p className="text-xs text-red-600 mt-0.5">{check.detail}</p>
                                <div className="flex gap-3 mt-1.5 text-[11px]">
                                  <span className="text-green-700">✅ {check.pass_criteria}</span>
                                  <span className="text-red-500">❌ {check.fail_action}</span>
                                </div>
                              </div>
                            </div>
                          </div>
                        ))}
                        {detail.category_validation_checks.filter((c) => c.priority === 'HIGH').slice(0, 3).map((check) => (
                          <div key={check.check_id} className="border border-orange-200 bg-orange-50 rounded-lg p-2">
                            <div className="flex items-start gap-2">
                              <AlertTriangle className="w-3.5 h-3.5 text-orange-500 mt-0.5 flex-shrink-0" />
                              <div>
                                <p className="text-xs font-medium text-orange-800">{check.action}</p>
                                <p className="text-[11px] text-orange-600 mt-0.5">{check.detail}</p>
                              </div>
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                  {/* Evidence Layers */}
                  {detail.evidence_layers && (
                    <div className="bg-white rounded-xl border border-slate-200 p-5">
                      <h4 className="font-semibold text-slate-900 mb-4 flex items-center gap-2"><Shield size={18} className="text-primary" />证据层状态</h4>
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                        {Object.entries(detail.evidence_layers).map(([key, layer]) => (
                          <div key={key} className="rounded-lg border border-slate-100 bg-slate-50 p-3">
                            <div className="flex items-start justify-between gap-2 mb-2">
                              <div>
                                <div className="text-sm font-semibold text-slate-800">{evidenceTitle(key)}</div>
                                <div className="text-xs text-slate-400 truncate max-w-[220px]">{layer.source}</div>
                              </div>
                              <div className="flex gap-1.5 shrink-0">
                                <Tag color={evidenceColor(layer.status)} size="sm">{evidenceLabel(layer.status)}</Tag>
                                <Tag color="slate" size="sm">{Math.round((layer.confidence || 0) * 100)}%</Tag>
                              </div>
                            </div>
                            <p className="text-xs text-slate-600 leading-relaxed">{layer.summary}</p>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                  {/* Competitor Import */}
                  <div className="bg-white rounded-xl border border-slate-200 p-5">
                    <div className="flex items-center justify-between gap-3 mb-3">
                      <h4 className="font-semibold text-slate-900 flex items-center gap-2"><Clipboard size={18} className="text-primary" />真实竞品数据</h4>
                      {detail.evidence_layers?.competition?.status === "present" && (
                        <Tag color="success" size="sm">竞争层已验证</Tag>
                      )}
                    </div>
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-3 mb-3">
                      <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                        <div className="flex items-center justify-between gap-2 mb-2">
                          <div className="text-sm font-medium text-slate-700">CSV 上传</div>
                          <a
                            href={`data:text/csv;charset=utf-8,${encodeURIComponent(COMPETITOR_CSV_TEMPLATE)}`}
                            download="competitor-template.csv"
                            className="text-xs text-primary hover:underline"
                          >
                            下载模板
                          </a>
                        </div>
                        <input
                          ref={competitorCsvRef}
                          type="file"
                          accept=".csv,text/csv"
                          className="hidden"
                          onChange={e => setCompetitorCsvFile(e.target.files?.[0] || null)}
                        />
                        <button
                          onClick={() => competitorCsvRef.current?.click()}
                          className="w-full h-9 rounded-lg border border-slate-200 bg-white text-xs text-slate-600 hover:border-primary/40 transition"
                        >
                          {competitorCsvFile ? competitorCsvFile.name : "选择 CSV 文件"}
                        </button>
                        <button
                          onClick={handleImportCompetitorsCsv}
                          disabled={competitorImporting || !competitorCsvFile}
                          className="mt-2 h-9 w-full rounded-lg bg-primary text-white text-sm font-medium hover:bg-primary-700 disabled:opacity-50 transition inline-flex items-center justify-center gap-2"
                        >
                          {competitorImporting ? <Loader2 size={15} className="animate-spin" /> : <BarChart3 size={15} />}
                          上传 CSV 并重算
                        </button>
                      </div>
                      <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                        <div className="text-sm font-medium text-slate-700 mb-2">字段要求</div>
                        <div className="text-xs text-slate-500 leading-relaxed">
                          必填列: asin, title, brand, price, review_count, rating。可选列: bsr_rank, is_amazon_brand, seller_name, category_path, browse_node, subcategory。
                        </div>
                        {competitorFieldWarnings.length > 0 && (
                          <div className="mt-2 space-y-1">
                            {competitorFieldWarnings.slice(0, 4).map((item, i) => (
                              <div key={i} className="text-xs text-amber-600 flex items-start gap-1"><AlertCircle size={12} className="mt-0.5 shrink-0" />{item}</div>
                            ))}
                          </div>
                        )}
                      </div>
                    </div>
                    <textarea
                      value={competitorPaste}
                      onChange={e => setCompetitorPaste(e.target.value)}
                      rows={5}
                      placeholder='[{"asin":"B0XXX","title":"Product A","brand":"Brand A","price":29.99,"rating":4.5,"review_count":1200,"bsr_rank":1500,"is_amazon_brand":false}]'
                      className="w-full px-3 py-2 rounded-lg border border-slate-200 bg-white text-xs font-mono text-slate-700 focus:outline-none focus:ring-2 focus:ring-primary/20 resize-y"
                    />
                    {competitorImportError && (
                      <div className="mt-2 text-xs text-red-600 flex items-center gap-1"><AlertCircle size={13} />{competitorImportError}</div>
                    )}
                    {competitorImportSuccess && (
                      <div className="mt-2 text-xs text-green-600 flex items-center gap-1"><CheckCircle2 size={13} />{competitorImportSuccess}</div>
                    )}
                    <button
                      onClick={handleImportCompetitors}
                      disabled={competitorImporting || !competitorPaste.trim()}
                      className="mt-3 h-9 px-4 rounded-lg bg-primary text-white text-sm font-medium hover:bg-primary-700 disabled:opacity-50 transition inline-flex items-center gap-2"
                    >
                      {competitorImporting ? <Loader2 size={15} className="animate-spin" /> : <BarChart3 size={15} />}
                      导入并重算
                    </button>
                    {detail.competitor_category_analysis && (
                      <div className="mt-4 rounded-lg border border-slate-100 bg-slate-50 p-3">
                        <div className="flex flex-wrap items-start justify-between gap-2 mb-2">
                          <div>
                            <div className="text-sm font-semibold text-slate-800">竞品类目反哺</div>
                            <p className="text-xs text-slate-500 mt-0.5">{detail.competitor_category_analysis.summary}</p>
                          </div>
                          <Tag
                            color={detail.competitor_category_analysis.mismatch_detected ? "danger" : detail.competitor_category_analysis.category_paths_found ? "success" : "warning"}
                            size="sm"
                          >
                            {detail.competitor_category_analysis.mismatch_detected ? "类目不匹配" : detail.competitor_category_analysis.category_paths_found ? "已识别类目" : "缺少类目"}
                          </Tag>
                        </div>
                        {detail.competitor_category_analysis.category_distribution?.length ? (
                          <div className="space-y-1.5">
                            {detail.competitor_category_analysis.category_distribution.slice(0, 5).map((item) => (
                              <div key={item.path} className="grid grid-cols-[1fr_auto] gap-3 text-xs">
                                <span className="truncate text-slate-600">{item.path}</span>
                                <span className="font-mono text-slate-500">{item.count} / {item.percentage}%</span>
                              </div>
                            ))}
                          </div>
                        ) : null}
                      </div>
                    )}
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
                    {(detail.evidence?.length || detail.missing_data?.length) && (
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mt-5 pt-4 border-t border-slate-100">
                        <div>
                          <div className="text-xs font-medium text-slate-400 mb-2">已有证据</div>
                          <div className="space-y-1.5">
                            {(detail.evidence || []).slice(0, 5).map((item, i) => (
                              <div key={i} className="text-xs text-slate-600 flex items-start gap-2"><span className="text-green-500 mt-0.5">•</span><span>{item}</span></div>
                            ))}
                          </div>
                        </div>
                        <div>
                          <div className="text-xs font-medium text-slate-400 mb-2">缺失验证</div>
                          <div className="space-y-1.5">
                            {(detail.missing_data || []).slice(0, 5).map((item, i) => (
                              <div key={i} className="text-xs text-slate-600 flex items-start gap-2"><span className="text-amber-500 mt-0.5">•</span><span>{item}</span></div>
                            ))}
                          </div>
                        </div>
                      </div>
                    )}
                  </div>
                  {/* Google Trends */}
                  {detail.trends && (
                    <div className="bg-white rounded-xl border border-slate-200 p-5">
                      <h4 className="font-semibold text-slate-900 mb-4 flex items-center gap-2"><Zap size={18} className="text-primary" />趋势证据</h4>
                      <p className="text-xs text-slate-400 mb-3">数据来源: {detail.trends.source} · 平均热度: {detail.trends.avg_value} · 趋势: {detail.trends.trend_direction}</p>
                      <div className="flex items-end gap-1" style={{ height: 120 }}>
                        {detail.trends.points.slice(-30).map((p, i) => {
                          const maxV = Math.max(...detail.trends!.points.slice(-30).map(x => x.value), 1);
                          const h = (p.value / maxV) * 110;
                          return <div key={i} className="flex-1 min-w-0" title={`${p.date}: ${p.value}`}><div className="w-full rounded-t-sm bg-primary/60 hover:bg-primary transition" style={{ height: `${Math.max(h, 2)}px` }} /></div>;
                        })}
                      </div>
                      {detail.trends.analysis && (
                        <div className="mt-4 pt-4 border-t border-slate-100">
                          {detail.trends.analysis.headline && <p className="text-sm font-medium text-slate-800 mb-2">{detail.trends.analysis.headline}</p>}
                          <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs text-slate-600">
                            {(detail.trends.analysis.risk_notes || []).slice(0, 3).map((item, i) => (
                              <div key={`risk-${i}`} className="flex items-start gap-2"><span className="text-amber-500 mt-0.5">•</span><span>{item}</span></div>
                            ))}
                            {(detail.trends.analysis.actions || []).slice(0, 3).map((item, i) => (
                              <div key={`action-${i}`} className="flex items-start gap-2"><span className="text-primary mt-0.5">•</span><span>{item}</span></div>
                            ))}
                          </div>
                        </div>
                      )}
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
