"use client";

import React, { useState, useEffect } from "react";
import Link from "next/link";
import {
  Search, Star, TrendingUp, Shield, Loader2, BarChart3, Target, DollarSign, Zap,
  Activity, AlertTriangle, CheckCircle, Compass, Database, ArrowRight, Layers, ExternalLink,
} from "lucide-react";
import Tag from "@/components/ui/Tag";
import SimpleBarChart from "@/components/charts/SimpleBarChart";
import LoadingState from "@/components/ui/LoadingState";
import DataSourceBadge from "@/components/ui/DataSourceBadge";
import ErrorState from "@/components/ui/ErrorState";
import { apiFetch } from "@/lib/api";
import ResearchSave from "@/components/research/ResearchSave";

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
  execution_detail_score: number | null;
  execution_detail_confidence: number;
  risk_gate: string;
  opportunity_score: number | null;
  execution_score: number | null;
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

interface OpportunityRadar {
  keyword: string;
  market_exploration?: MarketExploration;
  source_readiness?: SourceReadiness;
  summary_decision: { decision: string; label: string; headline: string; confidence: number };
  final_opportunity: { opportunity_score: number; decision: string; confidence: number; reason_codes?: string[] };
  score_breakdown: Record<string, number>;
  evidence_status: Record<string, { status: string; label: string; detail: string }>;
  evidence_quality?: {
    coverage_score: number;
    real_count: number;
    estimated_count: number;
    missing_count: number;
    missing_dimensions: string[];
    summary: string;
    decision_caps?: string[];
    dimensions: Record<string, {
      label: string;
      status: string;
      source?: string;
      confidence: number;
      summary?: string;
      score_impact?: number | null;
    }>;
    score_inputs?: Array<{
      key: string;
      label: string;
      status: string;
      source: string;
      confidence: number;
      value?: unknown;
      missing_reason?: string | null;
    }>;
  };
  evidence_used?: {
    hub_summary?: {
      status: string;
      record_count: number;
      real_record_count: number;
      average_confidence: number;
      latest_at?: string | null;
      tags?: string[];
    };
    records?: {
      record_id: string;
      source: string;
      source_type: string;
      confidence: number;
      freshness: string;
      tags: string[];
      created_at: string;
      summary?: string;
    }[];
    missing_evidence?: string[];
  };
  review_signal?: {
    status: "present" | "missing";
    source: string;
    review_count?: number;
    average_rating?: number;
    negative_pct?: number;
    sentiment_risk?: string;
    score_adjustment?: number;
    summary?: string;
    top_negative_terms?: { term: string; count: number }[];
  };
  competition_evidence?: {
    status: "missing" | "partial" | "present";
    source: string;
    summary: string;
    competition_intensity?: number | null;
    review_barrier?: { median: number | null; level: string };
    low_review_ratio?: number | null;
    top3_review_share?: number | null;
    brand_hhi?: number | null;
    reverse_keywords?: { data_source?: string; items?: { keyword: string; search_volume?: number | null; score: number }[] };
  };
  missing_data: string[];
  next_actions: string[];
  product_directions: {
    name: string;
    keyword: string;
    target_price: number;
    estimated_purchase_rmb?: number | null;
    profit_margin_pct?: number | null;
    positioning: string;
    angle?: string;
    target_customer?: string;
    differentiation: string[];
    differentiation_hooks?: string[];
    product_spec_hypothesis?: string[];
    evidence_strength?: number;
    confidence?: number;
    source_mix?: Record<string, string>;
    pass_criteria?: string[];
    risk_notes?: string[];
    evidence: string[];
    recommendation: string;
  }[];
  supply_chain?: { status: string; quality_score?: number; selected_supplier?: { name?: string; quality_score?: number; price_rmb?: number } };
  risk?: { risk_level?: string; risk_gate?: string; summary?: string };
  ai_recommendation?: { source?: string; data?: { headline?: string; verdict?: string; next_actions?: string[] } };
}

interface MarketExploration {
  headline: string;
  summary: string;
  first_wave_sources: string[];
  signals: Array<{ key: string; label: string; status: string; value?: number | string | null; detail?: string | null }>;
  external_signals?: ExternalMarketSignals;
  candidate_keywords: Array<{ keyword: string; score?: number | null; priority?: string; next_action?: string }>;
}

interface ExternalMarketSignals {
  status: "present" | "missing";
  source: string;
  ready_sources_used: string[];
  community_heat: number;
  top_hits: Array<{ title: string; points?: number; comments?: number; url?: string | null; created_at?: string | null }>;
  summary: string;
  cache_hit?: boolean;
  cache_state?: string;
  warning?: string;
}

interface SourceReadiness {
  summary: {
    total: number;
    ready: number;
    partial: number;
    blocked: number;
    production_ready: boolean;
    recommended_mvp_order: string[];
  };
  sources: MarketSource[];
  workflow_fit: Array<{ step: string; description: string }>;
}

interface MarketSource {
  key: string;
  name: string;
  source_type: string;
  status: "ready" | "partial" | "blocked";
  access_difficulty: string;
  auth_requirement: string;
  primary_value: string;
  best_for: string[];
  target_users: string;
  modules: string[];
  core_fields: string[];
  required_env: string[];
  missing_required: string[];
  commercial_note: string;
  crawl_policy: string;
}

interface RadarHistoryRecord {
  record_id: string;
  created_at: string;
  keyword: string;
  decision: string;
  decision_label?: string;
  headline?: string;
  opportunity_score?: number;
  confidence?: number;
  missing_data?: string[];
  missing_evidence?: string[];
  next_actions?: string[];
}

interface RadarHistoryComparison {
  status: string;
  direction?: string;
  decision_changed?: boolean;
  decision_from?: string;
  decision_to?: string;
  score_delta?: number | null;
  confidence_delta?: number | null;
  evidence_record_delta?: number;
  resolved_missing_evidence?: string[];
  new_missing_evidence?: string[];
  summary?: string;
}

interface DecisionRunRecord {
  run_id: string;
  created_at: string;
  entrypoint: string;
  keyword: string;
  category?: string;
  decision: string;
  decision_label?: string;
  headline?: string;
  opportunity_score?: number | null;
  confidence?: number;
  risk_gate?: string;
  risk_level?: string;
  evidence_summary?: { record_count?: number; real_record_count?: number; average_confidence?: number };
  missing_data?: string[];
  next_actions?: string[];
}

