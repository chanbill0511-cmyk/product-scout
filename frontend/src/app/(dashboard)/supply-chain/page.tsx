"use client";

import React, { useState, useEffect, useRef } from "react";
import Link from "next/link";
import ProductImage from "@/components/product/ProductImage";
import {useAuthenticatedImage} from "@/hooks/useAuthenticatedImage";
import { apiFetch as fetch, apiRequest, ApiError } from "@/lib/api";
import { DollarSign, Search, Loader2, Truck, Store, Globe, Star, ShoppingCart, Factory, ExternalLink, Shield, Award, CheckCircle, BookmarkPlus, BookmarkCheck, AlertTriangle, Package, PlusCircle, TrendingDown, TrendingUp, EyeOff, Brain, History } from "lucide-react";
import StatCard from "@/components/ui/StatCard";
import CostBar from "@/components/ui/CostBar";
import Tag from "@/components/ui/Tag";
import ErrorState from "@/components/ui/ErrorState";
import AmazonCategorySelect from "@/components/ui/AmazonCategorySelect";
import { resolveOpportunityLocation, sourcingReturnHref } from "@/lib/journeyNavigation";
import { sameOpportunityScope } from "@/lib/opportunityScope";
import { formatProfitMarginPct } from "@/lib/format";
import { evidenceLabel, type FieldEvidence } from "@/lib/fieldEvidence";
import OpportunityAttach from "@/components/candidate/OpportunityAttach";
import SourceCandidate from "@/components/candidate/SourceCandidate";
import SupplyRuntimeSummary, {type ScraperPlans} from "@/components/runtime/SupplyRuntimeSummary";
import ScraperAttempts from "@/components/runtime/ScraperAttempts";
import StartScraperService from "@/components/runtime/StartScraperService";
import { hasReviewableListings } from "@/lib/operations";
import { useAuthStore } from "@/stores/authStore";

interface CostBreakdown {
  selling_price: number; purchase_cost: number; international_shipping: number;
  tariff: number; fba_fulfillment: number; fba_storage: number;
  referral_fee: number; advertising: number; net_profit: number;
  profit_margin: number; profit_margin_pct: number; size_tier: string; hs_code: string;
}

interface Supplier {
  name: string; price_currency?: string | null; offer_id?: string; specs?: Array<{name:string;value:string}>; price_rmb?: number; price_range_rmb?: number[];
  moq: number | null; rating: number;
  monthly_sales: number | null; location: string; supports_oem: boolean;
  // v5.3: 增强字段
  product_url?: string; image_url?: string;
  sales_amount?: number; repurchase_rate?: number;
  is_gold_supplier?: boolean; is_verified?: boolean; is_factory?: boolean;
  certifications?: string[]; years?: number | null; description?: string;
  years_evidence?: {source_type?:"OBSERVED"|"DERIVED";basis?:"reported_years"|"established_year";established_year?:number|null;as_of_year?:number|null;observed_at?:string|null} | null;
  // v5.4: 供应商店铺链接 + 资质标签
  supplier_store_url?: string;
  badges?: string[];
  field_evidence?: Record<string, FieldEvidence>;
  title_match?: {tier:"core"|"boundary"|"weak"|"neutral";source_type:"DERIVED";basis:"title_only"|"title_and_specs";conflicts?:string[]; checks?:Array<{attribute:string;expected:string[];title:string[];detail:string[];conflict:boolean}>;matched:string[];missing:string[];reason_codes:string[]};
  quote_evidence?: {status?: "conflict" | "unverified" | "reviewable" | "listing_only"};
  price_tiers?: {sku_id?: string; quantity: number; unit: string; unit_price: number; currency: string}[];
}

type SiteObservation = {state?: string; stage?: string; observed_at?: string; parsed_cards?: number; observed_cards?: number};
const siteLabels: Record<string, string> = {
  signed_in: "观察到已登录", guest: "观察到游客页面", login_required: "需要登录",
  verification_required: "需要平台验证", unknown: "未知",
};
const historyReasons: Record<string, string> = {
  AUTH_REQUIRED: "需要登录或平台验证", SEARCH_QUERY_UNCONFIRMED: "未确认当前关键词的结果页",
  EMPTY_RESULT: "未取得商品结果", RESULT_NOT_PARSED: "已到结果页，未能读取商品资料",
  PAGE_BUDGET_EXCEEDED: "旧版访问限制", COLLECTION_PAUSED: "连续异常，已自动暂停", TIMEOUT: "采集超时", PROCESS_INTERRUPTED: "服务已中断",
};

interface CapitalPressure {
  first_order_capital_rmb?: number;
  first_order_capital_usd?: number;
  level?: string;
  score?: number;
  reason?: string;
}

function safePriceRmb(s: Supplier): number | null {
  if (typeof s.price_rmb === "number" && !isNaN(s.price_rmb)) return s.price_rmb;
  if (Array.isArray(s.price_range_rmb) && s.price_range_rmb.length > 0) {
    const v = s.price_range_rmb[0];
    if (typeof v === "number" && Number.isFinite(v)) return v;
  }
  return null;
}

function supplierYears(s:Supplier):string {
  const source=s.field_evidence?.years?.source_type || s.years_evidence?.source_type;
  if (s.years == null || (s.years === 0 && source !== "OBSERVED" && source !== "DERIVED")) return "未取得，待核验";
  const label=source === "OBSERVED" ? "直接观察" : source === "DERIVED" ? "依据成立年份推算" : "来源未标注，待核验";
  const e=s.years_evidence;const basis=source === "DERIVED" && e?.established_year != null && e?.as_of_year != null ? `；成立 ${e.established_year} 年，按 ${e.as_of_year} 年计算` : "";
  return `${s.years} 年（${label}${basis}）`;
}

function QuoteEvidence({ supplier }: { supplier: Supplier }) {
  const tiers = supplier.price_tiers || [];
  if (supplier.price_currency === "BRL" || tiers.some(row => row.currency !== "CNY" || !Number.isFinite(row.unit_price))) {
    return <p className="text-xs text-amber-800">币种待核对，不可用作人民币报价。</p>;
  }
  const evidence = supplier.quote_evidence?.status;
  if (evidence === "reviewable" && tiers.length) return <details className="mt-1 text-xs text-slate-700">
    <summary className="cursor-pointer">可核对数量档 · 待供应商确认</summary>
    <ul className="mt-1 list-disc pl-4">{tiers.map(tier => <li key={`${tier.sku_id}:${tier.quantity}`}>
      SKU {tier.sku_id} · {tier.quantity} {tier.unit}起 · ¥{tier.unit_price.toFixed(2)}/{tier.unit}
    </li>)}</ul>
  </details>;
  return <p className="mt-1 text-xs text-slate-600">{evidence === "conflict" || (tiers.length > 0 && !evidence)
    ? "历史或冲突阶梯价 · 须核对 SKU 与数量"
    : "列表价格线索 · 待核对 SKU 与起订量"}</p>;
}