const sourceStatusLabels = {
  ready: "可接入",
  partial: "部分配置",
  blocked: "待配置",
} as const;

const sourceStatusClasses = {
  ready: "bg-success-50 text-success border-success/20",
  partial: "bg-warning-50 text-warning border-warning/20",
  blocked: "bg-slate-50 text-slate-500 border-slate-200",
} as const;

const difficultyLabels: Record<string, string> = {
  very_low: "很低",
  low: "低",
  low_medium: "低-中",
  medium: "中",
  medium_high: "中-高",
  high: "高",
};

function SourceReadinessPanel({ readiness, compact = false }: { readiness: SourceReadiness | null; compact?: boolean }) {
  if (!readiness) {
    return (
      <div className="rounded-xl border border-slate-200 bg-white p-5">
        <div className="flex items-center gap-2 text-sm text-slate-500">
          <Loader2 size={16} className="animate-spin" />
          加载第一批数据源接入状态...
        </div>
      </div>
    );
  }

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-5">
      <div className="flex flex-wrap items-start justify-between gap-3 mb-4">
        <div>
          <h3 className="font-semibold text-slate-900 flex items-center gap-2">
            <Database size={18} className="text-primary" />
            第一批可授权数据源
          </h3>
          <p className="text-sm text-slate-500 mt-1">
            API 优先接入，网页爬虫只做低频补充；用于提升市场探索与机会发现的同一条证据链。
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Tag color="success" size="sm">可接入 {readiness.summary.ready}</Tag>
          <Tag color="warning" size="sm">部分 {readiness.summary.partial}</Tag>
          <Tag color="slate" size="sm">待配置 {readiness.summary.blocked}</Tag>
        </div>
      </div>
      {!compact && (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3 mb-4">
          {readiness.workflow_fit.map((step) => (
            <div key={step.step} className="rounded-lg bg-slate-50 border border-slate-100 p-3">
              <p className="text-sm font-semibold text-slate-900">{step.step}</p>
              <p className="text-xs text-slate-500 mt-1 leading-relaxed">{step.description}</p>
            </div>
          ))}
        </div>
      )}
      <div className={`grid grid-cols-1 ${compact ? "lg:grid-cols-1" : "md:grid-cols-2 xl:grid-cols-3"} gap-3`}>
        {readiness.sources.map((source) => (
          <div key={source.key} className="rounded-lg border border-slate-200 p-3">
            <div className="flex items-start justify-between gap-2 mb-2">
              <div>
                <p className="text-sm font-semibold text-slate-900">{source.name}</p>
                <p className="text-[11px] text-slate-400">{source.source_type}</p>
              </div>
              <span className={`shrink-0 rounded-full border px-2 py-0.5 text-[11px] font-medium ${sourceStatusClasses[source.status]}`}>
                {sourceStatusLabels[source.status]}
              </span>
            </div>
            <p className="text-xs text-slate-600 leading-relaxed line-clamp-2">{source.primary_value}</p>
            {!compact && (
              <div className="mt-3 space-y-1.5 border-t border-slate-100 pt-3">
                <p className="text-[11px] text-slate-500 leading-relaxed">
                  <span className="text-slate-400">人群：</span>{source.target_users}
                </p>
                <p className="text-[11px] text-slate-500 leading-relaxed line-clamp-2">
                  <span className="text-slate-400">授权：</span>{source.auth_requirement}
                </p>
                <p className="text-[11px] text-slate-500 leading-relaxed">
                  <span className="text-slate-400">适合：</span>{source.best_for.slice(0, 3).join(" / ")}
                </p>
              </div>
            )}
            <div className="mt-3 flex flex-wrap gap-1">
              <span className="rounded bg-slate-50 px-1.5 py-0.5 text-[11px] text-slate-500">
                难度 {difficultyLabels[source.access_difficulty] || source.access_difficulty}
              </span>
              <span className="rounded bg-primary-50 px-1.5 py-0.5 text-[11px] text-primary">{source.crawl_policy}</span>
            </div>
            {!compact && source.commercial_note && (
              <p className="mt-2 text-[11px] text-slate-400 leading-relaxed line-clamp-2">
                {source.commercial_note}
              </p>
            )}
            {source.missing_required.length > 0 && (
              <p className="mt-2 text-[11px] text-amber-700">
                待配置：{source.missing_required.join(" / ")}
              </p>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

function ExplorationSnapshot({ exploration }: { exploration?: MarketExploration }) {
  if (!exploration) return null;

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-5">
      <div className="flex flex-wrap items-start justify-between gap-3 mb-4">
        <div>
          <h3 className="font-semibold text-slate-900 flex items-center gap-2">
            <Layers size={18} className="text-primary" />
            市场探索信号
          </h3>
          <p className="text-sm text-slate-500 mt-1">{exploration.summary}</p>
        </div>
        <Tag color="primary" size="sm">{exploration.first_wave_sources.length} 个第一批源</Tag>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3 mb-4">
        {exploration.signals.map((signal) => (
          <div key={signal.key} className="rounded-lg bg-slate-50 border border-slate-100 p-3">
            <div className="flex items-center justify-between gap-2">
              <p className="text-sm font-semibold text-slate-900">{signal.label}</p>
              <span className="text-[11px] text-slate-400">{signal.status || "unknown"}</span>
            </div>
            <p className="mt-1 text-lg font-bold text-primary">{signal.value ?? "—"}</p>
            {signal.detail && <p className="mt-1 text-xs text-slate-500 line-clamp-2">{signal.detail}</p>}
          </div>
        ))}
      </div>
      <ExternalSignalHits signals={exploration.external_signals} />
      {exploration.candidate_keywords.length > 0 && (
        <div>
          <div className="flex items-center justify-between mb-2">
            <p className="text-xs font-medium text-slate-400">可转入机会卡的长尾词</p>
            <Link href="/niche-finder" className="text-xs text-primary hover:text-primary-700 inline-flex items-center gap-1">
              批量机会池 <ArrowRight size={12} />
            </Link>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-5 gap-2">
            {exploration.candidate_keywords.map((item) => (
              <Link
                key={item.keyword}
                href={`/niche-finder?seed=${encodeURIComponent(item.keyword)}`}
                className="rounded-lg border border-slate-200 bg-white p-3 text-left hover:border-primary/30 hover:bg-primary-50 transition"
              >
                <p className="text-sm font-semibold text-slate-900 truncate">{item.keyword}</p>
                <p className="text-xs text-slate-400 mt-1">机会 {item.score ?? "—"} · {item.priority || "WATCH"}</p>
              </Link>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function ExternalSignalHits({ signals }: { signals?: ExternalMarketSignals }) {
  const hits = signals?.top_hits || [];
  if (!signals || hits.length === 0) return null;

  return (
    <div className="mb-4 rounded-lg border border-indigo-100 bg-indigo-50 p-3">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-sm font-semibold text-indigo-950">外部线索</p>
          <p className="text-xs text-indigo-700">{signals.summary}</p>
        </div>
        <div className="flex flex-wrap gap-1">
          {signals.ready_sources_used.map((source) => (
            <span key={source} className="rounded bg-white/80 px-2 py-0.5 text-[11px] font-medium text-indigo-700">
              {source}
            </span>
          ))}
          {signals.cache_hit && (
            <span className="rounded bg-white/80 px-2 py-0.5 text-[11px] font-medium text-amber-700">
              {signals.cache_state === "stale" ? "缓存兜底" : "缓存"}
            </span>
          )}
        </div>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
        {hits.slice(0, 3).map((hit) => {
          const content = (
            <>
              <p className="line-clamp-2 text-xs font-semibold leading-relaxed text-slate-900">{hit.title}</p>
              <p className="mt-1 text-[11px] text-indigo-700">
                {hit.points ?? 0} points · {hit.comments ?? 0} comments
              </p>
            </>
          );
          return hit.url ? (
            <a
              key={`${hit.title}-${hit.url}`}
              href={hit.url}
              target="_blank"
              rel="noreferrer"
              className="rounded-md border border-indigo-100 bg-white p-3 transition hover:border-indigo-200"
            >
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">{content}</div>
                <ExternalLink size={13} className="mt-0.5 shrink-0 text-indigo-400" />
              </div>
            </a>
          ) : (
            <div key={hit.title} className="rounded-md border border-indigo-100 bg-white p-3">
              {content}
            </div>
          );
        })}
      </div>
      {signals.warning && (
        <p className="mt-2 text-[11px] text-amber-700">刷新提示：{signals.warning}</p>
      )}
    </div>
  );
}

export default function LegacyResearchWorkbench() {
  const [keyword, setKeyword] = useState("");
  const [activeView, setActiveView] = useState<"explore" | "opportunity">("explore");
  const [results, setResults] = useState<Product[]>([]);
  const [loading, setLoading] = useState(false);
  const [searched, setSearched] = useState(false);
  const [selectedProduct, setSelectedProduct] = useState<Product | null>(null);
  const [score, setScore] = useState<ScoreData | null>(null);
  const [trendData, setTrendData] = useState<TrendPoint[]>([]);
  const [riskData, setRiskData] = useState<RiskQuick | null>(null);
  const [hotKeywords, setHotKeywords] = useState<HotKeyword[]>([]);
  const [radar, setRadar] = useState<OpportunityRadar | null>(null);
  const [radarHistory, setRadarHistory] = useState<RadarHistoryRecord[]>([]);
  const [radarComparison, setRadarComparison] = useState<RadarHistoryComparison | null>(null);
  const [decisionRuns, setDecisionRuns] = useState<DecisionRunRecord[]>([]);
  const [decisionRunsLoading, setDecisionRunsLoading] = useState(false);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [detailLoading, setDetailLoading] = useState(false);
  const [showDetail, setShowDetail] = useState(false);
  const [dataSource, setDataSource] = useState<{ source: string; timestamp: string | null }>({ source: "mock", timestamp: null });
  const [hotKeywordsError, setHotKeywordsError] = useState<string | null>(null);
  const [sourceReadiness, setSourceReadiness] = useState<SourceReadiness | null>(null);
  const [searchWarnings, setSearchWarnings] = useState<string[]>([]);

  useEffect(() => {
    apiFetch("/api/v1/trends/hot?limit=6", { timeoutMs: 5000 })
      .then(r => r.json())
      .then(d => { if (d.success) setHotKeywords(d.data); })
      .catch(() => { setHotKeywords([]); setHotKeywordsError("加载热门关键词失败"); });
    apiFetch("/api/v1/opportunity/source-readiness", { timeoutMs: 5000 })
      .then(r => r.json())
      .then(d => { if (d.success) setSourceReadiness(d.data); })
      .catch(() => setSourceReadiness(null));
    loadDecisionRuns();
  }, []);

  const loadDecisionRuns = async (keywordFilter = "") => {
    setDecisionRunsLoading(true);
    try {
      const params = new URLSearchParams({ limit: "8" });
      if (keywordFilter.trim()) params.set("keyword", keywordFilter.trim());
      const res = await apiFetch(`/api/v1/decision-runs?${params.toString()}`, { timeoutMs: 6000 });
      const data = await res.json();
      if (data.success) setDecisionRuns(data.data?.records || []);
    } catch {
      setDecisionRuns([]);
    } finally {
      setDecisionRunsLoading(false);
    }
  };

  const handleSearch = async (overrideKeyword?: string) => {
    const searchKeyword = (overrideKeyword ?? keyword).trim();
    if (!searchKeyword) return;
    if (overrideKeyword) setKeyword(overrideKeyword);
    setLoading(true);
    setSearched(true);
    setSelectedProduct(null);
    setScore(null);
    setTrendData([]);
    setRiskData(null);
    setRadar(null);
    setRadarHistory([]);
    setRadarComparison(null);
    setSearchWarnings([]);
    setShowHistory(false);
    setShowDetail(false);
    setActiveView("explore");
    try {
      const nextWarnings: string[] = [];
      const [productResult, radarResult] = await Promise.allSettled([
        apiFetch(`/api/v1/products/search?keyword=${encodeURIComponent(searchKeyword)}&page_size=12`, { timeoutMs: 3500 }),
        apiFetch("/api/v1/opportunity/radar", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            keyword: searchKeyword,
            category: "general",
            target_market: "US",
            include_ai: false,
          }),
          timeoutMs: 10000,
        }),
      ]);
      if (productResult.status === "fulfilled" && productResult.value.ok) {
        const data = await productResult.value.json();
        setResults(data.data || []);
        setDataSource({ source: data.source || "mock", timestamp: data.data_timestamp || null });
        if ((data.data || []).length === 0) {
          nextWarnings.push("商品样本暂未命中，雷达仍可基于关键词、证据账本和第一批授权源生成探索信号。");
        }
      } else {
        setResults([]);
        nextWarnings.push("商品搜索接口暂未返回，已先保留市场雷达结果；接入 eBay/Keepa 后可补齐商品样本。");
      }
      if (radarResult.status === "fulfilled" && radarResult.value.ok) {
        const data = await radarResult.value.json();
        if (data.success) {
          setRadar(data.data);
          if (data.data?.source_readiness) setSourceReadiness(data.data.source_readiness);
        } else {
          nextWarnings.push(data.message || "机会雷达生成失败，请稍后重试。");
        }
      } else {
        nextWarnings.push("机会雷达接口暂未返回，请确认后端服务和证据数据源状态。");
      }
      setSearchWarnings(nextWarnings);
      void loadDecisionRuns(searchKeyword);
    } catch {
      setSearchWarnings(["搜索流程异常，请稍后重试或检查后端服务状态。"]);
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
        apiFetch(`/api/v1/products/${product.asin}/score`, { timeoutMs: 5000 }),
        apiFetch(`/api/v1/trends/data?keyword=${encodeURIComponent(product.title.split(" ").slice(0, 3).join(" "))}&days=30`, { timeoutMs: 5000 }),
        apiFetch(`/api/v1/risk/quick?title=${encodeURIComponent(product.title)}&category=${product.category}&target_market=US`, { timeoutMs: 5000 }),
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

  const loadRadarHistory = async () => {
    const searchKeyword = keyword.trim();
    if (!searchKeyword) return;
    if (showHistory && radarHistory.length > 0) {
      setShowHistory(false);
      return;
    }
    setHistoryLoading(true);
    setShowHistory(true);
    try {
      const res = await apiFetch(`/api/v1/opportunity/radar/history?keyword=${encodeURIComponent(searchKeyword)}&limit=5`, { timeoutMs: 6000 });
      const data = await res.json();
      if (data.success) {
        setRadarHistory(data.data?.records || []);
        setRadarComparison(data.data?.comparison || null);
      }
    } catch {
      setRadarHistory([]);
      setRadarComparison(null);
    } finally {
      setHistoryLoading(false);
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
      <div className="mb-8 rounded-2xl border border-slate-200 bg-white p-6">
        <div className="flex flex-col lg:flex-row lg:items-start lg:justify-between gap-5">
          <div>
            <h2 className="text-3xl font-bold text-slate-900 mb-3">市场机会雷达</h2>
            <p className="max-w-2xl text-slate-500">
              把市场探索和机会发现合成一条工作流：先看多源需求、趋势和竞争信号，再沉淀机会卡、证据链和下一步验证动作。
            </p>
          </div>
          <div className="grid grid-cols-3 gap-2 lg:min-w-[340px]">
            <div className="rounded-xl bg-slate-50 p-3">
              <p className="text-xs text-slate-400">第一批源</p>
              <p className="text-xl font-bold text-slate-900">{sourceReadiness?.summary.total ?? 5}</p>
            </div>
            <div className="rounded-xl bg-success-50 p-3">
              <p className="text-xs text-success">可接入</p>
              <p className="text-xl font-bold text-success">{sourceReadiness?.summary.ready ?? "—"}</p>
            </div>
            <div className="rounded-xl bg-primary-50 p-3">
              <p className="text-xs text-primary">最近决策</p>
              <p className="text-xl font-bold text-primary">{decisionRuns.length}</p>
            </div>
          </div>
        </div>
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
            onClick={() => handleSearch()}
            disabled={loading}
            className="px-6 py-3 bg-primary text-white rounded-xl font-medium hover:bg-primary-700 disabled:opacity-50 transition flex items-center gap-2"
          >
            {loading ? <Loader2 size={18} className="animate-spin" /> : <Search size={18} />}
            {loading ? "分析中..." : "生成雷达"}
          </button>
        </div>
      </div>

      {!searched && (
        <div className="mb-6 grid grid-cols-1 lg:grid-cols-3 gap-4">
          <div className="lg:col-span-2">
            <SourceReadinessPanel readiness={sourceReadiness} />
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <h3 className="font-semibold text-slate-900 flex items-center gap-2">
              <Compass size={18} className="text-primary" />
              融合后的使用方式
            </h3>
            <div className="mt-4 space-y-3">
              {[
                { title: "1. 输入种子词", desc: "从趋势词、商品词或细分类目开始探索。" },
                { title: "2. 查看探索信号", desc: "对比需求、竞争、长尾词和第一批数据源覆盖。" },
                { title: "3. 生成机会卡", desc: "按机会分、风险分、证据置信度决定是否推进。" },
              ].map(item => (
                <div key={item.title} className="rounded-lg bg-slate-50 border border-slate-100 p-3">
                  <p className="text-sm font-semibold text-slate-900">{item.title}</p>
                  <p className="text-xs text-slate-500 mt-1">{item.desc}</p>
                </div>
              ))}
            </div>
            <Link
              href="/niche-finder"
              className="mt-4 inline-flex items-center gap-2 text-sm font-medium text-primary hover:text-primary-700"
            >
              进入批量机会池 <ArrowRight size={15} />
            </Link>
          </div>
        </div>
      )}

      {/* Hot Keywords quick access */}
      {!searched && hotKeywords.length > 0 && (
        <div className="mb-6">
          <p className="text-xs text-slate-400 mb-2 flex items-center gap-1"><Activity size={14} /> 热门趋势关键词</p>
          <div className="flex flex-wrap gap-2">
            {hotKeywords.map(kw => (
              <button
                key={kw.keyword}
                onClick={() => handleSearch(kw.keyword)}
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
      {!searched && hotKeywordsError && (
        <ErrorState message={hotKeywordsError} />
      )}

      {!searched && (
        <div className="mb-6 rounded-xl border border-slate-200 bg-white p-5">
          <div className="flex items-center justify-between gap-3 mb-4">
            <div className="flex items-center gap-2">
              <Activity size={17} className="text-primary" />
              <div>
                <h3 className="font-semibold text-slate-900">最近选品决策单</h3>
                <p className="text-xs text-slate-400">每次机会雷达、供应链、风险和 AI 建议都会自动留档</p>
              </div>
            </div>
            <button
              type="button"
              onClick={() => loadDecisionRuns()}
              className="text-xs text-primary hover:text-primary-700"
            >
              刷新
            </button>
          </div>
          {decisionRunsLoading ? (
            <div className="flex items-center gap-2 text-sm text-slate-500">
              <Loader2 size={16} className="animate-spin" />
              加载决策单...
            </div>
          ) : decisionRuns.length === 0 ? (
            <div className="rounded-lg bg-slate-50 px-4 py-3 text-sm text-slate-500">
              暂无决策单。输入关键词跑一次选品雷达后，这里会显示可回放记录。
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {decisionRuns.slice(0, 4).map((run) => (
                <div key={run.run_id} className="rounded-lg border border-slate-200 p-4 hover:border-primary/30 transition">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 mb-1">
                        <span className={`px-2 py-0.5 rounded text-[11px] font-semibold ${
                          run.decision === "REJECT" ? "bg-danger-50 text-danger" :
                          run.decision === "WATCH" || run.decision === "NEEDS_REVIEW" || run.decision === "NEEDS_DATA" ? "bg-warning-50 text-warning" :
                          "bg-success-50 text-success"
                        }`}>
                          {run.decision_label || run.decision}
                        </span>
                        <span className="text-[11px] text-slate-400">{run.entrypoint}</span>
                      </div>
                      <h4 className="font-semibold text-slate-900 truncate">{run.keyword || "未命名关键词"}</h4>
                      <p className="text-xs text-slate-500 mt-1">{run.headline || "暂无摘要"}</p>
                    </div>
                    <div className="text-right shrink-0">
                      <p className="text-lg font-bold text-slate-900">{run.opportunity_score ?? "—"}</p>
                      <p className="text-[11px] text-slate-400">机会分</p>
                    </div>
                  </div>
                  <div className="mt-3 grid grid-cols-3 gap-2 text-xs">
                    <div className="rounded bg-slate-50 p-2">
                      <p className="text-slate-400">置信</p>
                      <p className="font-semibold text-slate-800">{Math.round((run.confidence || 0) * 100)}%</p>
                    </div>
                    <div className="rounded bg-slate-50 p-2">
                      <p className="text-slate-400">真实证据</p>
                      <p className="font-semibold text-slate-800">{run.evidence_summary?.real_record_count ?? 0}</p>
                    </div>
                    <div className="rounded bg-slate-50 p-2">
                      <p className="text-slate-400">缺失项</p>
                      <p className="font-semibold text-slate-800">{run.missing_data?.length ?? 0}</p>
                    </div>
                  </div>
                  {(run.next_actions || []).length > 0 && (
                    <p className="mt-3 text-xs text-slate-500">
                      下一步：{(run.next_actions || [])[0]}
                    </p>
                  )}
                  <p className="mt-2 text-[11px] text-slate-400">{new Date(run.created_at).toLocaleString()}</p>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Results + Detail panel */}
      {searched && (
        <div className="space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-2">
            <div className="flex rounded-lg bg-slate-50 p-1">
              {[
                { key: "explore", label: "市场探索", icon: BarChart3 },
                { key: "opportunity", label: "机会发现", icon: Target },
              ].map(item => {
                const Icon = item.icon;
                const active = activeView === item.key;
                return (
                  <button
                    key={item.key}
                    type="button"
                    onClick={() => setActiveView(item.key as "explore" | "opportunity")}
                    className={`inline-flex items-center gap-2 rounded-md px-4 py-2 text-sm font-medium transition ${
                      active ? "bg-white text-primary shadow-sm" : "text-slate-500 hover:text-slate-800"
                    }`}
                  >
                    <Icon size={16} />
                    {item.label}
                  </button>
                );
              })}
            </div>
            <div className="flex items-center gap-2 pr-2 text-xs text-slate-400">
              <span>关键词</span>
              <span className="font-semibold text-slate-700">{keyword}</span>
              <DataSourceBadge source={dataSource.source as "real" | "ai" | "mock"} timestamp={dataSource.timestamp} />
            </div>
          </div>

          {searchWarnings.length > 0 && (
            <div className="rounded-xl border border-amber-200 bg-amber-50 p-4">
              <div className="flex items-start gap-3">
                <AlertTriangle size={17} className="mt-0.5 shrink-0 text-amber-600" />
                <div className="space-y-1">
                  <p className="text-sm font-semibold text-amber-800">本次结果包含降级数据</p>
                  {searchWarnings.map((warning) => (
                    <p key={warning} className="text-xs leading-relaxed text-amber-700">{warning}</p>
                  ))}
                </div>
              </div>
            </div>
          )}

          {activeView === "explore" && (
            <>
              <ExplorationSnapshot exploration={radar?.market_exploration} />
              {radar?.source_readiness && <SourceReadinessPanel readiness={radar.source_readiness} compact />}
            </>
          )}

          {activeView === "opportunity" && radar && (
            <div className="bg-white rounded-xl border border-slate-200 p-6">
              <div className="flex flex-col lg:flex-row lg:items-start lg:justify-between gap-4 mb-5">
                <div>
                  <div className="flex items-center gap-2 mb-2">
                    <span className={`px-3 py-1 rounded-full text-sm font-semibold ${
                      radar.summary_decision.decision === "REJECT" ? "bg-danger-50 text-danger" :
                      radar.summary_decision.decision === "WATCH" ? "bg-warning-50 text-warning" :
                      "bg-success-50 text-success"
                    }`}>
                      {radar.summary_decision.label}
                    </span>
                    <span className="text-xs text-slate-400">选品雷达</span>
                  </div>
                  <h3 className="text-xl font-bold text-slate-900">{radar.summary_decision.headline}</h3>
                  <p className="text-sm text-slate-500 mt-1">
                    机会分 {radar.final_opportunity.opportunity_score ?? 0}/100 · 置信度 {Math.round((radar.final_opportunity.confidence || 0) * 100)}%
                  </p>
                  <button
                    type="button"
                    onClick={loadRadarHistory}
                    className="mt-3 inline-flex items-center gap-1 text-xs text-primary hover:text-primary-700"
                  >
                    <Activity size={13} />
                    {showHistory ? "收起历史" : "查看历史决策"}
                  </button>
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 min-w-[320px]">
                  {Object.entries(radar.score_breakdown || {}).map(([key, value]) => (
                    <div key={key} className="rounded-lg bg-slate-50 p-3">
                      <p className="text-xs text-slate-400 capitalize">{key}</p>
                      <p className="text-lg font-bold text-slate-900">{value}</p>
                    </div>
                  ))}
                </div>
              </div>

              {radar.evidence_quality && (
                <div className="mb-5 rounded-lg border border-slate-200 bg-slate-50 p-4">
                  <div className="flex flex-wrap items-start justify-between gap-3 mb-3">
                    <div>
                      <h4 className="font-semibold text-slate-900 text-sm">真实数据覆盖</h4>
                      <p className="text-xs text-slate-500 mt-1">{radar.evidence_quality.summary}</p>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <Tag color={radar.evidence_quality.coverage_score >= 0.6 ? "success" : radar.evidence_quality.coverage_score >= 0.4 ? "warning" : "danger"} size="sm">
                        覆盖 {Math.round(radar.evidence_quality.coverage_score * 100)}%
                      </Tag>
                      <Tag color="success" size="sm">真实 {radar.evidence_quality.real_count}</Tag>
                      <Tag color="warning" size="sm">估算 {radar.evidence_quality.estimated_count}</Tag>
                      <Tag color="danger" size="sm">缺失 {radar.evidence_quality.missing_count}</Tag>
                    </div>
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-3 xl:grid-cols-6 gap-2">
                    {Object.entries(radar.evidence_quality.dimensions || {})
                      .filter(([key]) => ["demand", "external_market", "competition", "profit", "supply_chain", "risk"].includes(key))
                      .map(([key, item]) => (
                        <div key={key} className="rounded bg-white border border-slate-100 p-3">
                          <div className="flex items-center justify-between gap-2 mb-1">
                            <span className="text-xs font-semibold text-slate-700">{item.label}</span>
                            <span className={`text-[11px] font-medium ${
                              item.status === "real" ? "text-success" :
                              item.status === "missing" ? "text-danger" :
                              item.status === "ai" ? "text-primary" : "text-warning"
                            }`}>
                              {item.status}
                            </span>
                          </div>
                          <p className="text-[11px] text-slate-400 truncate" title={item.source || ""}>{item.source || "—"}</p>
                          <p className="text-[11px] text-slate-500 mt-1">置信 {Math.round((item.confidence || 0) * 100)}%</p>
                        </div>
                      ))}
                  </div>
                  {(radar.evidence_quality.decision_caps || []).length > 0 && (
                    <div className="mt-3 flex flex-wrap gap-1">
                      {(radar.evidence_quality.decision_caps || []).map((item) => (
                        <span key={item} className="px-2 py-0.5 rounded bg-amber-50 text-amber-700 border border-amber-100 text-[11px]">
                          {item}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {showHistory && (
                <div className="mb-4 rounded-lg border border-slate-200 bg-slate-50 p-4">
                  <div className="flex items-center justify-between mb-3">
                    <h4 className="font-semibold text-slate-800 text-sm">历史决策</h4>
                    {historyLoading && <Loader2 size={14} className="animate-spin text-slate-400" />}
                  </div>
                  {!historyLoading && radarHistory.length === 0 ? (
                    <p className="text-xs text-slate-500">暂无历史记录，本次分析会自动留档。</p>
                  ) : (
                    <div className="space-y-2">
                      {radarComparison?.status === "present" && (
                        <div className="rounded bg-white border border-primary/10 px-3 py-2">
                          <div className="flex items-center justify-between gap-3">
                            <p className="text-sm font-medium text-slate-800">{radarComparison.summary}</p>
                            <span className={`text-[11px] font-semibold ${
                              radarComparison.direction === "IMPROVED" ? "text-success" :
                              radarComparison.direction === "WORSENED" ? "text-danger" : "text-warning"
                            }`}>
                              {radarComparison.direction}
                            </span>
                          </div>
                          <p className="text-[11px] text-slate-400 mt-1">
                            分数 {radarComparison.score_delta && radarComparison.score_delta > 0 ? "+" : ""}{radarComparison.score_delta ?? "—"} ·
                            证据 {radarComparison.evidence_record_delta && radarComparison.evidence_record_delta > 0 ? "+" : ""}{radarComparison.evidence_record_delta ?? 0} ·
                            {radarComparison.decision_changed ? ` ${radarComparison.decision_from} → ${radarComparison.decision_to}` : " 决策未变"}
                          </p>
                        </div>
                      )}
                      {radarHistory.map((item) => (
                        <div key={item.record_id} className="rounded bg-white border border-slate-100 px-3 py-2">
                          <div className="flex items-center justify-between gap-3">
                            <p className="text-sm font-medium text-slate-800 truncate">{item.headline || item.decision_label || item.decision}</p>
                            <span className={`shrink-0 text-[11px] font-semibold ${
                              item.decision === "REJECT" ? "text-danger" :
                              item.decision === "WATCH" ? "text-warning" : "text-success"
                            }`}>
                              {item.decision_label || item.decision}
                            </span>
                          </div>
                          <p className="text-[11px] text-slate-400 mt-1">
                            {new Date(item.created_at).toLocaleString()} · 分数 {item.opportunity_score ?? "—"} · 置信 {Math.round((item.confidence || 0) * 100)}%
                          </p>
                          {(item.missing_evidence || []).length > 0 && (
                            <div className="mt-2 flex flex-wrap gap-1">
                              {(item.missing_evidence || []).slice(0, 3).map((missing) => (
                                <span key={missing} className="px-2 py-0.5 rounded bg-amber-50 text-amber-700 text-[11px] border border-amber-100">
                                  {missing}
                                </span>
                              ))}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
                <div className="lg:col-span-2">
                  <div className="flex items-center gap-2 mb-3">
                    <Zap size={16} className="text-primary" />
                    <h4 className="font-semibold text-slate-800">关键词到产品方向</h4>
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                    {(radar.product_directions || []).slice(0, 4).map((direction) => (
                      <div key={direction.name} className="rounded-lg border border-slate-200 p-4">
                        <div className="flex items-start justify-between gap-3">
                          <div>
                            <h5 className="font-semibold text-slate-900 text-sm">{direction.name}</h5>
                            <p className="text-xs text-slate-400 mt-0.5">{direction.keyword}</p>
                          </div>
                          <Tag color={direction.recommendation === "TEST_SAMPLE" ? "success" : "warning"} size="sm">
                            {direction.recommendation === "TEST_SAMPLE" ? "建议验证" : "观察"}
                          </Tag>
                        </div>
                        {direction.angle && (
                          <p className="text-xs font-medium text-primary mt-3">{direction.angle}</p>
                        )}
                        <p className="text-xs text-slate-600 mt-3 leading-relaxed">{direction.positioning}</p>
                        <div className="mt-3"><ResearchSave entrypoint="opportunity_radar" keyword={direction.keyword || keyword} directionId={JSON.stringify([direction.keyword || keyword,direction.name.replace(/\s*方向\s*\d+$/u,""),direction.angle || ""])} title={direction.name} summary={direction.positioning || "待核验的产品方向"} assumptions={direction.product_spec_hypothesis || []} /></div>
                        <div className="mt-3 flex items-center gap-3 text-xs text-slate-500">
                          <span>售价 ${direction.target_price}</span>
                          <span>采购 ¥{direction.estimated_purchase_rmb ?? "—"}</span>
                          <span>利润 {direction.profit_margin_pct ?? "—"}%</span>
                        </div>
                        {(direction.evidence_strength != null || direction.confidence != null) && (
                          <div className="mt-3 grid grid-cols-2 gap-2 text-[11px]">
                            <div className="rounded bg-slate-50 p-2">
                              <span className="text-slate-400">证据强度</span>
                              <p className="font-semibold text-slate-800">{direction.evidence_strength ?? "—"}/100</p>
                            </div>
                            <div className="rounded bg-slate-50 p-2">
                              <span className="text-slate-400">方向置信</span>
                              <p className="font-semibold text-slate-800">{Math.round((direction.confidence || 0) * 100)}%</p>
                            </div>
                          </div>
                        )}
                        <div className="mt-3 flex flex-wrap gap-1">
                          {(direction.differentiation_hooks || direction.differentiation).slice(0, 3).map((item) => (
                            <span key={item} className="px-2 py-0.5 rounded bg-primary-50 text-primary text-[11px]">{item}</span>
                          ))}
                        </div>
                        {(direction.pass_criteria || []).length > 0 && (
                          <p className="mt-3 text-[11px] text-slate-500">
                            验收：{(direction.pass_criteria || [])[0]}
                          </p>
                        )}
                      </div>
                    ))}
                  </div>
                </div>

                <div className="space-y-3">
                  <div className="rounded-lg bg-slate-50 p-4">
                    <div className="flex items-center gap-2 mb-2">
                      <CheckCircle size={15} className="text-success" />
                      <h4 className="font-semibold text-slate-800 text-sm">证据状态</h4>
                    </div>
                    <div className="space-y-2">
                      {Object.entries(radar.evidence_status || {}).map(([key, item]) => (
                        <div key={key} className="flex items-center justify-between gap-2 text-xs">
                          <span className="text-slate-500">{item.label}</span>
                          <span className={`font-medium ${
                            item.status === "real" || item.status.startsWith("real_") ? "text-success" :
                            item.status === "missing" ? "text-danger" :
                            item.status === "ai" ? "text-primary" : "text-warning"
                          }`}>
                            {item.status}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>

                  {radar.evidence_used && (
                    <div className="rounded-lg border border-slate-200 p-4">
                      <div className="flex items-center justify-between gap-2 mb-3">
                        <div className="flex items-center gap-2">
                          <Activity size={15} className="text-primary" />
                          <h4 className="font-semibold text-slate-800 text-sm">证据账本</h4>
                        </div>
                        <span className="text-[11px] text-slate-400">
                          {radar.evidence_used.hub_summary?.record_count || 0} 条
                        </span>
                      </div>
                      <div className="grid grid-cols-3 gap-2 text-xs mb-3">
                        <div className="rounded bg-slate-50 p-2">
                          <p className="text-slate-400">真实证据</p>
                          <p className="font-semibold text-slate-900">{radar.evidence_used.hub_summary?.real_record_count || 0}</p>
                        </div>
                        <div className="rounded bg-slate-50 p-2">
                          <p className="text-slate-400">平均置信</p>
                          <p className="font-semibold text-slate-900">
                            {Math.round((radar.evidence_used.hub_summary?.average_confidence || 0) * 100)}%
                          </p>
                        </div>
                        <div className="rounded bg-slate-50 p-2">
                          <p className="text-slate-400">状态</p>
                          <p className={`font-semibold ${radar.evidence_used.hub_summary?.status === "present" ? "text-success" : "text-warning"}`}>
                            {radar.evidence_used.hub_summary?.status === "present" ? "已记录" : "待补"}
                          </p>
                        </div>
                      </div>
                      {(radar.evidence_used.records || []).slice(0, 3).map((record) => (
                        <div key={record.record_id} className="mb-2 rounded bg-slate-50 px-3 py-2">
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-xs font-medium text-slate-700">{record.summary || record.source}</span>
                            <span className={`text-[11px] ${
                              record.source_type.startsWith("real") ? "text-success" :
                              record.source_type === "ai" ? "text-primary" : "text-warning"
                            }`}>
                              {record.source_type}
                            </span>
                          </div>
                          <p className="text-[11px] text-slate-400 mt-0.5">
                            {record.source} · 置信 {Math.round((record.confidence || 0) * 100)}% · {record.freshness}
                          </p>
                        </div>
                      ))}
                      {(radar.evidence_used.missing_evidence || []).length > 0 && (
                        <div className="mt-2 flex flex-wrap gap-1">
                          {(radar.evidence_used.missing_evidence || []).map((item) => (
                            <span key={item} className="px-2 py-0.5 rounded bg-amber-50 text-amber-700 border border-amber-100 text-[11px]">
                              {item}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  )}

                  {radar.review_signal?.status === "present" && (
                    <div className="rounded-lg border border-indigo-100 bg-indigo-50 p-4">
                      <div className="flex items-center justify-between gap-2 mb-2">
                        <h4 className="font-semibold text-indigo-950 text-sm">评论信号</h4>
                        <span className={`text-[11px] font-semibold ${
                          radar.review_signal.sentiment_risk === "HIGH" ? "text-danger" :
                          radar.review_signal.sentiment_risk === "MEDIUM" ? "text-warning" : "text-success"
                        }`}>
                          {radar.review_signal.sentiment_risk}
                        </span>
                      </div>
                      <p className="text-xs text-indigo-900 leading-relaxed mb-3">{radar.review_signal.summary}</p>
                      <div className="grid grid-cols-3 gap-2 text-xs mb-3">
                        <div className="rounded bg-white/75 p-2">
                          <p className="text-indigo-500">评论</p>
                          <p className="font-semibold text-indigo-950">{radar.review_signal.review_count || 0}</p>
                        </div>
                        <div className="rounded bg-white/75 p-2">
                          <p className="text-indigo-500">负面</p>
                          <p className="font-semibold text-indigo-950">{radar.review_signal.negative_pct ?? 0}%</p>
                        </div>
                        <div className="rounded bg-white/75 p-2">
                          <p className="text-indigo-500">调整</p>
                          <p className={`font-semibold ${(radar.review_signal.score_adjustment || 0) >= 0 ? "text-success" : "text-danger"}`}>
                            {(radar.review_signal.score_adjustment || 0) > 0 ? "+" : ""}{radar.review_signal.score_adjustment || 0}
                          </p>
                        </div>
                      </div>
                      {(radar.review_signal.top_negative_terms || []).length > 0 && (
                        <div className="flex flex-wrap gap-1">
                          {(radar.review_signal.top_negative_terms || []).slice(0, 5).map((item) => (
                            <span key={item.term} className="px-2 py-0.5 rounded bg-white text-indigo-700 border border-indigo-100 text-[11px]">
                              {item.term} · {item.count}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  )}

                  {radar.missing_data.length > 0 && (
                    <div className="rounded-lg bg-amber-50 border border-amber-200 p-4">
                      <div className="flex items-center gap-2 mb-2">
                        <AlertTriangle size={15} className="text-amber-600" />
                        <h4 className="font-semibold text-amber-800 text-sm">必须补数</h4>
                      </div>
                      <div className="flex flex-wrap gap-1">
                        {radar.missing_data.map((item) => (
                          <span key={item} className="px-2 py-0.5 bg-white border border-amber-100 rounded text-[11px] text-amber-700">{item}</span>
                        ))}
                      </div>
                    </div>
                  )}

                  {radar.competition_evidence && radar.competition_evidence.status !== "missing" && (
                    <div className="rounded-lg border border-emerald-100 bg-emerald-50 p-4">
                      <div className="flex items-center justify-between gap-2 mb-2">
                        <h4 className="font-semibold text-emerald-900 text-sm">真实竞品证据</h4>
                        <span className="text-[11px] text-emerald-700">
                          {radar.competition_evidence.source === "real_competitor_csv" ? "竞品 CSV" : "流量词 CSV"}
                        </span>
                      </div>
                      <p className="text-xs text-emerald-800 leading-relaxed mb-3">
                        {radar.competition_evidence.summary}
                      </p>
                      <div className="grid grid-cols-2 gap-2 text-xs">
                        <div className="rounded bg-white/70 p-2">
                          <p className="text-emerald-600">评论门槛</p>
                          <p className="font-semibold text-emerald-950">
                            {radar.competition_evidence.review_barrier?.level || "UNKNOWN"}
                          </p>
                          <p className="text-emerald-600">
                            中位 {radar.competition_evidence.review_barrier?.median?.toLocaleString() ?? "—"}
                          </p>
                        </div>
                        <div className="rounded bg-white/70 p-2">
                          <p className="text-emerald-600">竞争强度</p>
                          <p className="font-semibold text-emerald-950">
                            {radar.competition_evidence.competition_intensity ?? "—"}
                          </p>
                          <p className="text-emerald-600">
                            低评论 {Math.round((radar.competition_evidence.low_review_ratio || 0) * 100)}%
                          </p>
                        </div>
                      </div>
                      {radar.competition_evidence.reverse_keywords?.items?.length ? (
                        <div className="mt-3 flex flex-wrap gap-1">
                          {radar.competition_evidence.reverse_keywords.items.slice(0, 3).map((item) => (
                            <span key={item.keyword} className="px-2 py-0.5 rounded bg-white text-emerald-700 border border-emerald-100 text-[11px]">
                              {item.keyword} · 搜索量 {item.search_volume != null ? item.search_volume.toLocaleString() : "未知"}
                            </span>
                          ))}
                        </div>
                      ) : null}
                    </div>
                  )}

                  <div className="rounded-lg border border-slate-200 p-4">
                    <h4 className="font-semibold text-slate-800 text-sm mb-2">下一步</h4>
                    <div className="space-y-2">
                      {radar.next_actions.slice(0, 4).map((item, index) => (
                        <div key={item} className="flex items-start gap-2 text-xs text-slate-600">
                          <span className="w-5 h-5 rounded-full bg-primary/10 text-primary flex items-center justify-center shrink-0">{index + 1}</span>
                          <span>{item}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              </div>

              {radar.ai_recommendation?.data?.headline && (
                <div className="mt-4 rounded-lg bg-blue-50 border border-blue-100 p-4">
                  <p className="text-sm font-semibold text-blue-900">AI 选品建议</p>
                  <p className="text-sm text-blue-800 mt-1">{radar.ai_recommendation.data.headline}</p>
                </div>
              )}
            </div>
          )}

          {activeView === "explore" && (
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
                  {score && score.composite_score !== null && score.composite_score !== undefined ? (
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
                          { label: "执行力", value: score.execution_detail_score, conf: score.execution_detail_confidence, icon: <Shield size={14} /> },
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
                      {score?.missing_fields && score.missing_fields.length > 0 && (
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