function normalizeImageUrl(url?: string): string {
  const value = (url || "").trim().replace(/^["']|["']$/g, "");
  if (!value || value.startsWith("data:") || value.startsWith("blob:")) return "";
  if (value.startsWith("//")) return `https:${value}`;
  if (value.startsWith("http://")) return `https://${value.slice("http://".length)}`;
  // 1688 CDN 图片必须通过后端代理加载，绕过防盗链 Referer 检查
  if (value.startsWith("https://cbu01.alicdn.com/") || value.startsWith("https://img.1688.com/") || value.startsWith("https://img.alicdn.com/")) {
    return `/api/v1/supply-chain/proxy-image?url=${encodeURIComponent(value)}`;
  }
  return value;
}

function formatSnapshotTime(value?: string | null): string {
  if (!value) return "";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

interface SupplierResult {
  keyword: string; source: string; total_results: number | null; result_count?: number;
  avg_price_rmb?: number; avg_price_usd?: number;
  results: Supplier[]; suppliers?: Supplier[];
  snapshot?: boolean; stale?: boolean;
  snapshot_task_id?: string | null; snapshot_finished_at?: string | null; snapshot_captured_at?: string | null; captured_at?: string | null;
  snapshot_keyword?: string;
  pages_fetched?: number;
  title_match_summary?: {supported:boolean;total:number;core:number;boundary:number;weak:number;neutral:number;note:string;rule_version:string};
  snapshot_diff?: SnapshotDiff;
  data_quality?: {
    score?: number;
    warnings?: string[];
    usable_for_recommendation?: boolean;
    required_coverage?: Record<string, number>;
    useful_coverage?: Record<string, number>;
    identified_offer_count?: number;
    reviewable_quote_count?: number;
  };
  quality_gate?: {
    passed: boolean;
    score?: number;
    warnings?: string[];
  };
  crawl_status?: CrawlStatus;
}

interface CrawlStatus {
  status?: string;
  source?: string;
  mode?: string;
  keyword?: string;
  task_id?: string | null;
  attempts?: number | null;
  max_attempts?: number | null;
  started_at?: string | null;
  finished_at?: string | null;
  captured_at?: string | null;
  error?: string | null;
  quality_score?: number | null;
  result_count?: number | null;
  total_results?: number | null;
  pages_fetched?: number | null;
  warnings?: string[];
  field_coverage?: {
    required?: Record<string, number>;
    useful?: Record<string, number>;
  };
  usable_for_recommendation?: boolean | null;
  recoverable?: boolean;
  cache_hit?: boolean;
  snapshot?: boolean;
  stale?: boolean;
}

interface SnapshotDiff {
  has_previous?: boolean;
  summary?: string;
  previous_task_id?: string;
  previous_finished_at?: string;
  current_total?: number;
  previous_total?: number;
  new_count?: number;
  price_down_count?: number;
  price_up_count?: number;
  moq_changed_count?: number;
  not_seen_count?: number;
  unchanged_count?: number;
  changes?: Array<{
    type: string;
    offer_id?: string;
    title?: string;
    supplier_name?: string;
    old_price?: number | null;
    new_price?: number | null;
    old_moq?: number | null;
    new_moq?: number | null;
    label?: string;
  }>;
}

interface AIAdvisorResult {
  mode: string;
  source?: string;
  model?: string | null;
  confidence?: number;
  warnings?: string[];
  cache_hit?: boolean;
  data: {
    headline: string;
    verdict: "SCALE_READY" | "TEST_SAMPLE" | "WATCH" | "REJECT" | string;
    confidence_note?: string;
    why?: string[];
    supplier_strategy?: {
      recommended_suppliers?: string[];
      questions_to_ask?: string[];
      negotiation_points?: string[];
    };
    product_strategy?: {
      positioning?: string;
      differentiation?: string[];
      pricing_advice?: string;
    };
    risks?: string[];
    next_actions?: string[];
    missing_data?: string[];
    data_warnings?: string[];
    data_confidence?: string;
  };
}

interface AIAdvisorHistoryRecord {
  record_id: string;
  created_at: string;
  mode: string;
  keyword?: string;
  category?: string;
  cache_hit?: boolean;
  source?: string;
  model?: string | null;
  confidence?: number;
  headline?: string;
  verdict?: string;
  summary?: {
    supplier_total?: number;
    quality_score?: number;
    selected_supplier?: string;
    profit_margin_pct?: number;
    opportunity_decision?: string;
    opportunity_score?: number;
  };
  result?: AIAdvisorResult;
}

interface CrawlTask {
  task_id: string;
  status: "pending" | "retrying" | "running" | "succeeded" | "partial" | "failed" | "cancelled" | "interrupted";
  phase?: "queued" | "listing" | "enriching" | "finished";
  progress?: {page?:number|null;pages_completed?:number|null;collected_count?:number|null;identified_count?:number|null;navigation_used?:number|null;navigation_limit?:number|null;rate_wait_seconds?:number;navigation_remaining?:number|null};
  result_available?: boolean;
  completed_reason?: string | null;
  task_type?: "search" | "enrich";
  source_task_id?: string | null;
  selected_offer_id?: string | null;
  enrichment_section?: "detail" | "store" | null;
  attempts?: number;
  max_attempts?: number;
  error?: string | null;
  error_category?: string | null;
  next_retry_at?: string | null;
  quality?: SupplierResult["data_quality"];
}

interface CrawlHistoryRecord {
  task_id: string;
  keyword: string;
  status: CrawlTask["status"];
  page?: number;
  page_size?: number;
  sort?: string;
  created_at?: string | null;
  updated_at?: string | null;
  finished_at?: string | null;
  captured_at?: string | null;
  attempts?: number;
  quality_score?: number | null;
  error?: string | null;
  error_category?: string | null;
  page_observation?: SiteObservation;
  age_hours?: number | null;
  reusable?: boolean;
  result_available?: boolean;
  phase?: CrawlTask["phase"];
  completed_reason?: string | null;
  progress?: CrawlTask["progress"];
  task_type?: CrawlTask["task_type"];
  source_task_id?: string | null;
  selected_offer_id?: string | null;
  enrichment_section?: CrawlTask["enrichment_section"];
}

interface ProfileEnrichmentStatus {
  enabled?: boolean;
  antibot_cooldown_active?: boolean;
  cooldown_remaining_seconds?: number;
  cooldown_seconds?: number;
  last_antibot_at?: number | null;
  last_antibot_url?: string;
  status?: string;
  message?: string;
}

interface FullEstimate {
  keyword: string; category: string;
  supplier_search: SupplierResult; cost_breakdown: CostBreakdown | null;
  recommendation: string;
  opportunity_audit?: {
    record_id: string;
    created_at: string;
    degradation_reasons?: string[];
    missing_dimensions?: string[];
    crawl_status?: string;
    data_quality_score?: number;
  };
  // v5.1: 统一机会评分
  final_opportunity: {
    decision: string; opportunity_score: number; confidence: number;
    summary: string; reason_codes: string[]; score_breakdown: {
      demand: number; competition: number; profit: number; supply_chain: number;
    }; blocking_risks: string[];
    input_quality?: string; supply_chain_status?: string;
    data_completeness?: { score: number; present: number; total: number; missing: string[]; missing_reasons?: string[] };
    input_sources?: Record<string, { label: string; status: string; source: string; value: unknown; missing_reason?: string | null }>;
    input_evidence?: Record<string, { label: string; status: string; source: string; value: unknown; confidence?: number; freshness?: string; missing_reason?: string | null }>;
    evidence_confidence?: number;
    explanation?: {
      headline: string;
      primary_reasons: string[];
      blocking_reasons: string[];
      missing_data: Array<{ key: string; label: string; reason: string; source: string; status: string }>;
      next_actions: string[];
      confidence_warning?: string | null;
    };
  } | null;
  // v5.0: 供应商选择详情
  selected_supplier: {
    name: string | null; price_rmb: number; moq: number;
    quality_score: number; price_confidence: number; effective_confidence?: number;
    capital_pressure?: CapitalPressure;
    field_coverage?: { score?: number; present?: string[]; missing?: string[] };
    selection_status?: string;
    selection_audit?: { reason?: string; sample_confidence_cap?: number; eligible_count?: number; total_suppliers?: number };
    data_quality_score?: number; data_quality_usable?: boolean; data_quality_warnings?: string[];
    risk_flags: string[]; reason_codes: string[]; selection_reason: string;
  } | null;
  supplier_scoring: Array<{
    name: string; price_rmb: number; quality_score: number;
    price_confidence: number; risk_flags: string[]; reason_codes: string[];
    capital_pressure?: CapitalPressure;
    excluded_reason: string | null;
  }>;
}

function crawlStatusLabel(status?: CrawlStatus): string {
  if (!status) return "未知";
  if (status.mode === "mock_fallback" || status.status === "mock_fallback") return "模拟";
  if (status.status === "partial") return "部分完成";
  if (status.status === "cancelled") return "已取消";
  if (status.status === "interrupted") return "已中断";
  if (status.status === "failed" || status.status === "error") return "失败";
  if (status.status === "retrying") return "重试中";
  if (status.status === "running" || status.status === "pending") return "采集中";
  if (status.status === "empty") return "空结果";
  if(status.status === "succeeded" || status.status === "success")return "采集完成";
  if(status.cache_hit)return "缓存";
  if(status.snapshot || status.mode === "snapshot")return "快照";
  return "未知";
}

function crawlStatusColor(status?: CrawlStatus): "primary" | "success" | "warning" | "danger" | "slate" {
  if (!status) return "slate";
  if (status.status === "failed" || status.status === "error") return "danger";
  if (status.snapshot || status.stale || status.cache_hit || status.mode === "mock_fallback" || status.status === "mock_fallback") return "warning";
  if (["empty","partial","cancelled","interrupted"].includes(status.status || "")) return "warning";
  if (status.status === "succeeded" || status.status === "success") return "success";
  return "slate";
}

function crawlStatusStatColor(status?: CrawlStatus): "primary" | "success" | "warning" | "danger" | "ai" {
  const color = crawlStatusColor(status);
  return color === "slate" ? "ai" : color;
}

function CrawlStatusStrip({ status }: { status?: CrawlStatus }) {
  if (!status) return null;
  const warnings = status.warnings?.filter(Boolean) ?? [];
  const finishedAt = status.finished_at ? formatSnapshotTime(status.finished_at) : "";
  const attempts = status.attempts != null
    ? status.max_attempts != null ? `${status.attempts}/${status.max_attempts}` : `${status.attempts}`
    : "";

  return (
    <div className="bg-white border border-slate-200 rounded-xl px-4 py-3">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Tag color={crawlStatusColor(status)}>{crawlStatusLabel(status)}</Tag>
        {status.quality_score != null && <Tag color="slate">质量 {status.quality_score}/100</Tag>}
        {status.result_count != null && <Tag color="slate">入库 {status.result_count}</Tag>}
        {status.total_results != null && <Tag color="slate">搜索 {status.total_results}</Tag>}
        {status.pages_fetched != null && status.pages_fetched > 1 && <Tag color="primary">翻页 {status.pages_fetched}</Tag>}
        {attempts && <Tag color="slate">尝试 {attempts}</Tag>}
        {finishedAt && <Tag color="slate">{finishedAt}</Tag>}
        {status.task_id && <Tag color="slate">任务 {status.task_id}</Tag>}
        {status.recoverable === false && <Tag color="danger">不可恢复</Tag>}
        {warnings.slice(0, 3).map((warning, index) => (
          <Tag key={`${warning}-${index}`} color={warning === "MOCK_DATA" ? "warning" : "slate"}>{qualityWarning(warning)}</Tag>
        ))}
      </div>
      {status.error && (
        <div className="mt-2 text-xs text-amber-700">{status.error}</div>
      )}
    </div>
  );
}

function SnapshotDiffPanel({ diff }: { diff?: SnapshotDiff }) {
  if (!diff || !diff.has_previous) return null;
  const stats = [
    { label: "新增", value: diff.new_count ?? 0, color: "success" as const, icon: PlusCircle },
    { label: "降价", value: diff.price_down_count ?? "未知", color: "success" as const, icon: TrendingDown },
    { label: "涨价", value: diff.price_up_count ?? "未知", color: "warning" as const, icon: TrendingUp },
    { label: "本次未出现", value: diff.not_seen_count ?? 0, color: "slate" as const, icon: EyeOff },
  ];
  const changes = (diff.changes ?? []).slice(0, 6);

  return (
    <div className="bg-white border border-slate-200 rounded-xl p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="text-sm font-semibold text-slate-900">同条件快照变化</div>
          <div className="text-xs text-slate-500 mt-1">
            {diff.summary || "已与上一快照对比"}
            {diff.previous_finished_at ? ` · 上次 ${formatSnapshotTime(diff.previous_finished_at)}` : ""}
          </div>
        </div>
        <Tag color="primary">当前 {diff.current_total ?? "—"} / 上次 {diff.previous_total ?? "—"}</Tag>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mt-4">
        {stats.map(({ label, value, color, icon: Icon }) => (
          <div key={label} className="border border-slate-100 rounded-lg px-3 py-2 flex items-center gap-2">
            <Icon size={15} className={color === "success" ? "text-emerald-600" : color === "warning" ? "text-amber-600" : "text-slate-500"} />
            <div>
              <div className="text-xs text-slate-400">{label}</div>
              <div className="text-sm font-semibold text-slate-900">{value}</div>
            </div>
          </div>
        ))}
      </div>
      {changes.length > 0 && (
        <div className="mt-4 space-y-2">
          {changes.map((change, index) => (
            <div key={`${change.offer_id || change.title || index}-${change.type}`} className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
              <Tag color={change.type === "price_up" ? "warning" : change.type === "not_seen_this_run" ? "slate" : "success"}>
                {change.label || change.type}
              </Tag>
              <span className="font-medium text-slate-800 truncate max-w-[360px]">{change.title || change.supplier_name || change.offer_id || "未知商品"}</span>
              {change.old_price != null && change.new_price != null && (
                <span>¥{change.old_price} → ¥{change.new_price}</span>
              )}
              {change.old_moq != null && change.new_moq != null && change.old_moq !== change.new_moq && (
                <span>MOQ {change.old_moq} → {change.new_moq}</span>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function verdictColor(verdict?: string): "success" | "warning" | "danger" | "slate" {
  if (verdict === "SCALE_READY" || verdict === "TEST_SAMPLE") return "success";
  if (verdict === "REJECT") return "danger";
  if (verdict === "WATCH") return "warning";
  return "slate";
}

function AIAdvisorPanel({ brief }: { brief?: AIAdvisorResult | null }) {
  if (!brief?.data) return null;
  const data = brief.data;
  return (
    <div className="bg-white border border-slate-200 rounded-xl p-5">
      <div className="flex flex-wrap items-start justify-between gap-3 mb-4">
        <div>
          <h3 className="font-semibold text-slate-900 flex items-center gap-2">
            <Brain size={18} className="text-primary" />
            AI 选品建议
          </h3>
          <p className="text-sm text-slate-600 mt-1">{data.headline}</p>
        </div>
        <div className="flex flex-wrap gap-2 justify-end">
          <Tag color={verdictColor(data.verdict)}>{data.verdict}</Tag>
          <Tag color={brief.source === "ai" ? "success" : "warning"}>置信度 {Math.round((brief.confidence ?? 0) * 100)}%</Tag>
          {brief.cache_hit && <Tag color="slate">缓存</Tag>}
        </div>
      </div>
      {data.confidence_note && (
        <div className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded-lg p-2 mb-4">
          {data.confidence_note}
        </div>
      )}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-sm">
        <div>
          <div className="text-xs font-medium text-slate-400 mb-2">判断依据</div>
          <div className="space-y-1.5">
            {(data.why || []).slice(0, 5).map((item, i) => (
              <div key={i} className="text-slate-600 flex items-start gap-2"><span className="text-primary mt-0.5">•</span><span>{item}</span></div>
            ))}
          </div>
        </div>
        <div>
          <div className="text-xs font-medium text-slate-400 mb-2">下一步动作</div>
          <div className="space-y-1.5">
            {(data.next_actions || []).slice(0, 5).map((item, i) => (
              <div key={i} className="text-slate-600 flex items-start gap-2"><span className="text-emerald-500 mt-0.5">•</span><span>{item}</span></div>
            ))}
          </div>
        </div>
        <div>
          <div className="text-xs font-medium text-slate-400 mb-2">供应商策略</div>
          <div className="space-y-1.5">
            {(data.supplier_strategy?.questions_to_ask || []).slice(0, 4).map((item, i) => (
              <div key={i} className="text-slate-600 flex items-start gap-2"><span className="text-amber-500 mt-0.5">•</span><span>{item}</span></div>
            ))}
          </div>
        </div>
        <div>
          <div className="text-xs font-medium text-slate-400 mb-2">产品打法</div>
          <p className="text-slate-700 mb-2">{data.product_strategy?.positioning || "—"}</p>
          <div className="flex flex-wrap gap-1.5">
            {(data.product_strategy?.differentiation || []).slice(0, 4).map((item, i) => <Tag key={i} color="slate">{item}</Tag>)}
          </div>
        </div>
      </div>
      {(data.risks?.length || data.missing_data?.length) ? (
        <div className="mt-4 pt-4 border-t border-slate-100 grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
          <div>
            <div className="font-medium text-slate-500 mb-2">风险提醒</div>
            {(data.risks || []).slice(0, 4).map((item, i) => <div key={i} className="text-slate-500 mb-1">{item}</div>)}
          </div>
          <div>
            <div className="font-medium text-slate-500 mb-2">缺失数据</div>
            {(data.missing_data || []).slice(0, 4).map((item, i) => <div key={i} className="text-slate-500 mb-1">{item}</div>)}
          </div>
        </div>
      ) : null}
    </div>
  );
}

function AIHistoryPanel({
  records,
  loading,
  onUse,
}: {
  records: AIAdvisorHistoryRecord[];
  loading: boolean;
  onUse: (record: AIAdvisorHistoryRecord) => void;
}) {
  return (
    <div className="bg-white border border-slate-200 rounded-xl p-4">
      <div className="flex items-center justify-between gap-3 mb-3">
        <h3 className="font-semibold text-slate-900 flex items-center gap-2">
          <History size={18} className="text-primary" />
          AI 建议历史
        </h3>
        {loading && <Loader2 size={16} className="animate-spin text-primary" />}
      </div>
      {records.length === 0 && !loading ? (
        <div className="text-sm text-slate-400 py-4 text-center">暂无历史记录</div>
      ) : (
        <div className="space-y-2 max-h-80 overflow-auto">
          {records.map(record => (
            <button
              key={record.record_id}
              onClick={() => onUse(record)}
              className="w-full text-left rounded-lg border border-slate-100 bg-slate-50 hover:bg-primary-50 hover:border-primary/20 transition p-3"
            >
              <div className="flex flex-wrap items-center gap-2">
                <Tag color={record.mode === "full_chain" ? "primary" : "slate"}>{record.mode === "full_chain" ? "全链路" : "供应链"}</Tag>
                <Tag color={verdictColor(record.verdict)}>{record.verdict || "—"}</Tag>
                <span className="text-xs text-slate-400">{formatSnapshotTime(record.created_at)}</span>
                {record.cache_hit && <Tag color="slate">缓存</Tag>}
              </div>
              <div className="text-sm font-medium text-slate-800 mt-2 line-clamp-1">{record.headline || record.result?.data?.headline || "AI 建议"}</div>
              <div className="text-xs text-slate-500 mt-1 flex flex-wrap gap-2">
                {record.keyword && <span>{record.keyword}</span>}
                {record.summary?.selected_supplier && <span>供应商: {record.summary.selected_supplier}</span>}
                {record.summary?.profit_margin_pct != null && <span>利润率: {record.summary.profit_margin_pct}%</span>}
                {record.confidence != null && <span>置信度 {Math.round(record.confidence * 100)}%</span>}
              </div>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function OpportunityAuditPanel({ fe }: { fe: FullEstimate }) {
  const audit = fe.opportunity_audit;
  if (!audit) return null;
  const missing = audit.missing_dimensions ?? fe.final_opportunity?.data_completeness?.missing ?? [];
  const degradation = audit.degradation_reasons ?? [];

  return (
    <div className="bg-white rounded-xl border border-slate-200 p-6">
      <div className="flex items-start justify-between gap-3 mb-4">
        <div>
          <h3 className="font-semibold text-slate-900">评分审计</h3>
          <div className="text-xs text-slate-400 mt-1">
            {audit.record_id} · {formatSnapshotTime(audit.created_at) || audit.created_at}
          </div>
        </div>
        <Tag color={audit.crawl_status === "mock_fallback" ? "warning" : audit.crawl_status === "failed" ? "danger" : "success"}>
          {audit.crawl_status || "recorded"}
        </Tag>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-sm">
        <div className="rounded-lg border border-slate-100 p-3">
          <div className="text-xs text-slate-400">最终决策</div>
          <div className="font-medium text-slate-900 mt-1">{fe.final_opportunity?.decision ?? "—"}</div>
        </div>
        <div className="rounded-lg border border-slate-100 p-3">
          <div className="text-xs text-slate-400">机会分</div>
          <div className="font-medium text-slate-900 mt-1">{fe.final_opportunity?.opportunity_score ?? "—"}/100</div>
        </div>
        <div className="rounded-lg border border-slate-100 p-3">
          <div className="text-xs text-slate-400">采集质量</div>
          <div className="font-medium text-slate-900 mt-1">{audit.data_quality_score != null ? `${audit.data_quality_score}/100` : "—"}</div>
        </div>
      </div>
      {missing.length > 0 && (
        <div className="mt-4">
          <div className="text-xs font-medium text-amber-700 mb-2">缺失证据</div>
          <div className="flex flex-wrap gap-1.5">
            {missing.map((item, index) => (
              <Tag key={`${item}-${index}`} color="warning">{item}</Tag>
            ))}
          </div>
        </div>
      )}
      {degradation.length > 0 && (
        <div className="mt-4">
          <div className="text-xs font-medium text-slate-700 mb-2">降级原因</div>
          <div className="space-y-1">
            {degradation.map((reason, index) => (
              <div key={`${reason}-${index}`} className="text-xs text-slate-500 flex items-start gap-1.5">
                <span className="text-amber-500 mt-0.5">•</span>
                <span>{reason}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function SupplierCard({ s, keyword, captureTaskId, allowCandidate = false, onAddToLibrary, onEnrich, detailResult, storeResult, enrichBusy, plans }: { s: Supplier; keyword: string; captureTaskId?: string | null; allowCandidate?: boolean; onAddToLibrary?: (supplier: Supplier) => void; onEnrich?: (section:"detail"|"store")=>void; detailResult?:EnrichmentRecord; storeResult?:EnrichmentRecord; enrichBusy?:boolean; plans?:ScraperPlans|null }) {
  const price = safePriceRmb(s);
  const [added, setAdded] = useState(false);
  const [adding, setAdding] = useState(false);
  const [addError, setAddError] = useState("");
  const [imgError, setImgError] = useState(false);
  const token = useAuthStore((st) => st.token);
  const imageUrl = normalizeImageUrl(s.image_url);
  const {url:renderedImageUrl,ref:imageRef} = useAuthenticatedImage(allowCandidate ? "" : imageUrl);
  const handleAddToLibrary = async () => {
    if (adding || added) return;
    setAdding(true);
    setAddError("");
    try {
      const headers: Record<string, string> = { "Content-Type": "application/json" };
      if (token) headers["Authorization"] = `Bearer ${token}`;
      const res = await fetch("/api/v1/library/add-supplier", {
        method: "POST",
        headers,
        body: JSON.stringify({
          name: s.name,
          price_rmb: price,
          price_range_rmb: s.price_range_rmb,
          moq: s.moq,
          rating: s.rating,
          monthly_sales: s.monthly_sales,
          location: s.location,
          years: s.years,
          supports_oem: s.supports_oem,
          is_gold_supplier: s.is_gold_supplier,
          is_verified: s.is_verified,
          is_factory: s.is_factory,
          certifications: s.certifications,
          product_url: s.product_url,
          image_url: imageUrl,
          supplier_store_url: s.supplier_store_url,
          description: s.description,
          sales_amount: s.sales_amount,
          repurchase_rate: s.repurchase_rate,
          keyword: keyword,
        }),
      });
      const data = await res.json();
      if (data.success) {
        setAdded(true);
        setTimeout(() => setAdded(false), 3000);
      } else {
        setAddError(data.detail || data.message || "添加失败");
      }
    } catch (e: any) {
      setAddError(e?.message || "网络错误");
    }
    setAdding(false);
  };

  // 合并所有 badges：certifications + badges 数组
  const allBadges: string[] = [
    ...(s.certifications || []),
    ...(s.badges || []),
  ];

  // 价格范围显示
  const priceDisplay = (() => {
    if (allowCandidate && s.price_currency !== "CNY") return s.price_currency === "BRL" ? "R$ 巴西雷亚尔，未换算" : "币种待核对";
    if (price == null) return "—";
    if (Array.isArray(s.price_range_rmb) && s.price_range_rmb.length >= 2) {
      const min = s.price_range_rmb[0];
      const max = s.price_range_rmb[1];
      if (min != null && max != null && min !== max) {
        return `¥${min} - ¥${max}`;
      }
    }
    return `¥${price}`;
  })();

  return (
    <div className="flex gap-4 border-b border-slate-200 bg-white p-4 transition hover:bg-primary-50 group">
      {allowCandidate ? <ProductImage source="1688" url={s.image_url} title={s.description || s.name} className="h-20 w-20" detail /> : <div ref={imageRef} className="shrink-0 w-20 h-20 bg-slate-200 rounded-lg overflow-hidden flex items-center justify-center">
        {renderedImageUrl && !imgError ? (
          <img
            src={renderedImageUrl}
            alt={s.description || s.name}
            className="w-full h-full object-cover"
            referrerPolicy="no-referrer"
            loading="lazy"
            onError={(e) => {
              setImgError(true);
            }}
          />
        ) : (
          <span className="px-2 text-center text-xs text-slate-600">{imgError ? "原图暂不可用" : "暂无原图"}</span>
        )}
      </div>}

      {/* ── 中间：商品信息 + 供应商信息 ── */}
      <div className="flex-1 min-w-0">
        {/* 商品标题（可点击 → 1688 详情页） */}
        {s.product_url ? (
          <a
            href={s.product_url}
            target="_blank"
            rel="noopener noreferrer"
            className="font-medium text-slate-800 hover:text-primary transition line-clamp-1 flex items-center gap-1"
            title={s.description || s.name}
          >
            {s.description || s.name}
            <ExternalLink size={12} className="opacity-0 group-hover:opacity-100 transition shrink-0" />
          </a>
        ) : (
          <span className="font-medium text-slate-800 line-clamp-1" title={s.description || s.name}>
            {s.description || s.name}
          </span>
        )}

        {s.title_match && s.title_match.tier !== "neutral" && <details className="mt-1 text-xs text-slate-600">
          <summary className="cursor-pointer text-amber-800">{s.title_match.conflicts?.length ? "标题与详情存在冲突" : s.title_match.tier === "core" ? "关键条件匹配" : "待核对"} · 查看依据</summary>
          {s.title_match.conflicts?.map(conflict => <p className="mt-1 text-red-700" key={conflict}>{conflict}</p>)}
          <p>已出现：{s.title_match.matched.join("、") || "暂无"}</p>
          {!!s.title_match.missing.length && <p>待核对：{s.title_match.missing.join("、")}</p>}
          <table className="mt-2 w-full text-left"><thead><tr><th>核对项</th><th>搜索要求</th><th>标题</th><th>详情</th></tr></thead>
            <tbody>{s.title_match.checks?.map(row => <tr key={row.attribute} className={row.conflict ? "text-red-700" : ""}>
              <th>{row.attribute}</th><td>{row.expected.join("、") || "未指定"}</td><td>{row.title.join("、") || "未知"}</td><td>{row.detail.join("、") || "未知"}</td>
            </tr>)}</tbody></table>
        </details>}

        {/* 价格 + 销量指标 */}
        <div className="flex items-center gap-3 mt-1.5 text-sm flex-wrap">
          <span className="font-bold text-primary">{priceDisplay} <span className="text-xs font-normal">{evidenceLabel(s.field_evidence?.price_rmb)}</span></span>
          <span className="text-slate-400">|</span>
          <span className="text-slate-500 flex items-center gap-1">
            <ShoppingCart size={12} />MOQ: {s.moq ?? "未取得，待核验"}（{evidenceLabel(s.field_evidence?.moq)}）
          </span>
          {s.monthly_sales != null && s.monthly_sales > 0 && (
            <>
              <span className="text-slate-400">|</span>
              <span className="text-slate-500">月销 {s.monthly_sales.toLocaleString()}（{evidenceLabel(s.field_evidence?.monthly_sales)}）</span>
            </>
          )}
        </div>

        {/* 复购率 + 所在地 */}
        <div className="flex items-center gap-3 mt-1 text-xs text-slate-400 flex-wrap">
          {s.repurchase_rate != null && s.repurchase_rate > 0 && (
            <span>复购率 {(s.repurchase_rate * 100).toFixed(0)}%</span>
          )}
          {s.repurchase_rate != null && s.repurchase_rate > 0 && s.location && (
            <span>|</span>
          )}
          {s.location && <span className="flex items-center gap-0.5"><Factory size={10} />{s.location}</span>}
        </div>

        {allowCandidate && ((captureTaskId && s.offer_id) || s.product_url) ? <SourceCandidate compact observedSpecs={Array.isArray(s.specs) ? s.specs.filter(item => item && typeof item.name === "string" && typeof item.value === "string") : []} fallbackUrl={s.product_url} initialName={s.description || s.name} initialSource={captureTaskId && s.offer_id ? {kind:"CAPTURE",capture_task_id:captureTaskId,offer_id:s.offer_id} : {kind:"OFFER_URL",url:s.product_url!}} /> : null}
        {allowCandidate && ((captureTaskId && s.offer_id) || s.product_url) && <OpportunityAttach captureTaskId={captureTaskId} detailTaskId={detailResult?.status === "succeeded" ? detailResult.taskId : undefined} offerId={s.offer_id} url={s.product_url} />}
        {onEnrich && <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 p-3"><p className="text-xs text-slate-600">按需补充当前商品；结果作为独立任务保存，不改变原始列表。达到访问频率时自动排队。</p><div className="mt-2 flex flex-wrap gap-2"><button type="button" onClick={()=>onEnrich("detail")} disabled={enrichBusy} className="rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-700 disabled:opacity-50">补充商品详情（最多 {plans?.detail_max ?? 1} 页）</button><button type="button" onClick={()=>onEnrich("store")} disabled={enrichBusy} className="rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-700 disabled:opacity-50">补充店铺资料（最多 {plans?.store_max ?? 2} 页）</button></div>{detailResult && <div className="mt-2 text-xs text-slate-600"><p className="font-medium">独立详情结果 · {crawlStatusLabel({status:detailResult.status})}</p><p>MOQ：{detailResult.item.moq ?? "未取得，待核验"}（{evidenceLabel(detailResult.item.field_evidence?.moq)}） · 价格：{detailResult.item.price_rmb == null ? "未取得" : `¥${detailResult.item.price_rmb}`}（{evidenceLabel(detailResult.item.field_evidence?.price_rmb)}）</p>{detailResult.item.specs?.length ? <p>规格：{detailResult.item.specs.map(x=>`${x.name}：${x.value}`).join("；")}</p> : null}</div>}{storeResult && <div className="mt-2 text-xs text-slate-600"><p className="font-medium">独立店铺结果 · {crawlStatusLabel({status:storeResult.status})}</p><p>店铺：{storeResult.item.name || "未取得"} · 来源报告年限：{supplierYears(storeResult.item)}</p></div>}</div>}
        {/* ── 分隔线 ── */}
        <div className="border-t border-slate-200 my-2" />

        {/* 供应商名称（可点击 → 店铺） */}
        <div className="flex items-center gap-2 flex-wrap">
          {s.supplier_store_url ? (
            <a
              href={s.supplier_store_url}
              target="_blank"
              rel="noopener noreferrer"
              className="text-sm font-medium text-slate-700 hover:text-primary transition flex items-center gap-1"
            >
              <Store size={12} />
              {s.name}
              <ExternalLink size={10} className="opacity-0 group-hover:opacity-100 transition" />
            </a>
          ) : (
            <span className="text-sm font-medium text-slate-700 flex items-center gap-1">
              <Store size={12} />
              {s.name}
            </span>
          )}

          {/* 评分 */}
          {s.rating > 0 && (
            <span className="text-amber-500 text-xs flex items-center gap-0.5">
              <Star size={12} fill="currentColor" />{s.rating}
            </span>
          )}

          {/* 来源报告年限 */}
          <span className="text-xs text-slate-500">来源报告年限：{supplierYears(s)}</span>

          {/* 资质标签 */}
          {s.is_gold_supplier && <Tag color="warning" size="sm"><Award size={10} className="inline mr-0.5" />实力商家</Tag>}
          {s.is_verified && <Tag color="success" size="sm"><CheckCircle size={10} className="inline mr-0.5" />认证</Tag>}
          {s.is_factory && <Tag color="slate" size="sm"><Factory size={10} className="inline mr-0.5" />工厂</Tag>}
          {s.supports_oem && <Tag color="success" size="sm">OEM</Tag>}
        </div>

        {/* badges 行 */}
        {allBadges.length > 0 && (
          <div className="flex flex-wrap gap-1 mt-1.5">
            {allBadges.slice(0, 6).map((badge, i) => {
              // 颜色映射
              const colorClass = badge.includes("实力") || badge.includes("金冠") || badge.includes("金牌")
                ? "bg-amber-50 text-amber-700 border-amber-200"
                : badge.includes("品质") || badge.includes("保障") || badge.includes("认证")
                ? "bg-green-50 text-green-700 border-green-200"
                : badge.includes("工厂") || badge.includes("源头")
                ? "bg-blue-50 text-blue-700 border-blue-200"
                : "bg-slate-50 text-slate-600 border-slate-200";
              return (
                <span key={i} className={`text-[10px] px-1.5 py-0.5 rounded border ${colorClass}`}>
                  {badge}
                </span>
              );
            })}
          </div>
        )}
      </div>

      {/* ── 右侧：价格汇总 + 操作按钮 ── */}
      <div className="flex items-center gap-3 ml-2 shrink-0 relative">
        <div className="text-right">
          <div className="font-bold text-primary text-lg">
            {price != null ? `¥${price}` : "—"}
          </div>
          <div className="text-xs text-slate-400">人民币报价，换算需提供汇率依据</div>
        </div>
        <button
          onClick={handleAddToLibrary}
          disabled={adding || price == null || !s.field_evidence?.price_rmb?.is_scoring_eligible}
          className={`p-2 rounded-lg transition disabled:opacity-40 disabled:cursor-not-allowed ${
            added ? "bg-green-100 text-green-600" : "bg-slate-200 text-slate-500 hover:bg-primary hover:text-white"
          }`}
          title={added ? "已添加" : !s.field_evidence?.price_rmb?.is_scoring_eligible ? "报价来源未通过核验，不能归档" : "加入选品库"}
        >
          {added ? <BookmarkCheck size={16} /> : adding ? <Loader2 size={16} className="animate-spin" /> : <BookmarkPlus size={16} />}
        </button>
        {addError && (
          <span className="text-[10px] text-red-500 absolute right-0 -bottom-4 whitespace-nowrap">{addError}</span>
        )}
      </div>
    </div>
  );
}

type FindSupplyContext = {
  opportunityId: string;
  asin: string;
  title: string;
  image?: string;
  versionId: string;
  specs?: string;
};

type TabKey = "calc" | "supplier1688" | "supplierAlibaba" | "full";
type EnrichmentTarget={sourceTaskId:string;offerId:string;section:"detail"|"store"};
type EnrichmentRecord={item:Supplier;section:"detail"|"store";taskId:string;status:CrawlTask["status"]};
const enrichmentKey=(target:EnrichmentTarget)=>`${target.sourceTaskId}:${target.offerId}:${target.section}`;

function scraperFailure(error: unknown, fallback:string):{code:string|null;message:string} {
  const payload=error instanceof ApiError ? error.detail as any : error as any;
  const detail=payload?.detail;
  return {code:typeof payload?.error === "string" ? payload.error : typeof detail?.code === "string" ? detail.code : null,
    message:typeof payload?.message === "string" ? payload.message : typeof detail?.message === "string" ? detail.message : error instanceof Error && error.message !== "[object Object]" ? error.message : fallback};
}
const SCRAPER_SETTINGS_CODES = new Set(["INTEGRATION_DISABLED","SCRAPER_DISABLED","PAGE_BUDGET_EXCEEDED","TASK_PAGE_LIMIT","LISTING_PAGE_LIMIT"]);
const crawlReason=(code:string|null|undefined)=>({page_limit:"已完成本次设置的列表页数",target_reached:"已达到本次目标商品数",empty_page:"后续列表页为空",no_new_items:"后续列表页没有新商品",short_page:"当前列表页商品少于一页",IN_PROGRESS:"列表仍在采集中",PAGE_BUDGET_EXCEEDED:"旧版访问限制",COLLECTION_PAUSED:"连续采集异常，已自动暂停 5 分钟",TASK_PAGE_LIMIT:"已达到单任务访问上限",LISTING_PAGE_LIMIT:"已达到本次列表页上限",TIMEOUT:"采集等待超时",AUTH_REQUIRED:"需要登录验证或仍在冷却",CANCELLED:"任务已取消",PROCESS_INTERRUPTED:"任务中断",ANTI_BOT:"需要登录或平台验证",BROWSER_NOT_READY:"采集浏览器未就绪",NETWORK_ERROR:"采集网络请求失败",SCRAPER_DISABLED:"采集器策略已关闭",CRAWLER_BUSY:"采集器正在处理其他任务",INTERNAL_ERROR:"采集程序异常",COLLECTION_FAILED:"采集未完成"} as Record<string,string>)[code || ""] || (code ? `采集已停止（${code}）` : "停止原因未标注");
function qualityWarning(code:string){return ({NO_PRODUCTS:"未取得商品",LOW_OFFER_ID_COVERAGE:"商品标识不足",LOW_PRICE_COVERAGE:"价格覆盖不足",LOW_SUPPLIER_COVERAGE:"供应商信息不足",LOW_IMAGE_COVERAGE:"图片覆盖不足",LOW_MOQ_COVERAGE:"部分起订量未取得，待核验",LOW_SUPPLIER_YEARS_COVERAGE:"部分来源报告年限未取得，待核验",LOW_FACTORY_VERIFIED_COVERAGE:"工厂资质未充分核验",LOW_SALES_VOLUME_COVERAGE:"销量数据不足",DETAIL_ANTI_BOT:"详情访问需要验证",STORE_PROFILE_ANTI_BOT:"店铺资料访问需要验证",DATA_QUALITY_LOW:"数据尚不足以支持正式推荐",MOCK_DATA:"模拟数据"} as Record<string,string>)[code] || code;}

export default function SupplyChainPage() {
  const [activeTab, setActiveTab] = useState<TabKey>("supplier1688");
  const [category, setCategory] = useState("kitchen_dining");
  const [sellingPrice, setSellingPrice] = useState(29.99);
  const [purchasePriceRmb, setPurchasePriceRmb] = useState(0);
  const [weight, setWeight] = useState(0.5);
  const [dims, setDims] = useState({ l: 8, w: 4, h: 2 });
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<{ breakdown: CostBreakdown; suppliers: Supplier[]; recommendation?: string } | null>(null);
  const [candidateId, setCandidateId] = useState("");
  const [findContext, setFindContext] = useState<FindSupplyContext | null>(null);
  const [findContextError, setFindContextError] = useState("");
  const [searchKeyword, setSearchKeyword] = useState("");
  const [searchLoading, setSearchLoading] = useState(false);
  const [supplierResults, setSupplierResults] = useState<SupplierResult | null>(null);
  const [titleFilter,setTitleFilter]=useState<{key:string;value:"core"|"all"}|null>(null);
  const [resultTaskId,setResultTaskId]=useState<string|null>(null);
  const [retainedCheckpointTaskId,setRetainedCheckpointTaskId]=useState<string|null>(null);
  const [fullEstimateResult, setFullEstimateResult] = useState<FullEstimate | null>(null);
  const [fullEstimateLoading, setFullEstimateLoading] = useState(false);
  const [aiBrief, setAiBrief] = useState<AIAdvisorResult | null>(null);
  const [aiBriefLoading, setAiBriefLoading] = useState(false);
  const [aiHistory, setAiHistory] = useState<AIAdvisorHistoryRecord[]>([]);
  const [aiHistoryLoading, setAiHistoryLoading] = useState(false);
  const [showAiHistory, setShowAiHistory] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [errorCode, setErrorCode] = useState<string | null>(null);
  const [scraperOnline, setScraperOnline] = useState<boolean | null>(null);
  const [profileEnrichment, setProfileEnrichment] = useState<ProfileEnrichmentStatus | null>(null);
  const [detailEnrichment, setDetailEnrichment] = useState<ProfileEnrichmentStatus | null>(null);
  const [showFilters, setShowFilters] = useState(false);
  const [crawlHistory, setCrawlHistory] = useState<CrawlHistoryRecord[]>([]);
  const [crawlHistoryLoading, setCrawlHistoryLoading] = useState(false);
  const [historyDetailLoading, setHistoryDetailLoading] = useState<string | null>(null);
  const historySelectionRef = useRef<string | null>(null);
  const historyTaskDetailsRef=useRef<Record<string,Partial<CrawlHistoryRecord>>>({});
  const [showCrawlHistory, setShowCrawlHistory] = useState(false);
  const [historyNotice, setHistoryNotice] = useState<string | null>(null);

  // 筛选状态
  const [filters, setFilters] = useState({
    price_min: '' as string,
    price_max: '' as string,
    net_type: '' as string,      // ''=全部 '1'=现货 '11'=加工定制
    tags: [] as string[],        // 'new_product','yanxuan'
    sort: 'default' as string,
    prov: '' as string,
    city: '' as string,
  });
  const [browserReady, setBrowserReady] = useState<boolean | null>(null);
  const [scraperRestarting, setScraperRestarting] = useState(false);
  const [loginOpening, setLoginOpening] = useState(false);
  const [scraperError, setScraperError] = useState("");
  const [scraperErrorCode, setScraperErrorCode] = useState<string | null>(null);
  const [cacheRefreshed, setCacheRefreshed] = useState(false);
  const [crawlTask, setCrawlTask] = useState<CrawlTask | null>(null);
  const [activeTaskId, setActiveTaskId] = useState<string | null>(null);
  const [enrichments,setEnrichments]=useState<Record<string,EnrichmentRecord>>({});
  const activeEnrichmentRef=useRef<EnrichmentTarget|null>(null);
  const enrichmentRequestRef=useRef<(EnrichmentTarget & {requestId:string})|null>(null);
  const [scraperPlans,setScraperPlans]=useState<ScraperPlans|null>(null);
  const [budgetRefresh,setBudgetRefresh]=useState(0);
  const [maxPages,setMaxPages]=useState("1");
  const [targetResults,setTargetResults]=useState("40");
  const activeTaskRef = useRef<string | null>(null);
  const [taskWaitPaused, setTaskWaitPaused] = useState(false);
  const pollTokenRef = useRef(0);
  const lastNavigationUsedRef = useRef<number | null>(null);
  const checkpointTaskIdsRef = useRef(new Set<string>());

  const refreshProfileEnrichmentStatus = async () => {
    try {
      const [profileRes, detailRes] = await Promise.all([
        fetch("/api/v1/supply-chain/scraper-profile-status"),
        fetch("/api/v1/supply-chain/scraper-detail-status"),
      ]);
      const profileData = await profileRes.json();
      const detailData = await detailRes.json();
      if (profileData.success && profileData.data) setProfileEnrichment(profileData.data);
      if (detailData.success && detailData.data) setDetailEnrichment(detailData.data);
    } catch {
      // 状态提示不影响主搜索
    }
  };

  const resetProfileEnrichment = async () => {
    try {
      const res = await fetch("/api/v1/supply-chain/scraper-profile-reset", { method: "POST" });
      const data = await res.json();
      if (data.success && data.data) {
        setProfileEnrichment(data.data);
        setError("店铺二级补全已恢复。请重新实时采集，系统会再次尝试补全年限、认证和工厂标识。");
      } else {
        setError(data.message || "恢复店铺补全失败");
      }
    } catch (e: any) {
      setError(e?.message || "恢复店铺补全失败");
    }
  };

  const resetDetailEnrichment = async () => {
    try {
      const res = await fetch("/api/v1/supply-chain/scraper-detail-reset", { method: "POST" });
      const data = await res.json();
      if (data.success && data.data) {
        setDetailEnrichment(data.data);
        setError("详情页二级补全已恢复。请重新实时采集，系统会再次尝试补全 MOQ、阶梯价、规格、库存和详情图。");
      } else {
        setError(data.message || "恢复详情页补全失败");
      }
    } catch (e: any) {
      setError(e?.message || "恢复详情页补全失败");
    }
  };

  const open1688Login = async () => {
    setError(null);
    setErrorCode(null);
    setLoginOpening(true);
    try {
      const res = await fetch("/api/v1/supply-chain/scraper-open-login", { method: "POST" }, 60000);
      const data = await res.json();
      if (!data.success) {
        const failure=scraperFailure(data,"打开 1688 登录/验证页失败");
        setError(failure.message);setErrorCode(failure.code);
        return;
      }
      setHistoryNotice(
        data.data?.message
        || "已恢复 1688 专用登录浏览器。首次扫码后，更新和电脑重启会继续复用此登录态。"
      );
      setError(null);
    } catch (e: any) {
      const failure=scraperFailure(e,"打开 1688 登录/验证页失败");setError(failure.message);setErrorCode(failure.code);
    } finally {setLoginOpening(false);}
  };

  // 仅在用户主动检查时访问本地采集服务，不在页面加载时探测。
  const [blockedUntil, setBlockedUntil] = useState<string>();
  const [pauseReason, setPauseReason] = useState<string>();
  const [siteSession, setSiteSession] = useState<SiteObservation>({});
  const [diagnostics,setDiagnostics] = useState<{main_enabled?:boolean;navigation_enabled?:boolean;daily_visits?:number;last_success?:{at?:string;count?:number}}>();
  const checkScraperStatus = async () => {
    try {
      const res = await fetch("/api/v1/supply-chain/scraper-status");
      const data = await res.json();
      const d = data?.data;
      setDiagnostics(d);
      setScraperOnline(d?.connected ?? false);
      setBrowserReady(d?.browser_ready ?? false);
      setProfileEnrichment(d?.profile_enrichment ?? null);
      setDetailEnrichment(d?.detail_enrichment ?? null);
      setSiteSession(d?.site_session ?? {});
      setBlockedUntil(d?.blocked_until || undefined);
      setPauseReason(d?.pause_reason);
    } catch { setDiagnostics(undefined); setScraperOnline(false); setBrowserReady(false); setSiteSession({}); setBlockedUntil(undefined); }
  };

  useEffect(() => {
    return () => {
      pollTokenRef.current += 1;
    };
  }, []);

  const handleEstimate = async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams({
        category, selling_price: sellingPrice.toString(),
        purchase_price_rmb: purchasePriceRmb.toString() || "0",
        weight_kg: weight.toString(),
        length_inch: dims.l.toString(), width_inch: dims.w.toString(), height_inch: dims.h.toString(),
      });
      const res = await fetch("/api/v1/supply-chain/estimate?" + params);
      const data = await res.json();
      if (data.success) setResult(data.data);
    } catch { setResult(null); setError("成本计算失败，请检查后端是否启动"); } finally { setLoading(false); }
  };

  const fetch1688LatestSnapshot = async (keyword: string): Promise<SupplierResult | null> => {
    try {
      const params = new URLSearchParams({ keyword });
      const res = await fetch("/api/v1/supply-chain/search/1688-latest?" + params);
      const data = await res.json();
      if (data.success && data.data) return data.data as SupplierResult;
    } catch {
      return null;
    }
    return null;
  };

  const fetch1688History = async () => {
    setCrawlHistoryLoading(true);
    try {
      const res = await fetch("/api/v1/supply-chain/search/1688-history?limit=40");
      const data = await res.json();
      if (!data.success) throw new Error(data.message || "采集记录读取失败");
      setCrawlHistory((data.data?.records || []).map((record:CrawlHistoryRecord)=>({...record,...historyTaskDetailsRef.current[record.task_id]})));
    } catch (e: any) {
      setError(e?.message || "采集记录读取失败");
    } finally {
      setCrawlHistoryLoading(false);
    }
  };

  const toggle1688History = () => {
    const next = !showCrawlHistory;
    setShowCrawlHistory(next);
    if (next) fetch1688History();
  };

  const rememberHistoryTask = (taskId:string, run:any, fallback?:CrawlHistoryRecord) => {
    const status=typeof run?.status === "string" ? run.status : fallback?.status || "unknown";
    const projection={status,...(run?.finished_at ? {finished_at:run.finished_at} : {}),...(status!=="succeeded" ? {reusable:false} : {})};
    historyTaskDetailsRef.current[taskId]=projection;
    setCrawlHistory(current=>current.map(record=>record.task_id===taskId ? {...record,...projection} : record));
    return status;
  };
  const historySnapshot = (taskId:string, run:any, snapshot:SupplierResult, status:string):SupplierResult => {
    const sourceId=snapshot.snapshot_task_id || snapshot.crawl_status?.task_id || taskId;
    return {...snapshot,crawl_status:{...snapshot.crawl_status,task_id:sourceId,
      ...(sourceId===taskId ? {status,finished_at:run?.finished_at || snapshot.crawl_status?.finished_at} : {})}};
  };
  const loadEnrichmentParent = async (sourceTaskId:string, selectedTaskId?:string) => {
    const response=await fetch(`/api/v1/supply-chain/search/1688-history/${encodeURIComponent(sourceTaskId)}`);
    const data=await response.json();
    if (!data.success || !data.data?.snapshot) throw new Error("原始列表暂不可读取；未替换当前列表。");
    if(selectedTaskId && historySelectionRef.current!==selectedTaskId)return null;
    const run=data.data.run || {};
    if(run.task_id && run.task_id!==sourceTaskId)throw new Error("原始列表任务身份不匹配，未替换当前列表。");
    const status=rememberHistoryTask(sourceTaskId,run);
    const snapshot=historySnapshot(sourceTaskId,run,data.data.snapshot,status);
    setSupplierResults(snapshot);setResultTaskId(snapshot.crawl_status?.task_id || sourceTaskId);
    if(!activeTaskRef.current)setCrawlTask({...run,task_id:sourceTaskId,status});
    setTitleFilter({key:`${sourceTaskId}:${snapshot.keyword || ""}`,value:"all"});
    return snapshot;
  };

  const use1688HistoryRecord = async (record: CrawlHistoryRecord) => {
    historySelectionRef.current=record.task_id;
    if (["pending","running","retrying"].includes(record.status)) {
      if (activeTaskRef.current && activeTaskRef.current !== record.task_id) {setError("当前已有进行中的任务，请先继续读取或取消当前任务。");return;}
      if (searchLoading) {setHistoryNotice("该任务正在读取中。");return;}
      if(record.task_type === "enrich"){
        if (!record.source_task_id || !record.selected_offer_id || !record.enrichment_section) {setError("这条补充任务缺少原商品身份，未更改当前列表。");return;}
        try {if(!await loadEnrichmentParent(record.source_task_id,record.task_id))return;}catch(e){setError(e instanceof Error ? e.message : "原始列表暂不可读取");return;}
        activeEnrichmentRef.current={sourceTaskId:record.source_task_id,offerId:record.selected_offer_id,section:record.enrichment_section};
      } else activeEnrichmentRef.current=null;
      const token=++pollTokenRef.current;lastNavigationUsedRef.current=null;activeTaskRef.current=record.task_id;setActiveTaskId(record.task_id);setCrawlTask({...record});setSearchKeyword(record.keyword);setShowCrawlHistory(false);setTaskWaitPaused(false);setSearchLoading(true);setError(null);setHistoryNotice("已恢复读取原任务，不会提交新任务。");
      try {await poll1688Task(record.task_id,token,Boolean(supplierResults));}
      catch(e){if(pollTokenRef.current !== token)return;const failure=scraperFailure(e,"任务状态暂时无法读取");setError(failure.message);setTaskWaitPaused(true);setSearchLoading(false);setHistoryNotice("任务可能仍在后台运行；可继续读取同一任务。");}
      return;
    }
    setHistoryDetailLoading(record.task_id);
    try {
      const res = await fetch(`/api/v1/supply-chain/search/1688-history/${record.task_id}`);
      const data = await res.json();
      if(historySelectionRef.current!==record.task_id)return;
      if (!data.success || !data.data?.snapshot) {
        throw new Error(data.message || "这条记录没有可用的商品快照");
      }
      const run = data.data.run || {};
      if(run.task_id && run.task_id!==record.task_id)throw new Error("历史任务身份不匹配，未替换当前列表。");
      const detailStatus=rememberHistoryTask(record.task_id,run,record);
      if ((run.task_type || record.task_type) === "enrich") {
        const sourceTaskId=run.source_task_id || record.source_task_id;const offerId=String(run.selected_offer_id || record.selected_offer_id || "");const section=run.enrichment_section || record.enrichment_section;
        if (!sourceTaskId || !offerId || !["detail","store"].includes(section)) throw new Error("补充记录缺少原商品身份，未更改当前列表。");
        const rows=data.data.snapshot.results ?? data.data.snapshot.suppliers ?? [];const item=rows.find((row:Supplier)=>String(row.offer_id || "") === offerId);
        if (!item) throw new Error("补充结果未匹配所选商品，未更改当前列表。");
        const parent=await loadEnrichmentParent(sourceTaskId,record.task_id);if(!parent || historySelectionRef.current!==record.task_id)return;setSearchKeyword(parent.keyword || record.keyword);const target:EnrichmentTarget={sourceTaskId,offerId,section};
        setEnrichments(current=>({...current,[enrichmentKey(target)]:{item,section,taskId:record.task_id,status:detailStatus}}));
        setHistoryNotice(`已读取所选商品的独立补充记录，任务${crawlStatusLabel({status:detailStatus})}；原始列表身份保持不变。`);setError(null);setShowCrawlHistory(false);setActiveTab("supplier1688");return;
      }
      const request = run.request || {};
      if(historySelectionRef.current!==record.task_id)return;
      setSearchKeyword(run.keyword || record.keyword);
      setFilters(current => ({
        ...current,
        price_min: request.price_min != null ? String(request.price_min) : "",
        price_max: request.price_max != null ? String(request.price_max) : "",
        net_type: request.net_type || "",
        tags: Array.isArray(request.tags) ? request.tags : [],
        sort: request.sort || run.sort || "default",
        prov: request.prov || "",
        city: request.city || "",
      }));
      const snapshot=historySnapshot(record.task_id,run,data.data.snapshot,detailStatus);
      setSupplierResults(snapshot);
      setResultTaskId(snapshot.crawl_status?.task_id || record.task_id);
      if (!activeTaskRef.current) setCrawlTask({
        task_id: record.task_id,
        status: detailStatus,
        attempts: run.attempts,
        quality: run.quality,
      });
      setHistoryNotice(
        `已载入历史采集快照（原观察时间：${formatSnapshotTime(data.data.snapshot.snapshot_captured_at || data.data.snapshot.captured_at || run.captured_at) || "未知"}）；本次查看未访问 1688。${detailStatus !== "succeeded" ? `该任务未完整完成：${crawlReason(run.completed_reason || run.error_category)}；已取得列表仍可研究，缺失字段待核验。` : ""}`
      );
      setError(null);
      setShowCrawlHistory(false);
      setActiveTab("supplier1688");
    } catch (e: any) {
      if(historySelectionRef.current===record.task_id)setError(e?.message || "采集记录读取失败");
    } finally {
      if(historySelectionRef.current===record.task_id)setHistoryDetailLoading(null);
    }
  };

  const poll1688Task = async (
    taskId: string,
    token: number,
    keepExistingResult = false,
    onRealtimeResult?: () => void,
  ) => {
    let deadline = Date.now() + 180_000;
    let attempt = 0;
    while (Date.now() < deadline) {
      if (pollTokenRef.current !== token) return;
      await new Promise(r => setTimeout(r, attempt++ === 0 ? 500 : 1500));
      if (pollTokenRef.current !== token) return;

      const res = await fetch(`/api/v1/supply-chain/search/1688-task/${taskId}`);
      if (pollTokenRef.current !== token) return;
      const data = await res.json();
      if (pollTokenRef.current !== token) return;
      const reviewOnly = hasReviewableListings(data);
      if (!data.success && !reviewOnly) {
        const failed = data.data?.task as CrawlTask | undefined;
        if (!failed) throw new Error(data.message || "采集任务查询失败");
        setCrawlTask(failed);
        rememberHistoryTask(taskId, failed);
        activeTaskRef.current = null;
        setActiveTaskId(null);
        setTaskWaitPaused(false);
        activeEnrichmentRef.current = null;
        setErrorCode(failed.error_category || data.error || null);
        setBudgetRefresh(n => n + 1);
        void checkScraperStatus();
        setError(data.message || "采集未完成");
        setHistoryNotice(`本次未更新列表，已保留此前可见结果。可从采集记录查看本次任务和部分结果。${crawlReason(failed.completed_reason || failed.error_category || data.error)}`);
        setSearchLoading(false);
        void fetch1688History();
        return;
      }

      const task = data.data?.task as CrawlTask | undefined;
      if (task) {
        setCrawlTask(task);
        rememberHistoryTask(task.task_id,task);
        if (task.progress?.rate_wait_seconds || task.status === "pending") {
          deadline = Date.now() + 180_000;
        }
      }
      if (task?.progress?.navigation_used != null && task.progress.navigation_used !== lastNavigationUsedRef.current) {lastNavigationUsedRef.current=task.progress.navigation_used;setBudgetRefresh(n=>n+1);}
      const checkpoint = data.data?.result as SupplierResult | null | undefined;
      const hasCheckpoint = !!checkpoint && (Array.isArray(checkpoint.results) || Array.isArray(checkpoint.suppliers));
      const checkpointRows = hasCheckpoint ? (checkpoint!.results ?? checkpoint!.suppliers ?? []) : [];
      const target=activeEnrichmentRef.current;
      let matchedEnrichment=false;
      if (hasCheckpoint && target) {
        const matching=checkpointRows.find(item=>String(item.offer_id || "") === target.offerId);
        if (matching) {matchedEnrichment=true;setEnrichments(current=>({...current,[enrichmentKey(target)]:{item:matching,section:target.section,taskId,status:task?.status || "running"}}));}
        else setHistoryNotice("补充结果未匹配所选商品，原列表未更改，请查看任务记录。");
      } else if (hasCheckpoint && checkpointRows.length > 0 && (task?.status === "succeeded" || (!keepExistingResult && !supplierResults))) {if (checkpointRows.length > 0) checkpointTaskIdsRef.current.add(taskId);setRetainedCheckpointTaskId(null);onRealtimeResult?.();setResultTaskId(taskId);setSupplierResults(checkpoint);}
      const retainedEmptyResult=!target && (!hasCheckpoint || checkpointRows.length === 0) && checkpointTaskIdsRef.current.has(taskId);
      if (retainedEmptyResult) setRetainedCheckpointTaskId(taskId);
      if (target && task && ["succeeded","partial","failed","cancelled","interrupted"].includes(task.status)) setEnrichments(current=>{const key=enrichmentKey(target);return current[key] ? {...current,[key]:{...current[key],status:task.status}} : current;});

      if (task?.status === "succeeded") {
        activeTaskRef.current = null;setActiveTaskId(null);setTaskWaitPaused(false);
        activeEnrichmentRef.current=null;
        onRealtimeResult?.();
        setBudgetRefresh(n => n + 1);
        void checkScraperStatus();
        if (reviewOnly) setHistoryNotice(`本次列表有 ${checkpointRows.length} 条商品，仅供找货参考。请核对规格、起订量和实际报价后再算利润。`);
        else if (retainedEmptyResult) setHistoryNotice("任务结束时未返回商品；已保留此前取得的列表，尚需核验。");
        else if (target && matchedEnrichment) setHistoryNotice("所选商品的独立补充任务已完成；原列表保持不变，请核验补充内容。");
        else if (target && hasCheckpoint) setHistoryNotice("补充结果未匹配所选商品，原列表未更改，请查看任务记录。");
        else if (!hasCheckpoint) setHistoryNotice("任务已结束，但本次没有返回可显示的列表；已保留此前可见结果。");
        else if (task.completed_reason) setHistoryNotice(`${crawlReason(task.completed_reason)}；这仅代表本次请求范围，不代表全部市场商品。`);
        refreshProfileEnrichmentStatus();
        fetch1688History();
        setError(null);
        setSearchLoading(false);
        return;
      }
      if (task?.status === "partial" || task?.status === "failed" || task?.status === "cancelled" || task?.status === "interrupted") {
        activeTaskRef.current = null;setActiveTaskId(null);setTaskWaitPaused(false);
        activeEnrichmentRef.current=null;
        refreshProfileEnrichmentStatus();
        setBudgetRefresh(n=>n+1);
        const reason=crawlReason(task.completed_reason || task.error_category);
        if (["AUTH_REQUIRED", "ANTI_BOT"].includes(task.error_category || "")) void checkScraperStatus();
        setErrorCode(task.error_category === "ANTI_BOT" ? "AUTH_REQUIRED" : task.error_category || null);
        setHistoryNotice(`${task.status === "partial" ? "本次采集部分完成" : task.status === "cancelled" ? "采集任务已取消" : task.status === "interrupted" ? "采集任务已中断" : "采集任务未完成"}：${reason}。${hasCheckpoint ? "已保留取得的列表，缺失字段需核验。" : "此前可见结果不会因此清空。"}`);
        setSearchLoading(false);
        return;
      }
    }
    setTaskWaitPaused(true);setHistoryNotice("当前等待窗口已结束，任务仍可能在后台运行。请继续读取同一任务或查看采集记录。");setSearchLoading(false);
    return;
  };

  useEffect(() => {
    if (!blockedUntil) return;
    const timer = setTimeout(() => setBlockedUntil(undefined), Math.max(0, Date.parse(blockedUntil) - Date.now()));
    return () => clearTimeout(timer);
  }, [blockedUntil]);
  const handleSupplierSearch = async (source: "1688" | "alibaba", forceRefresh = false) => {
    if (source === "1688" && (activeTaskRef.current || searchLoading)) return;
    if (source === "1688" && blockedUntil && forceRefresh) {
      const paused = pauseReason === "COLLECTION_PAUSED";
      setErrorCode(paused ? "COLLECTION_PAUSED" : "AUTH_REQUIRED");
      setError(`${paused ? "连续异常，暂停至" : "平台验证冷却至"} ${new Date(blockedUntil).toLocaleString("zh-CN")}。仍可查看采集记录。`);
      return;
    }
    if (source === "1688" && (!Number.isInteger(Number(targetResults)) || Number(targetResults) < 1 || Number(targetResults) > 180)) {setError("目标商品数须为 1 至 180 的整数。");return;}
    if (!searchKeyword.trim()) return;
    setSearchLoading(true);
    setError(null);
    setErrorCode(null);
    setAiBrief(null);
    setCacheRefreshed(false);
    setHistoryNotice(null);
    setActiveTab(source === "1688" ? "supplier1688" : "supplierAlibaba");
    let keepExistingResultsOnError = false;
    let requestToken: number | null = null;
    try {
      const params = new URLSearchParams({ keyword: searchKeyword });
      if (forceRefresh) params.set("force_refresh", "true");
      // v5.5: 筛选参数
      if (source === "1688") {
        activeEnrichmentRef.current=null;
        setCrawlTask(null);
        const keyword = searchKeyword.trim();
        lastNavigationUsedRef.current=null;
        const token = pollTokenRef.current + 1;
        pollTokenRef.current = token;
        requestToken = token;
        let realtimeResultCommitted = false;
        const payload = {
          keyword,
          force_refresh: forceRefresh,
          page: 1,
          page_size: 20,
          max_pages: Number(maxPages),
          target_results: Number(targetResults),
          sort: filters.sort || "default",
          price_min: filters.price_min ? Number(filters.price_min) : null,
          price_max: filters.price_max ? Number(filters.price_max) : null,
          net_type: filters.net_type || null,
          tags: filters.tags,
          prov: filters.prov || null,
          city: filters.city || null,
        };

        const snapshotPromise = fetch1688LatestSnapshot(keyword).then(snapshot => {
          if (pollTokenRef.current !== token || !snapshot || realtimeResultCommitted) return false;
          const snapshotResults = snapshot.results ?? snapshot.suppliers ?? [];
          const usable = snapshotResults.length > 0;
          if (!usable) return false;
          keepExistingResultsOnError = true;
          setSupplierResults(snapshot);
          setResultTaskId(snapshot.snapshot_task_id || null);
          return true;
        });
        const taskPromise = fetch("/api/v1/supply-chain/search/1688-task", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        }).then(res => res.json());

        const data = await taskPromise;
        if (pollTokenRef.current !== token) return;
        if (!data.success) {
          const failure=scraperFailure(data,"1688 采集任务提交失败");
          setErrorCode(failure.code);
          if (data.data?.service_ready === false) setScraperOnline(false);
          else if (data.data?.service_ready === true) setScraperOnline(true);
          if (typeof data.data?.browser_ready === "boolean") setBrowserReady(data.data.browser_ready);
          await snapshotPromise;
          if (keepExistingResultsOnError) {
            setError(`${failure.message}；当前展示历史快照。`);
            setSearchLoading(false);
            return;
          }
          setError(failure.message);setSearchLoading(false);return;
        }
        const task = data.data as CrawlTask;
        activeTaskRef.current=task.task_id;setActiveTaskId(task.task_id);setTaskWaitPaused(false);
        setCrawlTask(task);
        if ((data.data as CrawlTask & { reused?: boolean }).reused) {
          setHistoryNotice("已命中最近 24 小时内的同关键词、同筛选条件采集记录，本次未重复访问 1688。");
        }
        if (forceRefresh) setCacheRefreshed(true);
        await poll1688Task(task.task_id, token, keepExistingResultsOnError, () => {
          realtimeResultCommitted = true;
        });
        return;
      }
      const res = await fetch("/api/v1/supply-chain/search/" + source + "?" + params);
      const data = await res.json();
      if (data.success) {
        setSupplierResults(data.data);
        if (forceRefresh) setCacheRefreshed(true);
      } else {
        throw new Error(data.message || "供应商搜索失败");
      }
      setSearchLoading(false);
    } catch (e: any) {
      if (requestToken !== null && pollTokenRef.current !== requestToken) return;
      const failure=scraperFailure(e,"供应商搜索失败，请检查后端是否启动");setError(failure.message);setErrorCode(failure.code);
      if (source === "1688" && activeTaskRef.current) {setTaskWaitPaused(true);setHistoryNotice("任务状态暂时无法读取，任务可能仍在后台运行。可继续读取同一任务或查看采集记录。");}
      setSearchLoading(false);
    }
  };

  const resume1688Task = async () => {
    const taskId=activeTaskRef.current;
    if (!taskId || searchLoading) return;
    const token=++pollTokenRef.current;
    setTaskWaitPaused(false);setSearchLoading(true);setError(null);setHistoryNotice(null);
    try {await poll1688Task(taskId,token,Boolean(supplierResults));}
    catch (e) {if(pollTokenRef.current !== token)return;const failure=scraperFailure(e,"任务状态暂时无法读取");setError(failure.message);setTaskWaitPaused(true);setSearchLoading(false);setHistoryNotice("任务可能仍在后台运行；可继续读取同一任务或查看采集记录。");}
  };

  const startEnrichment = async (target:EnrichmentTarget) => {
    if (activeTaskRef.current || searchLoading) return;
    const pending=enrichmentRequestRef.current;
    if (pending && enrichmentKey(pending) !== enrichmentKey(target)) {setError("上一次补充请求状态未确认，请先对同一商品和类型重新查询请求结果。");return;}
    const request=pending || {...target,requestId:crypto.randomUUID()};enrichmentRequestRef.current=request;
    lastNavigationUsedRef.current=null;
    setSearchLoading(true);setTaskWaitPaused(false);setError(null);setErrorCode(null);setHistoryNotice(null);
    const token=++pollTokenRef.current;
    try {
      const res=await fetch("/api/v1/supply-chain/enrich/1688-task",{method:"POST",body:JSON.stringify({source_task_id:target.sourceTaskId,offer_id:target.offerId,section:target.section,request_id:request.requestId})});
      if(pollTokenRef.current !== token)return;
      const data=await res.json();if(pollTokenRef.current !== token)return;
      if(!data.success){enrichmentRequestRef.current=null;const failure=scraperFailure(data,"补充任务提交失败");setError(failure.message);setErrorCode(failure.code);setSearchLoading(false);return;}
      const task=data.data as CrawlTask & {reused?:boolean};if (!task || typeof task.task_id !== "string" || !task.task_id) throw new Error("补充任务响应缺少任务标识");activeEnrichmentRef.current=target;activeTaskRef.current=task.task_id;setActiveTaskId(task.task_id);setCrawlTask({...task,task_type:"enrich",source_task_id:target.sourceTaskId,selected_offer_id:target.offerId,enrichment_section:target.section});enrichmentRequestRef.current=null;
      setHistoryNotice(task.reused ? "已复用同一补充任务，未重复提交采集。" : "已提交所选商品的独立补充任务；原列表保持不变。");
      await poll1688Task(task.task_id,token,true);
    } catch(e){if(pollTokenRef.current !== token)return;if(e instanceof ApiError && e.status>=400 && e.status<500 && e.status!==408)enrichmentRequestRef.current=null;const failure=scraperFailure(e,"补充任务状态暂时未知");setError(failure.message);setErrorCode(failure.code);if(activeTaskRef.current){setTaskWaitPaused(true);setHistoryNotice("任务可能仍在后台运行；可继续读取同一任务。");}else setHistoryNotice("提交结果尚未确认；可再次点击同一补充按钮安全查询，不会生成新请求标识。");setSearchLoading(false);}
  };

  const handleFullEstimate = async () => {
    if (!searchKeyword.trim()) return;
    setFullEstimateLoading(true);
    setAiBrief(null);
    setError(null);
    setActiveTab("full");
    try {
      const params = new URLSearchParams({
        keyword: searchKeyword, category, selling_price: sellingPrice.toString(),
        weight_kg: weight.toString(),
        length_inch: dims.l.toString(), width_inch: dims.w.toString(), height_inch: dims.h.toString(),
      });
      const res = await fetch("/api/v1/supply-chain/full-estimate?" + params);
      const data = await res.json();
      if (data.success) setFullEstimateResult(data.data);
    } catch { setFullEstimateResult(null); setError("全链路分析失败，请检查后端是否启动"); } finally { setFullEstimateLoading(false); }
  };

  const handleGenerateAIBrief = async (mode: "supply_chain" | "full_chain") => {
    const sourceResult = mode === "full_chain" ? fullEstimateResult?.supplier_search : supplierResults;
    if (!sourceResult) return;
    setAiBriefLoading(true);
    setError(null);
    try {
      const payload = mode === "full_chain" && fullEstimateResult
        ? {
            mode,
            keyword: fullEstimateResult.keyword || searchKeyword,
            category: fullEstimateResult.category || category,
            supplier_search: fullEstimateResult.supplier_search,
            selected_supplier: fullEstimateResult.selected_supplier || {},
            supplier_scoring: fullEstimateResult.supplier_scoring || [],
            cost_breakdown: fullEstimateResult.cost_breakdown || {},
            final_opportunity: fullEstimateResult.final_opportunity || {},
            snapshot_diff: fullEstimateResult.supplier_search?.snapshot_diff || {},
          }
        : {
            mode,
            keyword: supplierResults?.keyword || searchKeyword,
            category,
            supplier_search: supplierResults,
            snapshot_diff: supplierResults?.snapshot_diff || {},
          };
      const res = await fetch("/api/v1/supply-chain/ai-brief", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (data.success) {
        setAiBrief(data.data);
        fetchAIHistory(mode);
      }
      else setError(data.message || "AI 建议生成失败");
    } catch (e: any) {
      setError(e?.message || "AI 建议生成失败");
    } finally {
      setAiBriefLoading(false);
    }
  };

  const fetchAIHistory = async (mode?: "supply_chain" | "full_chain" | "") => {
    setAiHistoryLoading(true);
    try {
      const params = new URLSearchParams();
      if (mode) params.set("mode", mode);
      if (searchKeyword.trim()) params.set("keyword", searchKeyword.trim());
      params.set("limit", "30");
      const res = await fetch(`/api/v1/supply-chain/ai-brief/history?${params}`);
      const data = await res.json();
      if (data.success) setAiHistory(data.data?.records || []);
    } catch {
      // 历史记录不影响主流程
    } finally {
      setAiHistoryLoading(false);
    }
  };

  const handleToggleAIHistory = (mode?: "supply_chain" | "full_chain") => {
    const next = !showAiHistory;
    setShowAiHistory(next);
    if (next) fetchAIHistory(mode || "");
  };

  const useAIHistoryRecord = (record: AIAdvisorHistoryRecord) => {
    if (record.result) {
      setAiBrief({ ...record.result, cache_hit: true });
      setShowAiHistory(false);
    }
  };

  const b = result?.breakdown;
  const fe = fullEstimateResult;

  const tabs = [
    { key: "calc" as TabKey, label: "成本计算器", icon: <DollarSign size={14} /> },
    { key: "supplier1688" as TabKey, label: "1688 搜索", icon: <Store size={14} /> },
    { key: "supplierAlibaba" as TabKey, label: "阿里国际站", icon: <Globe size={14} /> },
    { key: "full" as TabKey, label: "全链路分析", icon: <Truck size={14} /> },
  ];

  useEffect(() => {
    const query = new URLSearchParams(window.location.search);
    const requested = query.get("tab");
    const candidate = query.get("candidate_id") || "";
    if (requested === "supplier1688" && !candidate && query.has("keyword")) {
      setSearchKeyword((query.get("keyword") || "").slice(0, 200));
    }
    if (/^[a-zA-Z0-9_-]{1,128}$/.test(candidate)) {
      setCandidateId(candidate);
      setSearchKeyword((query.get("keyword") || "").slice(0, 200));
    }
    if (requested === "supplier1688" && query.get("history") === "1") {
      setShowCrawlHistory(true);
      void fetch1688History();
    }
    if (requested && ["calc", "supplier1688", "supplierAlibaba", "full"].includes(requested)) setActiveTab(requested as TabKey);
    const id = query.get("opportunity_id"), asin = query.get("reference_asin");
    if (!id || !asin || !/^[A-Z0-9]{10}$/.test(asin)) return;
    const controller = new AbortController();
    apiRequest<{opportunity: any}>(`/api/v1/opportunities/${encodeURIComponent(id)}`, {signal: controller.signal})
      .then(({opportunity}) => {
        if (controller.signal.aborted) return;
        const reference = opportunity.references.find((row: any) => row.asin === asin && row.role !== "excluded"
          && sameOpportunityScope(row.scope, opportunity.research_scope));
        if (!reference) { setFindContextError("来源参考商品已变更，可从原机会重新打开找货。"); return; }
        const {location} = resolveOpportunityLocation(opportunity, query);
        const version = opportunity.concepts.flatMap((concept: any) => concept.versions).find((item: any) => item.version_id === location.version);
        const name = opportunity.presentation?.name_zh?.split("·")[0].trim();
        if (name) setSearchKeyword(current => current || name);
        setFindContext({
          opportunityId: id, asin, versionId: location.version, title: reference.title || asin,
          image: opportunity.presentation?.reference_images?.[asin]?.url || (reference.source_type === "OBSERVED" ? reference.main_image_url : null),
          specs: version ? [version.variant.name, ...Object.entries(version.variant.attributes || {}).map(([key, value]) => `${key} ${value}`),
            `${version.sales_unit.label}（${version.sales_unit.units_per_sale} 件）`].join(" · ") : undefined,
        });
      })
      .catch(() => { if (!controller.signal.aborted) setFindContextError("来源机会资料暂时不可用，仍可使用独立找货。"); });
    return () => controller.abort();
  }, []);
  const showSearch = activeTab === "supplier1688" || activeTab === "supplierAlibaba" || activeTab === "full";

  return (
    <div className="max-w-6xl mx-auto">
      <h2 className="text-3xl font-semibold text-slate-900 mb-3">1688找货</h2>
      <p className="text-slate-500 mb-6">搜索商品并核对规格与报价。</p>

      {candidateId && <div className="mb-4 flex flex-wrap gap-3">
        <Link className="btn-light" href={`/candidates/${candidateId}?workspace=supply`}>返回原候选</Link>
        {resultTaskId && supplierResults?.quality_gate?.passed && ["1688","1688_snapshot"].includes(supplierResults.source || "") &&
          <Link className="btn-dark" href={`/candidates/${candidateId}?workspace=supply&supply_task=${encodeURIComponent(resultTaskId)}`}>带回当前采集记录，待核对后绑定</Link>}
      </div>}
      {findContextError && <p role="status" className="mb-4 text-sm text-slate-600">{findContextError}</p>}
      {findContext && <section aria-label="来自美国站参考商品" className="mb-4 flex flex-wrap items-center gap-3 border-y border-slate-200 py-3">
        <ProductImage source="amazon" url={findContext.image} title={findContext.title} className="h-20 w-20" />
        <div className="min-w-0 flex-1">
          <p className="font-medium">{findContext.title}</p>
          <p className="text-xs text-slate-600">美国站参考 · {findContext.asin}</p>
          <p className="mt-1 text-sm text-slate-600">{findContext.specs || "方案规格待核对"}</p>
        </div>
        <Link className="btn-light" href={sourcingReturnHref(findContext.opportunityId, findContext.versionId)}>返回原机会</Link>
      </section>}
      <SupplyRuntimeSummary onPlans={setScraperPlans} refreshKey={budgetRefresh} />

      {/* Tabs */}
      <div className="mb-6 flex flex-wrap items-center gap-3"><button type="button" onClick={()=>setActiveTab("supplier1688")} className={activeTab === "supplier1688" ? "btn-dark" : "btn-light"}>1688 搜索</button><details><summary className="cursor-pointer text-sm text-slate-600">其他供货工具{activeTab !== "supplier1688" ? ` · ${tabs.find(tab=>tab.key===activeTab)?.label}` : ""}</summary><div className="mt-2 flex flex-wrap gap-2">{tabs.filter(tab=>tab.key!=="supplier1688").map(tab=><button key={tab.key} type="button" onClick={()=>setActiveTab(tab.key)} className={activeTab===tab.key ? "btn-dark" : "btn-light"}>{tab.label}</button>)}</div></details></div>

      {/* Search Bar */}
      {showSearch && (
        <div className="bg-white rounded-xl border border-slate-200 p-4 mb-6">
          {activeTab === "supplier1688" && <p className="mb-3 text-xs text-slate-500">{scraperOnline === null ? "设备状态未检查" : scraperOnline && browserReady ? "设备已就绪" : scraperOnline && browserReady === null ? "浏览器状态未检查" : scraperOnline ? "采集浏览器未就绪" : "本地服务未启动"}</p>}
          <div className="flex flex-wrap gap-3">
            <div className="min-w-[14rem] flex-1 relative">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" size={18} />
              <input
                type="text" aria-label={activeTab === "supplier1688" ? "1688采购关键词" : "供应商搜索关键词"} value={searchKeyword}
                onChange={e => setSearchKeyword(e.target.value)}
                onKeyDown={e => {
                  if (e.key === "Enter") {
                    if (activeTab === "full") handleFullEstimate();
                    else if (activeTab === "supplier1688") handleSupplierSearch("1688");
                    else if (activeTab === "supplierAlibaba") handleSupplierSearch("alibaba");
                  }
                }}
                placeholder={activeTab === "supplierAlibaba" ? "输入供应商搜索关键词..." : "输入中文采购关键词搜索 1688..."}
                className="w-full pl-10 pr-4 py-2.5 rounded-lg border border-slate-200 focus:outline-none focus:ring-2 focus:ring-primary/20"
              />
            </div>
            {activeTab !== "full" && (
              <div className="flex gap-2">
                {activeTab === "supplier1688" && (
                  <button
                    onClick={toggle1688History}
                    className={`px-3 py-2.5 rounded-lg border text-sm transition flex items-center gap-1.5 ${
                      showCrawlHistory
                        ? "border-slate-400 bg-slate-100 text-slate-800"
                        : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                    }`}
                    title="查看持久化保存的 1688 采集记录"
                  >
                    <History size={16} />
                    采集记录
                  </button>
                )}
                <button
                  onClick={() => handleSupplierSearch(activeTab === "supplier1688" ? "1688" : "alibaba")}
                  disabled={searchLoading || (activeTab === "supplier1688" && !!activeTaskId) || !searchKeyword.trim()}
                  className="px-4 py-2.5 bg-primary text-white rounded-lg font-medium hover:bg-primary-700 disabled:opacity-50 transition flex items-center gap-2"
                >
                  {searchLoading ? <Loader2 size={18} className="animate-spin" /> : <Search size={18} />}
                  {activeTab === "supplier1688" ? "搜索 / 复用" : "搜索"}
                </button>
                {activeTab !== "supplier1688" && (
                <button
                  onClick={() => handleSupplierSearch("alibaba", true)}
                  disabled={searchLoading || !searchKeyword.trim()}
                  className="px-3 py-2.5 bg-slate-100 text-slate-600 rounded-lg hover:bg-slate-200 disabled:opacity-50 transition text-sm"
                  title="跳过历史记录和缓存，重新访问 1688 采集"
                >
                  {searchLoading ? <Loader2 size={16} className="animate-spin" /> : "重新采集（新尝试）"}
                </button>
                )}
              </div>
            )}
            {activeTab === "full" && (
              <button
                onClick={handleFullEstimate}
                disabled={fullEstimateLoading || !searchKeyword.trim()}
                className="px-4 py-2.5 bg-success text-white rounded-lg font-medium hover:bg-success-600 disabled:opacity-50 transition flex items-center gap-2"
              >
                {fullEstimateLoading ? <Loader2 size={18} className="animate-spin" /> : <Truck size={18} />}
                全链路分析
              </button>
            )}
          </div>
          {activeTab === "supplier1688" && <details className="mt-3 border-t border-slate-200 pt-3"><summary className="cursor-pointer text-sm text-blue-700">采集设置与设备准备</summary><div className="mt-3">
          {/* 1688 数据源状态 */}
          {activeTab === "supplier1688" && (
            <div className="flex flex-wrap items-center gap-2 mb-3 px-1">
              <div className={`w-2 h-2 rounded-full ${
                scraperOnline === null ? "bg-slate-300" :
                scraperOnline && browserReady ? "bg-green-500 animate-pulse" :
                scraperOnline ? "bg-amber-500" : "bg-red-400"
              }`} />
              <span className="text-xs text-slate-500">
                {scraperOnline === null ? "本地采集服务未检查" :
                 scraperOnline && browserReady ? "本地服务与浏览器已就绪" :
                 scraperOnline && browserReady === null ? "本地服务已就绪，浏览器未检查" :
                 scraperOnline ? "本地服务已就绪，浏览器未就绪" :
                 "爬虫未启动"}
              </span>
              <button type="button" onClick={checkScraperStatus} className="text-xs text-slate-600 underline" title="只检查本地采集服务状态">检查本地服务</button>
              <span role="status" className="border-l pl-2 text-xs text-slate-700">
                1688 会话 · {siteLabels[siteSession.state || "unknown"] || "未知"}
                {blockedUntil && <b className="text-amber-900"> · 冷却至 {new Date(blockedUntil).toLocaleTimeString("zh-CN")}</b>}
                {siteSession.observed_at && ` · ${formatSnapshotTime(siteSession.observed_at)} 观测`}
              </span>
              {diagnostics && <div className="w-full text-xs leading-6 text-slate-700" role="status">
                主开关 {diagnostics.main_enabled == null ? "未知" : diagnostics.main_enabled ? "已开启" : "已关闭"} · 浏览器导航 {diagnostics.navigation_enabled == null ? "未检查" : diagnostics.navigation_enabled ? "已开启" : "已关闭"} · 今日已访问 {diagnostics.daily_visits ?? "未知"} 次（UTC）
                <span className="ml-2">最近成功采集 {diagnostics.last_success?.at ? formatSnapshotTime(diagnostics.last_success.at) + " · " + (diagnostics.last_success.count ?? "未知") + " 件" : "暂无可核对记录"}</span>
                {(!diagnostics.main_enabled || diagnostics.navigation_enabled === false) && <Link href={diagnostics.main_enabled ? "/settings#scraper-control" : "/settings#runtime-scraper_1688"} className="ml-2 underline">核对许可和频率</Link>}
              </div>}
              <StartScraperService serviceOnline={scraperOnline === true} onReady={result=>{setScraperOnline(result.service_ready);setBrowserReady(result.browser_ready);setBudgetRefresh(n=>n+1);}} />
              {profileEnrichment?.enabled && (
                <span
                  className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs ${
                    profileEnrichment.antibot_cooldown_active
                      ? "bg-amber-50 text-amber-700 border border-amber-200"
                      : "bg-emerald-50 text-emerald-700 border border-emerald-200"
                  }`}
                  title={profileEnrichment.message || "店铺二级补全状态"}
                >
                  <Shield size={11} />
                  {profileEnrichment.antibot_cooldown_active
                    ? `店铺补全暂停 ${profileEnrichment.cooldown_remaining_seconds ?? 0}s`
                    : "店铺补全可用"}
                </span>
              )}
              {profileEnrichment?.antibot_cooldown_active && (
                <button
                  onClick={resetProfileEnrichment}
                  className="text-xs px-2 py-0.5 bg-amber-100 text-amber-800 rounded hover:bg-amber-200 transition"
                  title="完成 1688 滑块/扫码后，清除店铺补全暂停状态"
                >
                  已验证，恢复补全
                </button>
              )}
              {detailEnrichment?.enabled && (
                <span
                  className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs ${
                    detailEnrichment.antibot_cooldown_active
                      ? "bg-amber-50 text-amber-700 border border-amber-200"
                      : "bg-blue-50 text-blue-700 border border-blue-200"
                  }`}
                  title={detailEnrichment.message || "商品详情二级补全状态"}
                >
                  <Package size={11} />
                  {detailEnrichment.antibot_cooldown_active
                    ? `详情补全暂停 ${detailEnrichment.cooldown_remaining_seconds ?? 0}s`
                    : "详情补全可用"}
                </span>
              )}
              {detailEnrichment?.antibot_cooldown_active && (
                <button
                  onClick={resetDetailEnrichment}
                  className="text-xs px-2 py-0.5 bg-amber-100 text-amber-800 rounded hover:bg-amber-200 transition"
                  title="完成 1688 滑块/扫码后，清除详情页补全暂停状态"
                >
                  已验证，恢复详情
                </button>
              )}
              <button
                onClick={open1688Login}
                disabled={loginOpening}
                className="ml-auto inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-blue-50 text-blue-700 text-xs hover:bg-blue-100"
                title="自动启动并复用固定 Chrome 登录会话"
              >
                <ExternalLink size={12} />
                {loginOpening ? "正在打开登录会话…" : "打开/恢复1688登录"}
              </button>
                <button
                  onClick={async () => {
                    setScraperRestarting(true);
                    setScraperError("");setScraperErrorCode(null);
                    try {
                      const res = await fetch("/api/v1/supply-chain/scraper-restart", { method: "POST" }, 60000);
                      const data = await res.json();
                      const d = data?.data;
                      if (typeof d?.service_ready === "boolean") setScraperOnline(d.service_ready);
                      if (typeof d?.browser_ready === "boolean") setBrowserReady(d.browser_ready);
                      if (!data.success) {const failure=scraperFailure(data,"浏览器准备失败");setScraperError(failure.message);setScraperErrorCode(failure.code);}
                      else setHistoryNotice(data.message || "采集器浏览器已就绪。");
                    } catch (e: any) {
                      const failure=scraperFailure(e,"浏览器准备失败，请检查后端状态");setScraperError(failure.message);setScraperErrorCode(failure.code);
                    }
                    await checkScraperStatus();
                    setScraperRestarting(false);
                  }}
                  disabled={scraperRestarting}
                  className="text-xs px-2 py-0.5 bg-primary text-white rounded hover:bg-primary-700 disabled:opacity-50 transition"
                >
                  {scraperRestarting ? "检查中…" : "检查并恢复采集环境"}
                </button>
              {scraperError && (
                <span role="alert" className="text-xs text-red-600 ml-1">{scraperError}{scraperErrorCode && SCRAPER_SETTINGS_CODES.has(scraperErrorCode) && <> · <Link href={scraperErrorCode === "INTEGRATION_DISABLED" ? "/settings#runtime-scraper_1688" : "/settings#scraper-control"} className="underline">前往设置许可与频率</Link></>}{scraperErrorCode === "AUTH_REQUIRED" && <> · 请完成验证并等待冷却，不会自动清除。</>}</span>
              )}
            </div>
          )}
          {activeTab === "supplier1688" && <p className="mb-3 px-1 text-xs leading-5 text-slate-500">首次使用：启动本地服务 → 在设置中启用 ProductScout 采集许可及采集器导航并设定访问频率 → 准备采集浏览器 → 按需打开登录并完成验证 → 搜索采集。启动服务本身不会访问 1688，也不会自动开启许可。</p>}
          {activeTab === "supplier1688" && <div className="mb-3 flex flex-wrap items-end gap-3 px-1"><label className="text-xs text-slate-600">最多列表页<select value={maxPages} onChange={e=>setMaxPages(e.target.value)} disabled={searchLoading || !!activeTaskId} className="field mt-1"><option value="1">1 页（快速）</option><option value="2">2 页</option><option value="3">3 页</option></select></label><label className="text-xs text-slate-600">目标商品数（1–180）<input type="number" min="1" max="180" step="1" value={targetResults} onChange={e=>setTargetResults(e.target.value)} disabled={searchLoading || !!activeTaskId} className="field mt-1 w-28" /></label><span className="pb-2 text-xs text-slate-500">默认仅获取列表，不自动打开商品详情或店铺。{scraperPlans ? ` 本次最多 ${scraperPlans.search_first_page_max + (Number(maxPages)-1)*scraperPlans.search_extra_page_max} 次导航。` : ""}</span></div>}
          <button type="button" onClick={()=>handleSupplierSearch("1688",true)} disabled={searchLoading || !!activeTaskId || !searchKeyword.trim()} className="btn-light mt-3 disabled:opacity-50">重新采集（新尝试）</button>
          </div></details>}
        </div>
      )}

      {activeTab === "supplier1688" && historyNotice && (
        <div className={`mb-6 flex items-start gap-2 rounded-lg border px-4 py-3 text-sm ${taskWaitPaused || ["partial","failed","cancelled","interrupted"].includes(crawlTask?.status || "") ? "border-amber-200 bg-amber-50 text-amber-800" : "border-emerald-200 bg-emerald-50 text-emerald-800"}`}>
          {taskWaitPaused || ["partial","failed","cancelled","interrupted"].includes(crawlTask?.status || "") ? <AlertTriangle size={16} className="mt-0.5 shrink-0" /> : <CheckCircle size={16} className="mt-0.5 shrink-0" />}
          <span>{historyNotice}</span>
        </div>
      )}

      {activeTab === "supplier1688" && showCrawlHistory && (
        <section className="mb-6 overflow-hidden rounded-xl border border-slate-300 bg-white shadow-sm">
          <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-4 py-3">
            <div>
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-800">
                <History size={16} />
                1688 采集台账
              </div>
              <p className="mt-0.5 text-xs text-slate-500">
                查看已保存的列表；进行中的任务可恢复读取，不会重新提交。
              </p>
            </div>
            <button
              onClick={fetch1688History}
              disabled={crawlHistoryLoading}
              className="rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-600 hover:bg-slate-100 disabled:opacity-50"
            >
              {crawlHistoryLoading ? "刷新中…" : "刷新台账"}
            </button>
          </div>
          <div className="border-b border-slate-200 px-4 pb-3"><ScraperAttempts /></div>
          <div className="max-h-80 overflow-y-auto">
            {crawlHistoryLoading && crawlHistory.length === 0 ? (
              <div className="flex items-center justify-center gap-2 px-4 py-10 text-sm text-slate-400">
                <Loader2 size={16} className="animate-spin" />
                正在读取本地采集记录
              </div>
            ) : crawlHistory.length === 0 ? (
              <div className="px-4 py-10 text-center text-sm text-slate-400">暂无采集记录</div>
            ) : (
              crawlHistory.map((record, index) => (
                record.status === "failed" && !record.result_available ? (
                  <details key={record.task_id} className="border-b border-slate-100 px-4 py-3">
                    <summary className="cursor-pointer text-sm font-medium">{record.keyword} · {historyReasons[record.error_category || ""] || "采集失败"}</summary>
                    <p className="mt-2 text-xs text-slate-600">
                      {formatSnapshotTime(record.finished_at) || "结束时间未知"} · 站点会话 {siteLabels[record.page_observation?.state || "unknown"] || "未知"}
                      {record.page_observation?.stage === "result_parsing" && " · 已进入结果读取阶段"}
                      {record.page_observation?.observed_cards != null && ` · 页面候选 ${record.page_observation.observed_cards} 条`}
                    </p>
                    {record.error_category && <p className="mt-1 text-xs text-slate-600">{record.error_category}</p>}
                  </details>
                ) :
                <button
                  key={record.task_id}
                  onClick={() => use1688HistoryRecord(record)}
                  disabled={historyDetailLoading === record.task_id || !(["pending","running","retrying","succeeded"].includes(record.status) || record.result_available)}
                  className="grid w-full grid-cols-[24px_minmax(0,1fr)_auto] items-center gap-3 border-b border-slate-100 px-4 py-3 text-left transition last:border-b-0 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60"
                >
                  <span className={`flex h-6 w-6 items-center justify-center rounded-full text-[11px] font-semibold ${
                    record.status === "succeeded"
                      ? "bg-emerald-100 text-emerald-700"
                      : record.status === "failed"
                        ? "bg-red-100 text-red-600"
                        : "bg-amber-100 text-amber-700"
                  }`}>
                    {index + 1}
                  </span>
                  <span className="min-w-0">
                    <span className="flex items-center gap-2">
                      <span className="truncate text-sm font-medium text-slate-800">{record.keyword}</span>
                      {record.task_type === "enrich" && <span className="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-600">{record.enrichment_section === "store" ? "店铺资料补充" : "商品详情补充"}</span>}
                      {record.reusable && (
                        <span className="shrink-0 rounded border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-[10px] text-emerald-700">
                          24h 内可复用
                        </span>
                      )}
                    </span>
                    <span className="mt-1 flex flex-wrap gap-x-3 text-xs text-slate-400">
                      <span>观察：{formatSnapshotTime(record.captured_at) || "未知"} · 任务结束：{formatSnapshotTime(record.finished_at) || "未知"}</span>
                      {record.progress?.pages_completed != null && <span>已完成 {record.progress.pages_completed} 页</span>}
                      {record.progress?.collected_count != null && <span>已取得 {record.progress.collected_count} 条</span>}
                      {record.quality_score != null && <span>质量 {Math.round(record.quality_score)}</span>}
                      {record.attempts != null && <span>尝试 {record.attempts} 次</span>}
                    </span>
                  </span>
                  <span className="text-xs font-medium text-slate-500">
                    {historyDetailLoading === record.task_id
                      ? "载入中…"
                      : ["pending","running","retrying"].includes(record.status)
                        ? "继续读取 →"
                        : record.result_available || record.status === "succeeded"
                          ? "查看列表 →"
                          : record.status === "failed" ? "采集失败" : record.status}
                  </span>
                </button>
              ))
            )}
          </div>
        </section>
      )}

      {/* v5.5: 筛选面板 (仅 1688 搜索) */}
      {activeTab === "supplier1688" && (
        <div className="bg-white rounded-xl border border-slate-200 p-4 mb-6">
          <button
            onClick={() => setShowFilters(!showFilters)}
            className="flex items-center gap-1 text-sm text-slate-500 hover:text-primary font-medium"
          >
            {showFilters ? "▲" : "▼"} 筛选条件
            {filters.tags.length > 0 || filters.price_min || filters.price_max || filters.net_type
              ? <span className="ml-1 px-2 py-0.5 bg-primary/10 text-primary rounded-full text-xs">
                  {[filters.tags.length, filters.price_min && 1, filters.price_max && 0, filters.net_type && 1].filter(Boolean).length}
                </span>
              : null}
          </button>
          {showFilters && (
            <div className="mt-3 pt-3 border-t border-slate-100 grid grid-cols-2 md:grid-cols-4 gap-3 text-sm">
              {/* 价格区间 */}
              <div>
                <label className="text-xs text-slate-400 mb-1 block">价格区间 (元)</label>
                <div className="flex gap-2">
                  <input
                    type="number" min="0" placeholder="最低价"
                    value={filters.price_min}
                    onChange={e => setFilters({ ...filters, price_min: e.target.value })}
                    className="w-full px-2 py-1.5 border border-slate-200 rounded text-sm"
                  />
                  <input
                    type="number" min="0" placeholder="最高价"
                    value={filters.price_max}
                    onChange={e => setFilters({ ...filters, price_max: e.target.value })}
                    className="w-full px-2 py-1.5 border border-slate-200 rounded text-sm"
                  />
                </div>
              </div>
              {/* 商品类型 */}
              <div>
                <label className="text-xs text-slate-400 mb-1 block">商品类型</label>
                <select
                  value={filters.net_type}
                  onChange={e => setFilters({ ...filters, net_type: e.target.value })}
                  className="w-full px-2 py-1.5 border border-slate-200 rounded text-sm bg-white"
                >
                  <option value="">全部</option>
                  <option value="1">现货</option>
                  <option value="11">加工定制</option>
                </select>
              </div>
              {/* 标签 */}
              <div>
                <label className="text-xs text-slate-400 mb-1 block">标签</label>
                <div className="flex flex-wrap gap-1">
                  {[
                    { key: "new_product", label: "新品" },
                    { key: "yanxuan", label: "严选" },
                  ].map(tag => (
                    <label key={tag.key} className={`px-2 py-1 rounded text-xs cursor-pointer border transition ${
                      filters.tags.includes(tag.key) ? "bg-primary text-white border-primary" : "bg-slate-50 border-slate-200 text-slate-500 hover:border-slate-300"
                    }`}>
                      <input
                        type="checkbox" className="hidden"
                        checked={filters.tags.includes(tag.key)}
                        onChange={() => setFilters({
                          ...filters,
                          tags: filters.tags.includes(tag.key)
                            ? filters.tags.filter(t => t !== tag.key)
                            : [...filters.tags, tag.key]
                        })}
                      />
                      {tag.label}
                    </label>
                  ))}
                </div>
              </div>
              {/* 排序 */}
              <div>
                <label className="text-xs text-slate-400 mb-1 block">排序</label>
                <select
                  value={filters.sort}
                  onChange={e => setFilters({ ...filters, sort: e.target.value })}
                  className="w-full px-2 py-1.5 border border-slate-200 rounded text-sm bg-white"
                >
                  <option value="default">默认</option>
                  <option value="sales">成交量</option>
                  <option value="price_asc">价格升序</option>
                </select>
              </div>
              {/* 操作按钮 */}
              <div className="col-span-2 md:col-span-4 flex gap-2 justify-end mt-1">
                <button
                  onClick={() => setFilters({ price_min: '', price_max: '', net_type: '', tags: [], sort: 'default', prov: '', city: '' })}
                  className="px-3 py-1.5 text-xs text-slate-500 hover:text-slate-700"
                >
                  重置
                </button>
                <button
                  onClick={() => handleSupplierSearch("1688")}
                  disabled={searchLoading || !!activeTaskId}
                  className="px-4 py-1.5 bg-primary text-white text-xs rounded-lg hover:bg-primary-700"
                >
                  应用筛选
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      {activeTab === "supplier1688" && (searchLoading || activeTaskId) && (
        <div className="bg-white rounded-xl border border-slate-200 p-4 mb-6 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <Loader2 size={18} className="animate-spin text-primary" />
            <div>
              <div className="text-sm font-medium text-slate-800">
                {taskWaitPaused ? "已停止等待；任务可能仍在后台运行"
                  : crawlTask?.progress?.rate_wait_seconds ? `访问频率已达上限，约 ${crawlTask.progress.rate_wait_seconds} 秒后自动继续`
                  : crawlTask?.status === "retrying" ? "采集失败，准备重试"
                  : crawlTask?.task_type === "enrich" ? `正在补充所选商品${crawlTask.enrichment_section === "store" ? "店铺资料" : "详情"}` : crawlTask?.phase === "listing" ? "正在读取商品列表" : crawlTask?.phase === "enriching" ? "正在补充商品资料" : crawlTask?.status === "running" ? "正在采集 1688 数据" : "采集任务排队中"}
              </div>
              <div className="text-xs text-slate-400">
                {activeTaskId ? `任务 ${activeTaskId}` : "正在提交任务"}
                {crawlTask?.attempts != null ? ` · 第 ${crawlTask.attempts}/${crawlTask.max_attempts || 1} 次尝试` : ""}
                {crawlTask?.progress?.page != null ? ` · 当前第 ${crawlTask.progress.page} 页` : ""}
                {crawlTask?.progress?.pages_completed != null ? ` · 已完成 ${crawlTask.progress.pages_completed} 页` : ""}
                {crawlTask?.progress?.collected_count != null ? ` · 已取得 ${crawlTask.progress.collected_count} 条` : ""}
                {crawlTask?.progress?.navigation_used != null ? ` · 本任务导航已用 ${crawlTask.progress.navigation_used}` : ""}
                {crawlTask?.progress?.navigation_limit != null ? ` / 上限 ${crawlTask.progress.navigation_limit}` : ""}
                {crawlTask?.progress?.navigation_remaining != null ? ` · 本任务最多还可导航 ${crawlTask.progress.navigation_remaining}` : ""}
                {crawlTask?.error_category ? ` · ${crawlReason(crawlTask.error_category)}` : ""}
              </div>
            </div>
          </div>
          <div className="flex gap-2">{taskWaitPaused && <button onClick={()=>void resume1688Task()} className="px-3 py-1.5 text-xs rounded-lg bg-primary text-white">继续读取同一任务</button>}<button
            disabled={!activeTaskId}
            onClick={async () => {
              const taskId=activeTaskRef.current;if (!taskId) return;
              try {
                const res = await fetch(`/api/v1/supply-chain/search/1688-task/${encodeURIComponent(taskId)}/cancel`, {method:"POST"});
                const data = await res.json();
                if (!data.success) throw new Error(data.message || "取消失败");
                setCrawlTask(data.data.task);
                if (data.data.cancelled && ["cancelled","interrupted","succeeded","failed"].includes(data.data.task?.status)) {pollTokenRef.current += 1;activeTaskRef.current=null;activeEnrichmentRef.current=null;setActiveTaskId(null);setTaskWaitPaused(false);setSearchLoading(false);setBudgetRefresh(n=>n+1);setHistoryNotice("采集任务已取消；已发生的访问仍计入统计。");}
                else {setHistoryNotice("任务已结束或尚未确认取消；请继续读取同一任务。");setTaskWaitPaused(true);setSearchLoading(false);pollTokenRef.current += 1;}
              } catch (e: any) {setError(e?.message || "取消失败，请稍后重试。要停止等待可使用旁边的按钮。");}
            }}
            className="px-3 py-1.5 text-xs rounded-lg bg-amber-50 text-amber-800 disabled:opacity-50"
          >取消采集任务</button>{!taskWaitPaused && <button
            disabled={!activeTaskId}
            onClick={() => {
              pollTokenRef.current += 1;
              setTaskWaitPaused(true);setSearchLoading(false);setHistoryNotice("已停止等待，后台任务未取消；可继续读取同一任务。");
            }}
            className="px-3 py-1.5 text-xs rounded-lg bg-slate-100 text-slate-500 hover:bg-slate-200"
          >
            停止等待
          </button>}</div>
        </div>
      )}

      {/* Calculator Tab */}
      {activeTab === "calc" && (
        <>
          <div className="bg-white rounded-xl border border-slate-200 p-6 mb-6">
            <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-4">
              <div>
                <label className="text-xs text-slate-500 mb-1 block">品类</label>
                <AmazonCategorySelect value={category} onChange={setCategory} />
              </div>
              <div>
                <label className="text-xs text-slate-500 mb-1 block">售价 (USD)</label>
                <input type="number" value={sellingPrice} onChange={e => setSellingPrice(+e.target.value)} className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm" />
              </div>
              <div>
                <label className="text-xs text-slate-500 mb-1 block">采购价 (RMB)</label>
                <input type="number" value={purchasePriceRmb} onChange={e => setPurchasePriceRmb(+e.target.value)} placeholder="0=自动估算" className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm" />
              </div>
              <div>
                <label className="text-xs text-slate-500 mb-1 block">重量 (kg)</label>
                <input type="number" value={weight} onChange={e => setWeight(+e.target.value)} className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm" />
              </div>
            </div>
            <div className="grid grid-cols-3 gap-4 mb-4">
              {["l","w","h"].map((d, i) => (
                <div key={d}>
                  <label className="text-xs text-slate-500 mb-1 block">{d === "l" ? "长" : d === "w" ? "宽" : "高"} (英寸)</label>
                  <input type="number" value={Object.values(dims)[i]} onChange={e => setDims(prev => ({ ...prev, [d]: +e.target.value }))} className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm" />
                </div>
              ))}
            </div>
            <button onClick={handleEstimate} disabled={loading} className="w-full py-3 bg-primary text-white rounded-xl font-medium hover:bg-primary-700 disabled:opacity-50 transition flex items-center justify-center gap-2">
              {loading ? <Loader2 size={20} className="animate-spin" /> : <DollarSign size={20} />}
              {loading ? "计算中..." : "计算成本"}
            </button>
          </div>

          {b && (
            <div className="space-y-6">
              <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                <StatCard title="售价" value={"$" + b.selling_price} color="primary" />
                <StatCard title="总成本" value={"$" + (b.selling_price - b.net_profit).toFixed(2)} color="warning" />
                <StatCard title="净利润" value={"$" + b.net_profit} trend={b.profit_margin > 0.2 ? "up" : "down"} color="success" />
                <StatCard title="利润率" value={formatProfitMarginPct(b.profit_margin_pct)} color={b.profit_margin_pct > 25 ? "success" : b.profit_margin_pct > 10 ? "warning" : "danger"} />
              </div>
              <div className="bg-white rounded-xl border border-slate-200 p-6">
                <h3 className="font-semibold text-slate-900 mb-4">成本明细</h3>
                <CostBar
                  data={[
                    { label: "采购成本", value: b.purchase_cost, color: "bg-primary" },
                    { label: "国际运费", value: b.international_shipping, color: "bg-ai" },
                    { label: "关税", value: b.tariff, color: "bg-warning" },
                    { label: "FBA 配送", value: b.fba_fulfillment, color: "bg-danger" },
                    { label: "亚马逊佣金", value: b.referral_fee, color: "bg-slate-400" },
                    { label: "广告费", value: b.advertising, color: "bg-slate-300" },
                  ]}
                  total={b.selling_price}
                />
                <div className="mt-4 pt-4 border-t border-slate-100 flex items-center gap-4 text-sm">
                  <Tag color="slate">FBA: {b.size_tier}</Tag>
                  <Tag color="slate">HS: {b.hs_code}</Tag>
                  <Tag color="slate">仓储: ${b.fba_storage}/月</Tag>
                </div>
              </div>
              {result?.suppliers && result.suppliers.length > 0 && (
                <div className="bg-white rounded-xl border border-slate-200 p-6">
                  <h3 className="font-semibold text-slate-900 mb-4">供应商推荐</h3>
                  <div className="space-y-3">
                    {result.suppliers.map((s, i) => <SupplierCard key={s.product_url || s.name || i} s={s} keyword={searchKeyword} />)}
                  </div>
                </div>
              )}
            </div>
          )}
          {!b && !loading && error && <ErrorState message={error} onRetry={handleEstimate} />}
        </>
      )}

      {/* 1688/Alibaba Search Results */}
      {(activeTab === "supplier1688" || activeTab === "supplierAlibaba") && supplierResults && (() => {
        const isAlibaba = activeTab === "supplierAlibaba";
        const isSnapshot = Boolean(supplierResults.snapshot);
        const avgPriceLabel = supplierResults.avg_price_rmb != null
          ? `¥${supplierResults.avg_price_rmb}`
          : supplierResults.avg_price_usd != null
            ? `$${supplierResults.avg_price_usd}`
            : "—";
        const priceSubtitle = supplierResults.avg_price_rmb != null ? "RMB" : supplierResults.avg_price_usd != null ? "USD" : "";
        const listTaskId = supplierResults.crawl_status?.task_id || supplierResults.snapshot_task_id || resultTaskId;
        const visibleSuppliers = (supplierResults.results ?? supplierResults.suppliers ?? []).map(item => {
          if (!listTaskId || !item.offer_id || isAlibaba) return item;
          const detail = enrichments[enrichmentKey({sourceTaskId:listTaskId, offerId:String(item.offer_id), section:"detail"})];
          const match = detail?.item.title_match;
          return detail?.status === "succeeded" && match?.basis === "title_and_specs" && match.tier !== "neutral"
            ? {...item, title_match:match} : item;
        });
        const titleSummary = !isAlibaba && supplierResults.title_match_summary ? {
          ...supplierResults.title_match_summary,
          core: visibleSuppliers.filter(item => item.title_match?.tier === "core").length,
          conflicts: visibleSuppliers.filter(item => item.title_match?.conflicts?.length).length,
        } : undefined;
        const titleKey = `${resultTaskId || supplierResults.snapshot_task_id || supplierResults.crawl_status?.task_id || ""}:${supplierResults.keyword || ""}`;
        const titleFilterValue = titleFilter?.key === titleKey ? titleFilter.value : titleSummary?.supported && titleSummary.core > 0 ? "core" : "all";
        const displayedSuppliers = titleFilterValue === "core" && titleSummary?.supported && titleSummary.core > 0 ? visibleSuppliers.filter(item=>item.title_match?.tier === "core") : visibleSuppliers;
        const crawlStatus = resultTaskId && resultTaskId === crawlTask?.task_id && supplierResults.crawl_status ? {...supplierResults.crawl_status,status:crawlTask.status} : supplierResults.crawl_status;
        const incompleteResult = !isAlibaba && !!resultTaskId && (["partial","cancelled","interrupted","failed","error","running","pending","retrying"].includes(crawlStatus?.status || "") || retainedCheckpointTaskId===resultTaskId);
        const sourceLabel = isSnapshot
          ? "历史快照"
          : supplierResults.source === "mock" ? "模拟" : supplierResults.source === "missing" ? "未取得" : supplierResults.source === "low_quality" ? "质量不足" : crawlStatus ? crawlStatusLabel(crawlStatus) : "来源未标注";
        const sourceSubtitle = isSnapshot
          ? formatSnapshotTime(supplierResults.snapshot_captured_at || supplierResults.captured_at) || "原观察时间未知"
          : crawlStatus?.cache_hit ? "缓存命中" : crawlStatus?.pages_fetched && crawlStatus.pages_fetched > 1 ? `采集 ${crawlStatus.pages_fetched} 页` : crawlStatus?.mode || "请逐字段核实";
        return (
        <div className="space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
            <StatCard title="本次商品条数" value={supplierResults.result_count ?? visibleSuppliers.length} subtitle={`平台报告总量 ${supplierResults.total_results ?? "未知"}`} color="primary" />
            <StatCard title="平均价格" value={avgPriceLabel} subtitle={priceSubtitle} color="warning" />
            <StatCard title="数据来源" value={sourceLabel} subtitle={sourceSubtitle} color={crawlStatusStatColor(crawlStatus)} />
            <StatCard
              title="采集质量"
              value={supplierResults.data_quality?.score != null ? `${supplierResults.data_quality.score}/100` : "—"}
              subtitle={incompleteResult ? "列表未完整完成，待核验" : supplierResults.quality_gate?.passed === false ? "门禁未通过" : supplierResults.quality_gate?.passed === true ? "门禁已通过" : "质量资格未知"}
              color={incompleteResult ? "warning" : supplierResults.quality_gate?.passed === false ? "danger" : supplierResults.quality_gate?.passed === true ? "success" : "ai"}
            />
          </div>
          {incompleteResult && <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">这是已取得的列表或部分结果，可继续研究；缺失资料、报价和采购条件需另行核验，不能据此视为正式可采购建议。</div>}
          <CrawlStatusStrip status={crawlStatus} />
          <SnapshotDiffPanel diff={supplierResults.snapshot_diff} />
          <div className="flex justify-end gap-2">
            <button
              onClick={() => handleToggleAIHistory("supply_chain")}
              className="h-9 px-4 rounded-lg bg-slate-100 text-slate-600 text-sm font-medium hover:bg-slate-200 transition inline-flex items-center gap-2"
            >
              <History size={15} />
              查看历史
            </button>
            <button
              onClick={() => handleGenerateAIBrief("supply_chain")}
              disabled={aiBriefLoading || visibleSuppliers.length === 0}
              className="h-9 px-4 rounded-lg bg-primary text-white text-sm font-medium hover:bg-primary-700 disabled:opacity-50 transition inline-flex items-center gap-2"
            >
              {aiBriefLoading ? <Loader2 size={15} className="animate-spin" /> : <Brain size={15} />}
              生成 AI 选品建议
            </button>
          </div>
          {showAiHistory && <AIHistoryPanel records={aiHistory} loading={aiHistoryLoading} onUse={useAIHistoryRecord} />}
          {aiBrief?.mode === "supply_chain" && <AIAdvisorPanel brief={aiBrief} />}
          {isSnapshot && (
            <div className="bg-blue-50 border border-blue-200 rounded-xl p-4 flex gap-3">
              <AlertTriangle size={18} className="text-blue-600 shrink-0 mt-0.5" />
              <div>
                <div className="text-sm font-medium text-blue-800">
                  {`当前展示历史采集任务 ${supplierResults.snapshot_task_id || resultTaskId || "未知"} 的快照`}{crawlStatus?.status ? ` · 任务状态 ${crawlStatusLabel(crawlStatus)}` : " · 任务状态未知"}{searchLoading ? "；另有实时任务正在采集" : ""}
                </div>
                <div className="text-xs text-blue-700 mt-1">
                  {supplierResults.snapshot_captured_at || supplierResults.captured_at ? `原观察时间 ${formatSnapshotTime(supplierResults.snapshot_captured_at || supplierResults.captured_at)}` : "原观察时间未知"}
                  {supplierResults.snapshot_task_id ? ` · 任务 ${supplierResults.snapshot_task_id}` : ""}
                </div>
              </div>
            </div>
          )}
          {error && (
            <div className="bg-amber-50 border border-amber-200 rounded-xl p-4 flex gap-3">
              <AlertTriangle size={18} className="text-amber-600 shrink-0 mt-0.5" />
              <div>
                <div className="text-sm font-medium text-amber-800">实时刷新提示</div>
                <div className="text-xs text-amber-700 mt-1">{error}</div>
                {errorCode && SCRAPER_SETTINGS_CODES.has(errorCode) && <Link href={errorCode === "INTEGRATION_DISABLED" ? "/settings#runtime-scraper_1688" : "/settings#scraper-control"} className="mt-2 inline-block text-xs text-amber-900 underline">查看许可与频率</Link>}
                {errorCode === "AUTH_REQUIRED" && <div className="mt-2 text-xs text-amber-900"><button onClick={open1688Login} disabled={loginOpening} className="underline">{loginOpening ? "正在打开登录会话…" : "打开登录/验证"}</button> · 验证后仍需等待冷却结束，不会自动清除。</div>}
              </div>
            </div>
          )}
          {supplierResults.quality_gate?.passed === false && (
            <div className="bg-amber-50 border border-amber-200 rounded-xl p-4 flex gap-3">
              <AlertTriangle size={18} className="text-amber-600 shrink-0 mt-0.5" />
              <div>
                <div className="text-sm font-medium text-amber-800">部分信息待核验，暂不用于自动推荐</div>
                <div className="text-xs text-amber-700 mt-1">
                  {(supplierResults.quality_gate.warnings || supplierResults.data_quality?.warnings || ["DATA_QUALITY_LOW"]).map(qualityWarning).join("、")}
                </div>
              </div>
            </div>
          )}
          {visibleSuppliers.length > 0 ? (
            <div className="bg-white rounded-xl border border-slate-200 p-6">
              <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2">
                {isAlibaba ? <Globe size={18} className="text-primary" /> : <Store size={18} className="text-primary" />}
                {isAlibaba ? "阿里国际站供应商列表" : "1688 供应商列表"}
              </h3>
              {!isAlibaba && supplierResults.data_quality?.identified_offer_count != null && <p className="mb-3 text-xs text-slate-600">
                已识别 {supplierResults.data_quality.identified_offer_count} 个商品 ·
                可核对的数量档 {supplierResults.data_quality.reviewable_quote_count ?? 0} 个商品
              </p>}
              {titleSummary && <div className="mb-4 rounded-xl border border-slate-200 bg-slate-50 p-4"><p className="text-sm font-medium text-slate-800">原始记录 {titleSummary.total} {titleSummary.supported ? `／关键条件匹配 ${titleSummary.core}` : "／当前关键词信息不足，请手动核对"}</p><p className="mt-1 text-xs leading-5 text-slate-600">{titleSummary.note || "仅核对标题文字，不代表兼容认证或采购评分。"} {titleSummary.supported && titleSummary.core === 0 ? "没有符合全部关键条件的记录，已显示全部记录供核对。" : ""}</p>{titleSummary.supported && titleSummary.core > 0 && <div role="group" aria-label="标题匹配筛选" className="mt-3 flex flex-wrap gap-2"><button type="button" aria-pressed={titleFilterValue === "core"} onClick={()=>setTitleFilter({key:titleKey,value:"core"})} className={`rounded-lg border px-3 py-1.5 text-xs ${titleFilterValue === "core" ? "border-slate-800 bg-slate-800 text-white" : "border-slate-300 bg-white text-slate-700"}`}>核心词匹配（{titleSummary.core}）</button><button type="button" aria-pressed={titleFilterValue === "all"} onClick={()=>setTitleFilter({key:titleKey,value:"all"})} className={`rounded-lg border px-3 py-1.5 text-xs ${titleFilterValue === "all" ? "border-slate-800 bg-slate-800 text-white" : "border-slate-300 bg-white text-slate-700"}`}>展开全部（待核对 {titleSummary.total - titleSummary.core}，冲突 {titleSummary.conflicts}）</button></div>}</div>}
              <div className="space-y-3">
                {displayedSuppliers.map((s, i) => {
                  const sourceTaskId=supplierResults.crawl_status?.task_id || supplierResults.snapshot_task_id || resultTaskId;
                  const offerId=s.offer_id ? String(s.offer_id) : "";
                  const target=(section:"detail"|"store"):EnrichmentTarget=>({sourceTaskId:sourceTaskId || "",offerId,section});
                  const canEnrich=!isAlibaba && !!sourceTaskId && !!offerId && supplierResults.source !== "mock";
                  const detail = canEnrich ? enrichments[enrichmentKey(target("detail"))] : undefined;
                  return <div key={s.product_url || s.name || i}><SupplierCard s={s} keyword={supplierResults.keyword || searchKeyword} allowCandidate={!isAlibaba} captureTaskId={sourceTaskId} onEnrich={canEnrich ? section=>void startEnrichment(target(section)) : undefined} detailResult={detail} storeResult={canEnrich ? enrichments[enrichmentKey(target("store"))] : undefined} enrichBusy={searchLoading || !!activeTaskId} plans={scraperPlans} />
                    {!isAlibaba && <QuoteEvidence supplier={detail?.item || s} />}
                    {canEnrich && findContext && <Link className="mt-2 inline-flex btn-light"
                      href={sourcingReturnHref(findContext.opportunityId, findContext.versionId, {taskId: sourceTaskId!, offerId})}>带货源回机会核对</Link>}
                  </div>;
                })}
              </div>
            </div>
          ) : (
            <div className="text-center py-12 bg-white rounded-xl border border-slate-200">
              <Search size={32} className="mx-auto mb-3 text-slate-200" />
              {titleSummary && <p className="mb-2 text-sm text-slate-500">原始记录 {titleSummary.total}{titleSummary.supported ? `／关键条件匹配 ${titleSummary.core}` : "／当前关键词信息不足，请手动核对"}</p>}
              <p className="text-slate-400">未找到供应商</p>
              <p className="text-slate-300 text-sm mt-1">请尝试其他关键词</p>
            </div>
          )}
        </div>
        );
      })()}

      {/* Full Estimate Results */}
      {activeTab === "full" && fe && (
        <div className="space-y-6">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <StatCard title="本次商品条数" value={fe.supplier_search.result_count ?? (fe.supplier_search.results ?? fe.supplier_search.suppliers ?? []).length} subtitle={`平台报告总量 ${fe.supplier_search.total_results ?? "未知"}`} color="primary" />
            <StatCard title="平均批发价" value={fe.supplier_search.avg_price_rmb == null ? "未知" : "¥" + fe.supplier_search.avg_price_rmb} subtitle="RMB" color="warning" />
            <StatCard title="售价" value={fe.cost_breakdown ? "$" + fe.cost_breakdown.selling_price : "未知"} color="primary" />
            <StatCard title="初筛情景利润" value={fe.cost_breakdown ? "$" + fe.cost_breakdown.net_profit : "未知"} subtitle="估算，不能作为正式利润" color="warning" />
          </div>
          <CrawlStatusStrip status={fe.supplier_search.crawl_status} />
          <div className="flex justify-end gap-2">
            <button
              onClick={() => handleToggleAIHistory("full_chain")}
              className="h-9 px-4 rounded-lg bg-slate-100 text-slate-600 text-sm font-medium hover:bg-slate-200 transition inline-flex items-center gap-2"
            >
              <History size={15} />
              查看历史
            </button>
            <button
              onClick={() => handleGenerateAIBrief("full_chain")}
              disabled={aiBriefLoading}
              className="h-9 px-4 rounded-lg bg-primary text-white text-sm font-medium hover:bg-primary-700 disabled:opacity-50 transition inline-flex items-center gap-2"
            >
              {aiBriefLoading ? <Loader2 size={15} className="animate-spin" /> : <Brain size={15} />}
              生成全链路 AI 建议
            </button>
          </div>
          {showAiHistory && <AIHistoryPanel records={aiHistory} loading={aiHistoryLoading} onUse={useAIHistoryRecord} />}
          {aiBrief?.mode === "full_chain" && <AIAdvisorPanel brief={aiBrief} />}
          {fe.supplier_search.quality_gate?.passed === false && (
            <div className="bg-amber-50 border border-amber-200 rounded-xl p-4 flex gap-3">
              <AlertTriangle size={18} className="text-amber-600 shrink-0 mt-0.5" />
              <div>
                <div className="text-sm font-medium text-amber-800">供应链采集质量不足，机会评分已自动降级</div>
                <div className="text-xs text-amber-700 mt-1">
                  {(fe.supplier_search.quality_gate.warnings || fe.supplier_search.data_quality?.warnings || ["DATA_QUALITY_LOW"]).join("、")}
                </div>
              </div>
            </div>
          )}
          {fe.cost_breakdown ? <div className="bg-white rounded-xl border border-slate-200 p-6">
            <h3 className="font-semibold text-slate-900 mb-4">全链路成本初筛情景 · 估算</h3>
            <p className="mb-4 text-xs text-amber-700">估算结果不可用于正式评分或作为采购利润，需核实供应报价与各项成本。</p>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div>
                <CostBar
                  data={[
                    { label: "采购成本", value: fe.cost_breakdown.purchase_cost, color: "bg-primary" },
                    { label: "国际运费", value: fe.cost_breakdown.international_shipping, color: "bg-ai" },
                    { label: "关税", value: fe.cost_breakdown.tariff, color: "bg-warning" },
                    { label: "FBA 配送", value: fe.cost_breakdown.fba_fulfillment, color: "bg-danger" },
                    { label: "亚马逊佣金", value: fe.cost_breakdown.referral_fee, color: "bg-slate-400" },
                    { label: "广告费", value: fe.cost_breakdown.advertising, color: "bg-slate-300" },
                  ]}
                  total={fe.cost_breakdown.selling_price}
                />
              </div>
              <div className="flex flex-col justify-center">
                <div className="text-center">
                  <div className="text-4xl font-bold text-success">{formatProfitMarginPct(fe.cost_breakdown.profit_margin_pct)}</div>
                  <div className="text-sm text-slate-500 mt-1">净利润率</div>
                  <div className="text-2xl font-bold text-slate-900 mt-3">${fe.cost_breakdown.net_profit}</div>
                  <div className="text-sm text-slate-500">单件净利润</div>
                </div>
                <div className="mt-4 flex items-center gap-2 text-sm text-slate-500 justify-center">
                  <Tag color="slate">FBA: {fe.cost_breakdown.size_tier}</Tag>
                  <Tag color="slate">HS: {fe.cost_breakdown.hs_code}</Tag>
                </div>
              </div>
            </div>
          </div>
          : <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800">供应报价或质量不足，成本与利润未知。请补充并核实报价后再测算。</div>}
          <div className="bg-white rounded-xl border border-slate-200 p-6">
            <h3 className="font-semibold text-slate-900 mb-4">供应搜索结果 · 待核实</h3>
            <div className="space-y-3">
              {(() => {
                const fullSuppliers = fe.supplier_search.results ?? fe.supplier_search.suppliers ?? [];
                return fullSuppliers.slice(0, 5).map((s, i) => <SupplierCard key={s.product_url || s.name || i} s={s} keyword={searchKeyword} allowCandidate captureTaskId={fe.supplier_search.crawl_status?.task_id || fe.supplier_search.snapshot_task_id} />);
              })()}
            </div>
          </div>
          {fe.selected_supplier?.name && (
            <div className="bg-white rounded-xl border border-slate-200 p-6">
              <h3 className="font-semibold text-slate-900 mb-4">初筛供应商详情 · 待人工核实</h3>
              <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                <div>
                  <div className="text-xs text-slate-400">供应商</div>
                  <div className="font-medium text-slate-800">{fe.selected_supplier.name}</div>
                </div>
                <div>
                  <div className="text-xs text-slate-400">报价</div>
                  <div className="font-medium text-slate-800">¥{fe.selected_supplier.price_rmb}</div>
                </div>
                <div>
                  <div className="text-xs text-slate-400">质量评分</div>
                  <div className="font-medium text-slate-800">{fe.selected_supplier.quality_score}/100</div>
                </div>
                <div>
                  <div className="text-xs text-slate-400">价格可信度</div>
                  <div className="font-medium text-slate-800">{(fe.selected_supplier.price_confidence * 100).toFixed(0)}%</div>
                </div>
                <div>
                  <div className="text-xs text-slate-400">有效可信度</div>
                  <div className="font-medium text-slate-800">{((fe.selected_supplier.effective_confidence ?? fe.selected_supplier.price_confidence) * 100).toFixed(0)}%</div>
                </div>
                <div>
                  <div className="text-xs text-slate-400">字段覆盖</div>
                  <div className="font-medium text-slate-800">{fe.selected_supplier.field_coverage?.score != null ? `${(fe.selected_supplier.field_coverage.score * 100).toFixed(0)}%` : "—"}</div>
                </div>
                <div>
                  <div className="text-xs text-slate-400">MOQ</div>
                  <div className="font-medium text-slate-800">{fe.selected_supplier.moq || "—"}</div>
                </div>
                <div>
                  <div className="text-xs text-slate-400">首批资金</div>
                  <div className="font-medium text-slate-800">
                    {fe.selected_supplier.capital_pressure?.first_order_capital_rmb != null
                      ? `¥${fe.selected_supplier.capital_pressure.first_order_capital_rmb.toLocaleString()}`
                      : "—"}
                  </div>
                </div>
              </div>
              <div className="mt-3 flex flex-wrap gap-2">
                {fe.selected_supplier.selection_status && (
                  <Tag color={fe.selected_supplier.selection_status === "SELECTED" ? "success" : fe.selected_supplier.selection_status === "NO_ELIGIBLE_SUPPLIER" ? "danger" : "warning"}>
                    {fe.selected_supplier.selection_status}
                  </Tag>
                )}
                {fe.selected_supplier.selection_audit?.sample_confidence_cap != null && (
                  <Tag color="slate">
                    样本封顶 {(fe.selected_supplier.selection_audit.sample_confidence_cap * 100).toFixed(0)}%
                  </Tag>
                )}
                {fe.selected_supplier.selection_audit?.eligible_count != null && (
                  <Tag color="slate">
                    可选 {fe.selected_supplier.selection_audit.eligible_count}/{fe.selected_supplier.selection_audit.total_suppliers ?? "?"}
                  </Tag>
                )}
                {fe.selected_supplier.capital_pressure?.level && (
                  <Tag color={fe.selected_supplier.capital_pressure.level === "blocking" || fe.selected_supplier.capital_pressure.level === "high" ? "danger" : fe.selected_supplier.capital_pressure.level === "medium" ? "warning" : "success"}>
                    资金压力 {fe.selected_supplier.capital_pressure.level}
                  </Tag>
                )}
              </div>
              {fe.selected_supplier.capital_pressure?.reason && (
                <p className="text-sm text-slate-500 mt-2">{fe.selected_supplier.capital_pressure.reason}</p>
              )}
              {fe.selected_supplier.selection_audit?.reason && (
                <p className="text-sm text-slate-500 mt-2">{fe.selected_supplier.selection_audit.reason}</p>
              )}
              {fe.selected_supplier.selection_reason && (
                <p className="text-sm text-slate-500 mt-3">{fe.selected_supplier.selection_reason}</p>
              )}
              {fe.selected_supplier.risk_flags.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-1">
                  {fe.selected_supplier.risk_flags.map((f, i) => (
                    <span key={i} className="text-xs px-2 py-0.5 bg-amber-50 text-amber-700 rounded">{f}</span>
                  ))}
                </div>
              )}
            </div>
          )}
          {fe.final_opportunity && (
            <div className="bg-white rounded-xl border border-slate-200 p-6">
              <h3 className="font-semibold text-slate-900 mb-4">统一机会评分</h3>
              <div className="flex items-center gap-3 mb-3">
                <span className={`px-3 py-1 rounded-full text-sm font-bold ${
                  fe.final_opportunity.decision === "STRONG_BUY" ? "bg-green-100 text-green-700" :
                  fe.final_opportunity.decision === "BUY" ? "bg-blue-100 text-blue-700" :
                  fe.final_opportunity.decision === "WATCH" ? "bg-amber-100 text-amber-700" :
                  "bg-red-100 text-red-700"
                }`}>
                  {fe.final_opportunity.decision === "STRONG_BUY" ? "强烈推荐" :
                   fe.final_opportunity.decision === "BUY" ? "推荐" :
                   fe.final_opportunity.decision === "WATCH" ? "观望" : "不推荐"}
                </span>
                <span className="text-2xl font-bold text-slate-900">{fe.final_opportunity.opportunity_score}<span className="text-sm text-slate-400">/100</span></span>
                <span className="text-sm text-slate-500">置信度 {(fe.final_opportunity.confidence * 100).toFixed(0)}%</span>
              </div>
              <div className="flex flex-wrap gap-2 mb-3">
                {fe.final_opportunity.data_completeness && (
                  <Tag color={fe.final_opportunity.data_completeness.score >= 0.85 ? "success" : fe.final_opportunity.data_completeness.score >= 0.6 ? "warning" : "danger"}>
                    输入完整度 {(fe.final_opportunity.data_completeness.score * 100).toFixed(0)}%
                  </Tag>
                )}
                {fe.final_opportunity.input_quality && (
                  <Tag color={fe.final_opportunity.input_quality === "FULL" ? "success" : "warning"}>
                    {fe.final_opportunity.input_quality}
                  </Tag>
                )}
                {fe.final_opportunity.supply_chain_status && (
                  <Tag color={fe.final_opportunity.supply_chain_status === "available" ? "success" : fe.final_opportunity.supply_chain_status === "unavailable" ? "danger" : "warning"}>
                    供应链 {fe.final_opportunity.supply_chain_status}
                  </Tag>
                )}
                {fe.final_opportunity.evidence_confidence != null && (
                  <Tag color={fe.final_opportunity.evidence_confidence >= 0.75 ? "success" : fe.final_opportunity.evidence_confidence >= 0.5 ? "warning" : "danger"}>
                    证据可信度 {(fe.final_opportunity.evidence_confidence * 100).toFixed(0)}%
                  </Tag>
                )}
              </div>
              <p className="text-slate-600 text-sm mb-3">{fe.final_opportunity.summary}</p>
              {fe.final_opportunity.explanation && (
                <div className="mb-4 space-y-3 border-t border-slate-100 pt-4">
                  <div className="flex items-start gap-2">
                    <CheckCircle className="w-4 h-4 text-primary mt-0.5 flex-shrink-0" />
                    <div>
                      <div className="text-sm font-medium text-slate-900">{fe.final_opportunity.explanation.headline}</div>
                      {fe.final_opportunity.explanation.confidence_warning && (
                        <div className="mt-1 text-xs text-amber-700 bg-amber-50 border border-amber-100 rounded-md px-2 py-1">
                          {fe.final_opportunity.explanation.confidence_warning}
                        </div>
                      )}
                    </div>
                  </div>

                  {fe.final_opportunity.explanation.blocking_reasons.length > 0 && (
                    <div className="border-l-2 border-red-300 pl-3">
                      <div className="text-xs font-medium text-red-700 mb-1">阻断原因</div>
                      <div className="space-y-1">
                        {fe.final_opportunity.explanation.blocking_reasons.map((reason, i) => (
                          <div key={i} className="text-xs text-red-600">{reason}</div>
                        ))}
                      </div>
                    </div>
                  )}

                  {fe.final_opportunity.explanation.missing_data.length > 0 && (
                    <div className="border-l-2 border-amber-300 pl-3">
                      <div className="text-xs font-medium text-amber-700 mb-1">缺失数据</div>
                      <div className="flex flex-wrap gap-1.5">
                        {fe.final_opportunity.explanation.missing_data.slice(0, 5).map((item, i) => (
                          <span key={i} className="text-xs px-2 py-1 rounded bg-amber-50 text-amber-700">
                            {item.label}：{item.reason}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}

                  {fe.final_opportunity.explanation.next_actions.length > 0 && (
                    <div className="border-l-2 border-blue-300 pl-3">
                      <div className="text-xs font-medium text-blue-700 mb-1">下一步动作</div>
                      <div className="space-y-1">
                        {fe.final_opportunity.explanation.next_actions.map((action, i) => (
                          <div key={i} className="text-xs text-slate-600 flex items-start gap-1.5">
                            <span className="text-blue-500 mt-0.5">{i + 1}.</span>
                            <span>{action}</span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}
              {fe.final_opportunity.data_completeness?.missing?.length ? (
                <div className="text-xs text-slate-500 mb-3">
                  缺失维度：{fe.final_opportunity.data_completeness.missing.join("、")}
                </div>
              ) : null}
              {fe.final_opportunity.reason_codes.length > 0 && (
                <div className="space-y-1">
                  {fe.final_opportunity.reason_codes.map((rc, i) => (
                    <div key={i} className="text-xs text-slate-500 flex items-start gap-1">
                      <span className="text-primary mt-0.5">•</span>{rc}
                    </div>
                  ))}
                </div>
              )}
              {fe.final_opportunity.blocking_risks.length > 0 && (
                <div className="mt-3 p-3 bg-red-50 rounded-lg">
                  {fe.final_opportunity.blocking_risks.map((r, i) => (
                    <div key={i} className="text-xs text-red-600">{r}</div>
                  ))}
                </div>
              )}
            </div>
          )}
          <OpportunityAuditPanel fe={fe} />
        </div>
      )}

      {/* Empty states */}
      {(activeTab === "supplier1688" || activeTab === "supplierAlibaba") && !supplierResults && !searchLoading && !error && (
        <div className="text-center py-16">
          <Search size={48} className="mx-auto mb-4 text-slate-200" />
          <p className="text-slate-400">输入关键词搜索{activeTab === "supplier1688" ? "1688" : "阿里国际站"}供应商</p>
          <p className="text-slate-300 text-sm mt-1">支持产品名称、品类关键词</p>
        </div>
      )}
      {(activeTab === "supplier1688" || activeTab === "supplierAlibaba") && !supplierResults && !searchLoading && error && (
        activeTab === "supplier1688" && (errorCode === "AUTH_REQUIRED" || errorCode === "COLLECTION_PAUSED" || (errorCode && SCRAPER_SETTINGS_CODES.has(errorCode)) || errorCode === "SCRAPER_SERVICE_UNAVAILABLE") ? (
          <div className="bg-white rounded-xl border border-amber-200 p-6 text-center">
            <AlertTriangle size={40} className="mx-auto mb-3 text-amber-500" />
            <h3 className="font-semibold text-slate-900 mb-2">{errorCode === "COLLECTION_PAUSED" ? "连续采集异常，已暂停" : errorCode === "AUTH_REQUIRED" ? "需要登录或等待验证冷却" : errorCode === "SCRAPER_SERVICE_UNAVAILABLE" ? "本地采集服务不可用" : "采集许可或频率需要处理"}</h3>
            <p className="text-sm text-slate-500 mb-4">{error}</p>
            <div className="flex items-center justify-center gap-3">
              {errorCode === "COLLECTION_PAUSED" && <Link href="/operations" className="underline">查看恢复时间</Link>}
              {errorCode === "AUTH_REQUIRED" && <button onClick={open1688Login} disabled={loginOpening} className="px-4 py-2 bg-primary text-white rounded-lg text-sm hover:bg-primary-700 inline-flex items-center gap-2">
                <ExternalLink size={14} />
                {loginOpening ? "正在打开登录会话…" : "打开1688登录/验证"}
              </button>}
              {errorCode && SCRAPER_SETTINGS_CODES.has(errorCode) && <Link href={errorCode === "INTEGRATION_DISABLED" ? "/settings#runtime-scraper_1688" : "/settings#scraper-control"} className="px-4 py-2 bg-slate-100 text-slate-700 rounded-lg text-sm hover:bg-slate-200">查看许可与频率</Link>}
              {errorCode === "SCRAPER_SERVICE_UNAVAILABLE" && <StartScraperService serviceOnline={scraperOnline === true} onReady={result=>{setScraperOnline(result.service_ready);setBrowserReady(result.browser_ready);}} />}
            </div>
            {errorCode === "AUTH_REQUIRED" && <p className="mt-3 text-xs text-amber-800">{blockedUntil ? `冷却至 ${new Date(blockedUntil).toLocaleString("zh-CN")}，完成验证后可重新搜索。` : "浏览器连接不代表搜索页已通过验证。请在固定窗口完成验证后重新搜索。"}</p>}
          </div>
        ) : (
          <ErrorState message={error} onRetry={() => handleSupplierSearch(activeTab === "supplier1688" ? "1688" : "alibaba")} />
        )
      )}
      {activeTab === "full" && !fe && !fullEstimateLoading && !error && (
        <div className="text-center py-16">
          <Truck size={48} className="mx-auto mb-4 text-slate-200" />
          <p className="text-slate-400">输入关键词开始全链路分析</p>
          <p className="text-slate-300 text-sm mt-1">自动搜索供应商 + 计算FBA成本 + 利润分析</p>
        </div>
      )}
      {activeTab === "full" && !fe && !fullEstimateLoading && error && (
        <ErrorState message={error} onRetry={handleFullEstimate} />
      )}
    </div>
  );
}
