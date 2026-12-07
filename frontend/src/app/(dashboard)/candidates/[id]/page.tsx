"use client";

import SupplierQuoteFields, { emptyTerms } from "@/components/candidate/SupplierQuoteFields";
import {useWriteRecovery} from "@/components/candidate/WriteRecovery";
import {formatOfficialTopicMetrics} from "@/lib/officialTopicMetrics";
import AuthenticatedLink from "@/components/ui/AuthenticatedLink";
import OfficialRefreshJobs from "@/components/runtime/OfficialRefreshJobs";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  AlertTriangle, ArrowLeft, ArrowRight, BookOpen, Calculator, Check, CheckCircle2,
  Circle, ClipboardCheck, Database, Factory, FileText, FileUp, History, Loader2,
  PackageCheck, RefreshCw, Rocket, Search, ShieldCheck, Store, UploadCloud,
} from "lucide-react";
import { apiFetch as fetch, apiRequest, ApiError } from "@/lib/api";
import type { CandidateWrite } from "@/lib/candidateWrite";
import { evidenceLabel, type FieldEvidence } from "@/lib/fieldEvidence";
import { profitDraftContext } from "@/lib/profitDraft";
import ProductImage from "@/components/product/ProductImage";
import { candidateImage, type CandidateImageContext } from "@/lib/productImageUrl";
import ConceptEconomics, { type ConceptEconomicsData } from "@/components/candidate/ConceptEconomics";
import { candidateWorkspaceHref } from "@/lib/journeyNavigation";
import {FulfillmentLedger, ScenarioLedger, statementFields, exactBoundary, localSecond} from "@/components/candidate/FulfillmentLedger";
import { PlatformFeeCheck } from "@/components/candidate/PlatformFeeCheck";
import ProfitWorkbench from "@/components/profit/ProfitWorkbench";
import MarketBinding from "@/components/market/MarketBinding";
import SourceDetails from "@/components/candidate/SourceDetails";
import OpportunityResearchRefs from "@/components/candidate/OpportunityResearchRefs";
import { ThresholdDetails, type Threshold } from "@/components/candidate/OpportunityProfitScreen";
import CandidateScopeEditor from "@/components/candidate/CandidateScopeEditor";
import EvidenceChanges from "@/components/candidate/EvidenceChanges";
import { DemandInput, RiskReview, UserDecision } from "@/components/candidate/DecisionInputs";

type GateCheck = { status: "passed" | "missing" | "failed"; label: string; value?: number | null; required?: boolean };
type Assessment = {
  decision: string; evidence_completeness: number | null; confidence: number;
  missing_fields: string[]; hard_blockers: string[]; next_actions: string[];
  scoring_version: string; opportunity_index: number; execution_feasibility: number;
  profit_margin_range: [number | null, number | null]; max_risk: string;
  amazon_official_gate?: {
    passed: boolean; checks: Record<string, GateCheck>; next_actions: string[]; note: string;
    conflicts?: Array<{ type: string; severity: "WARNING" | "BLOCKING"; message: string }>;
    active_opportunity_snapshot_id?: string | null; active_api_snapshot_id?: string | null;
  };
  workflow: {
    task_counts: Record<string, number>; due_review_horizons: number[];
    review_schedule?: Array<{launch_id:string;horizon_days:number;due_at:string;timezone:string;status:string;review_id:string|null;current_scope:boolean}>;
    execution_record_count: number; review_count: number;
  };
};
type OpportunitySnapshot = {
  snapshot_id: string; filename: string; marketplace: string; niche_name?: string;
  seller_account_alias?: string;
  report_date: string; imported_at: string; raw_file_hash: string; row_count: number;
  metrics: Record<string, number>; top_search_terms: Array<{ value: string; weight: number }>;
  unmet_demand: string[]; review_topics: string[]; return_topics: string[];
  related_asins?: string[]; browse_node_ids?: string[];
  seasonality?: string[];
  amazon_ai_summaries: string[]; warnings: string[];
  score: { total: number | null; coverage: number; components: Record<string, { score: number; weight: number }> };
};
type ApiSnapshot = {
  snapshot_id: string; asin: string; browse_node_id?: string; product_type?: string; schema?: string; assembled_at?: string; schema_resolution?: {status?:string;limitations?:string[]};
  components?: Record<string, {operation?:string;entity_type?:string;entity_id?:string;marketplace?:string;requested?:boolean;status?:string;cache_hit?:boolean;last_attempt?:{attempted_at?:string;status?:string;error_code?:string|null;http_status?:number|null}|null;last_success?:{observed_at?:string;expires_at?:string;source_evidence_id?:string;report_period?:unknown}|null}>;
  marketplace: string; seller_account_alias?: string; locale?: string; captured_at: string; status: string; cache_hits?: Record<string, boolean>;
  customer_feedback?: {
    next_refresh_at?: string; refresh_interval_days?: number; complete?: boolean;
    available_endpoints?: string[]; failed_endpoints?: string[]; coverage_limitations?: string[];
    cached_at?: string;
    report_periods?: Array<{ endpoint: string; start_date?: string; end_date?: string; label?: string }>;
  };
  review_topics: Array<{ topic: string; mentions?: number; star_rating_impact?: number }>;
  return_topics: Array<{ topic: string; mentions?: number }>;
  listing_requirements: Array<{ field: string; title: string; description?: string }>;
  errors: Array<{ source: string; message: string }>; warnings: string[];
};
type Task = {
  task_id: string; type: string; title: string; status: string; attempts: number; due_at?: string | null;
  last_error?: string; generated?: boolean; details?: Record<string, unknown>;
};
type Project = Omit<CandidateImageContext, "amazon_official"> & {
  opportunity_cost_threshold?: Threshold;
  revision: number; origin_available?: boolean; opportunity_origin?: {opportunity_id:string;conversion_id?:string;concept_snapshot?:{name?:string;version?:number;differentiation?:string;variant?:{name?:string};sales_unit?:{label?:string;units_per_sale?:number}}}; opportunity_origin_history?: any[]; reference_options?: {quote_ids:string[];evidence_ids:string[]}; source?: any; variant?: {name:string;attributes:Record<string,string>}; sales_unit?: {label:string;units_per_sale:number};
  concept_economics?: ConceptEconomicsData | null;
  workflow_stage?: string; user_decision?: {decision:string;reason:string;decided_at:string} | null; system_assessment?: Assessment & {evidence_gate?: Assessment["amazon_official_gate"]};
  project_id: string; name: string; keyword: string; asin?: string; category: string;
  target_market: string; seller_account_alias?: string; target_price?: number; status: string;
  sections: Record<string, Record<string, unknown>>; assessment: Assessment;
  decision_snapshots: unknown[]; tasks: Task[];
  execution_records: Array<{ record_id: string; launch_id?: string; type: string; occurred_at: string; notes: string; data: Record<string, unknown>; retrospective?: boolean; timezone?: string }>;
  reviews: Array<{ review_id: string; launch_id?: string; horizon_days: number; reviewed_at: string; variance: Record<string, { delta: number | null }>; completed?:boolean; eligibility?: {has_observed_values?:boolean}; lessons: string; failure_reasons?: string[] }>;
  overrides: Array<{ override_id: string; decision: string; reason: string; created_at: string }>;
  amazon_official?: {
    opportunity_explorer_snapshots: OpportunitySnapshot[]; active_opportunity_snapshot_id?: string;
    api_snapshots: ApiSnapshot[]; active_api_snapshot_id?: string;
  };
};
type Supplier = {
  offer_id?: string; price_currency?: string; description?: string; title_match?: {tier:string; conflicts?:string[]; missing?:string[]};
  name: string; price_rmb?: number; price_range_rmb?: number[]; moq?: number; location?: string;
  monthly_sales?: number; rating?: number; product_url?: string; supplier_store_url?: string;
  is_factory?: boolean; is_verified?: boolean;
  field_evidence?: Record<string, FieldEvidence>;
};

const STAGES = [
  { key: "amazon_demand", label: "市场需求", tab: "amazon", icon: Database },
  { key: "supplier_match", label: "供应匹配", tab: "supply", icon: Factory },
  { key: "pessimistic_profit", label: "利润压力", tab: "profit-risk", icon: Calculator },
  { key: "risk_review", label: "风险复核", tab: "profit-risk", icon: ShieldCheck },
  { key: "execution", label: "执行复盘", tab: "execution", icon: Rocket },
] as const;
const TABS = [
  ["cockpit", "决策驾驶舱"], ["amazon", "市场证据"], ["supply", "1688 供应匹配"],
  ["profit-risk", "利润与风险"], ["execution", "任务与执行"], ["review", "30/60/90 复盘"], ["evidence", "证据账本"],
] as const;
const LABELS: Record<string, string> = {
  BLOCKED: "已阻断", INSUFFICIENT_DATA: "待补证据", VALIDATE: "继续验证",
  SAMPLE: "可以打样", WATCH: "观察", REJECT: "放弃", LAUNCHED: "已上架",
};
const STAGE_LABELS: Record<string,string> = { COLLECTED:"已收集", RESEARCH:"研究中", INQUIRY:"询价中", SAMPLE:"打样中", PURCHASE:"采购中", LAUNCHED:"已上架", REVIEWED:"已复盘" };
const USER_DECISIONS: Record<string,string> = { CONTINUE:"继续研究", WATCH:"观察", REJECT:"放弃", SAMPLE:"打样" };
const OE_CORE_FIELDS = ["search_term", "search_volume", "conversion_rate", "saturation", "unmet_demand", "ai_summary"];
const OE_FIELD_LABELS: Record<string, string> = {
  marketplace: "站点", niche_id: "Niche ID", niche_name: "Niche 名称", report_date: "报告日期",
  asin: "参考 ASIN", browse_node_id: "Browse Node",
  search_term: "搜索词", search_volume: "搜索量", search_volume_growth: "搜索增长",
  conversion_rate: "转化率", units_sold: "销量", average_price: "平均价格",
  product_count: "产品数", brand_count: "品牌数", seller_count: "卖家数",
  saturation: "竞争饱和度", unmet_demand: "未满足需求", seasonality: "季节趋势",
  review_topic: "评价主题", return_topic: "退货主题", ai_summary: "Amazon AI 摘要",
};

export default function CandidateDetailPage() {
  const params = useParams<{ id: string }>();
  const routeIdRef=useRef(params.id);routeIdRef.current=params.id;
  const [project, setProject] = useState<Project | null>(null);
  const [opportunityResearchRefs, setOpportunityResearchRefs] = useState<any[]>([]);
  const [opportunityResearchRefsMissing, setOpportunityResearchRefsMissing] = useState<string[]>([]);
  const [opportunityResearchRefsLegacy, setOpportunityResearchRefsLegacy] = useState(false);
  const [opportunityResearchRefsState, setOpportunityResearchRefsState] = useState<"idle" | "loading" | "ready" | "error">("idle");
  const [opportunityResearchRefsError, setOpportunityResearchRefsError] = useState("");
  const projectRef = useRef<Project | null>(null);
  const conflictRef = useRef(false);
  const [conflict, setConflict] = useState<{ loaded: boolean; message: string } | null>(null);
  const [tab, setTab] = useState("cockpit");
  const navigateWorkspace = (workspace:string, anchor?:string) => {
    if (!projectRef.current) return;
    const href=candidateWorkspaceHref(projectRef.current.project_id,workspace,anchor,"");
    const target=new URL(href,window.location.origin);
    window.history.pushState(window.history.state,"",target.pathname+target.search);
    setTab(workspace);
    setDeepTarget(anchor || null);
  };
  const [deepTarget, setDeepTarget] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [oeFile, setOeFile] = useState<File | null>(null);
  const [oeMeta, setOeMeta] = useState({ marketplace: "US", seller_account_alias: "default", report_date: "", niche_id: "", niche_name: "" });
  const [oePreview, setOePreview] = useState<any | null>(null);
  const [oeMapping, setOeMapping] = useState<Record<string, string>>({});
  const [amazonForm, setAmazonForm] = useState({ asin: "", browse_node_id: "", product_type: "" });
  const [supplierKeyword, setSupplierKeyword] = useState("");
  const [suppliers, setSuppliers] = useState<Supplier[]>([]);
  const [supplyUsable, setSupplyUsable] = useState(false);
  const [returnTask, setReturnTask] = useState("");
  const [supplyStatus, setSupplyStatus] = useState("来源未标注");
  const [pendingLink, setPendingLink] = useState<{task_id:string; reused:boolean} | null>(null);
  const [supplierForm, setSupplierForm] = useState({
    ...emptyTerms, quantity_min: "", quantity_max: "",
    supplier_name: "", role: "PRIMARY", match_confirmed: false, quoted_price: "",
    moq: "", lead_time_days: "", reason: "", quote_unit_confirmed: false, quote_currency: "", quote_reference: "", quoted_at: "", offer_id: "", variant: "",
  });
  const [riskForm, setRiskForm] = useState({ subject_type: "PATENT", subject_id: "", title: "", relevance: "UNCERTAIN", reason: "" });
  const [taskTitle, setTaskTitle] = useState("");
  const [taskGroup, setTaskGroup] = useState("");
  const [taskDueDate, setTaskDueDate] = useState("");
  const taskRequestRef = useRef<string | null>(null);
  const [execution, setExecution] = useState({ type: "INQUIRY", notes: "", occurred_at: "" });
  const executionRequestRef = useRef<string | null>(null);
  const [review, setReview] = useState({
    settlement:null as Record<string,string>|null, launch_id: "", horizon_days: "30", period_start: "", period_end: "", sales_unit_label: "", units_per_sale: "", data_mode:"unknown", source_reference:"", sold_units:"", selling_price: "", net_profit_per_unit:"", platform_fees_per_unit:"",
    ad_ratio: "", return_rate: "", purchase_cost: "", shipping_cost: "", lessons: "", failure_reasons: "", rule_feedback:"", supersedes_review_id:"",
  });
  const reviewRequestRef = useRef<string | null>(null);
  const deepLaunchInitialized = useRef(false);
  const pollRef = useRef(0);

  const setCurrentProject = (next: Project) => {
    if(next?.project_id!==routeIdRef.current)return;
    if (!Number.isInteger(next?.revision) || next.revision < 1) throw new Error("项目版本缺失，请重新读取后再操作。");
    if (projectRef.current && next.revision < projectRef.current.revision) return;
    projectRef.current = next;
    setProject(next);
  };
  const refreshConflict = async () => {
    const requestedId=params.id;
    try {
      const latest = await apiRequest<Project>(`/api/v1/candidates/${params.id}`);
      if(routeIdRef.current!==requestedId)return;
      setCurrentProject(latest);
      setConflict({ loaded: true, message: "项目已被其他操作更新。已读取最新事实，请核对当前项目和保留的输入后再明确允许重试。" });
    } catch {
      if(routeIdRef.current!==requestedId)return;
      setConflict({ loaded: false, message: "项目已被其他操作更新，但最新版本读取失败。请重新读取后核对；输入已保留。" });
    }
  };
  const candidateWrite: CandidateWrite = async <T,>(suffix: string, init: RequestInit, expectedRevision?: number): Promise<T> => {
    if(params.id!==routeIdRef.current || projectRef.current?.project_id!==params.id)throw new Error("候选对象正在切换，请等待当前候选读取完成。");
    if (conflictRef.current) throw new Error("请先核对最新项目并明确允许重试；输入已保留。");
    const revision = expectedRevision ?? projectRef.current?.revision;
    if (!Number.isInteger(revision) || revision! < 1) throw new Error("项目版本未知，请重新读取后再操作。");
    const headers = new Headers(init.headers);
    headers.set("If-Match", `"${revision}"`);
    try {
      const result=await apiRequest<T>(`/api/v1/candidates/${params.id}${suffix}`, { ...init, headers: Object.fromEntries(headers.entries()) });
      if(routeIdRef.current!==params.id)throw new Error("已离开原候选；操作结果不会应用到当前候选。");
      return result;
    } catch (e) {
      if(routeIdRef.current!==params.id)throw e;
      const detail = e instanceof ApiError ? (e.detail as any)?.detail : null;
      if (e instanceof ApiError && e.status === 409 && detail?.code === "REVISION_CONFLICT") {
        conflictRef.current = true;
        setSupplierForm(current => ({...current, match_confirmed:false, quote_unit_confirmed:false}));
        setConflict({ loaded: false, message: "项目已被其他操作更新，正在读取最新版本；输入已保留。" });
        await refreshConflict();
        const conflictError = new Error("项目版本冲突，请核对页面上的最新事实后再重试；输入已保留。");
        if (typeof detail?.result_id === "string") Object.assign(conflictError, {resultId:detail.result_id});
        throw conflictError;
      }
      if (e instanceof ApiError && typeof detail?.message === "string") throw new ApiError(detail.message, e.status, e.requestId, e.detail);
      throw e;
    }
  };

  const load = async () => {
    const requestedId=params.id;
    try {
      const data = await apiRequest<Project>(`/api/v1/candidates/${params.id}`);
      if(routeIdRef.current!==requestedId)return;
      setCurrentProject(data);
      setAmazonForm(current => ({ ...current, asin: current.asin || data.asin || "" }));

      setOeMeta(current => ({ ...current, marketplace: data.target_market || "US", seller_account_alias: data.seller_account_alias || "default" }));
      setError("");
    } catch (e) {
      if(routeIdRef.current===requestedId)setError(e instanceof Error ? e.message : "候选项目加载失败");
    } finally {
      if(routeIdRef.current===requestedId)setLoading(false);
    }
  };
  const currentProjectId = project?.project_id || "";
  const originOpportunityId = project?.opportunity_origin?.opportunity_id || "";
  const originConversionId = project?.opportunity_origin?.conversion_id || "";
  const loadOpportunityResearchRefs = async (candidateId: string, opportunityId: string, conversionId: string) => {
    const isCurrent = () => {
      const latest = projectRef.current;
      return latest?.project_id === candidateId && latest.opportunity_origin?.opportunity_id === opportunityId &&
        (latest.opportunity_origin?.conversion_id || "") === conversionId;
    };
    setOpportunityResearchRefsState("loading");
    setOpportunityResearchRefsError("");
    try {
      const data = await apiRequest<any>(`/api/v1/opportunities/${encodeURIComponent(opportunityId)}/candidates/${encodeURIComponent(candidateId)}/research-refs`);
      if (!isCurrent()) return;
      if (data.candidate_id && data.candidate_id !== candidateId) return;
      if (data.origin_conversion_id && data.origin_conversion_id !== conversionId) return;
      setOpportunityResearchRefs(Array.isArray(data.refs) ? data.refs : []);
      setOpportunityResearchRefsMissing(Array.isArray(data.missing_snapshot_ids) ? data.missing_snapshot_ids : []);
      setOpportunityResearchRefsLegacy(Boolean(data.hydrated_legacy));
      setOpportunityResearchRefsState("ready");
    } catch (e) {
      if (!isCurrent()) return;
      setOpportunityResearchRefsError(e instanceof Error ? e.message : "来源机会研究引用读取失败");
      setOpportunityResearchRefsState("error");
    }
  };
  useEffect(() => {
    if (!currentProjectId || !originOpportunityId) {
      setOpportunityResearchRefs([]);
      setOpportunityResearchRefsMissing([]);
      setOpportunityResearchRefsLegacy(false);
      setOpportunityResearchRefsState("idle");
      setOpportunityResearchRefsError("");
      return;
    }
    void loadOpportunityResearchRefs(currentProjectId, originOpportunityId, originConversionId);
  }, [currentProjectId, originOpportunityId, originConversionId]);
  useEffect(() => { projectRef.current=null;setProject(null);setLoading(true);conflictRef.current=false;setConflict(null);
    setAmazonForm({asin:"",browse_node_id:"",product_type:""});setOeFile(null);setOePreview(null);setOeMapping({});
    setSupplierForm(current=>({...current,match_confirmed:false,quote_unit_confirmed:false,supplier_name:"",quoted_price:"",moq:"",reason:"",quote_reference:"",quoted_at:"",offer_id:"",variant:"",quote_currency:"",...emptyTerms,quantity_min:"",quantity_max:""}));
    setSuppliers([]);setPendingLink(null);setSupplyUsable(false);setSupplierKeyword("");
    void load(); return () => { pollRef.current += 1; }; }, [params.id]);
  useEffect(() => {
    const query = new URLSearchParams(window.location.search);
    const workspace = query.get("workspace");
    const historyId = query.get("supply_task") || "";
    setReturnTask(/^[a-zA-Z0-9_-]{1,128}$/.test(historyId) ? historyId : "");
    if (workspace && TABS.some(([key]) => key === workspace)) setTab(workspace);
    const taskId = query.get("task_id");
    const horizon = query.get("horizon");
    if (horizon && ["30", "60", "90"].includes(horizon)) setReview(current => ({...current, horizon_days:horizon}));
    const launchId = query.get("launch_id");
    if (launchId) setReview(current => ({...current, launch_id:launchId}));
    setDeepTarget(taskId ? `task-${taskId}` : horizon ? "review-form" : query.get("anchor"));
  }, [params.id]);
  useEffect(() => {
    const onPopState=()=>{
      const query=new URLSearchParams(window.location.search), workspace=query.get("workspace") || "cockpit";
      if(TABS.some(([key])=>key===workspace))setTab(workspace);
      const taskId=query.get("task_id"), horizon=query.get("horizon");
      if(horizon && ["30","60","90"].includes(horizon))setReview(current=>({...current,horizon_days:horizon}));
      if(query.get("launch_id"))setReview(current=>({...current,launch_id:query.get("launch_id") || ""}));
      setDeepTarget(taskId?`task-${taskId}`:horizon?"review-form":query.get("anchor"));
    };
    window.addEventListener("popstate",onPopState);return()=>window.removeEventListener("popstate",onPopState);
  }, []);
  useEffect(() => {
    if (!project || !deepTarget) return;
    const frame = window.requestAnimationFrame(() => {
      const target = document.getElementById(deepTarget);
      if (target) {
        let parent: HTMLElement | null = target;
        while (parent) { if (parent instanceof HTMLDetailsElement) parent.open = true; parent = parent.parentElement; }
        target.scrollIntoView({behavior:"smooth",block:"start"}); target.focus({preventScroll:true});
      }
      else setNotice("目标项目可能已变化，请在当前工作区核对。");
      setDeepTarget(null);
    });
    return () => window.cancelAnimationFrame(frame);
  }, [project, tab, deepTarget]);

  useEffect(() => {
    if (!project || !review.launch_id || deepLaunchInitialized.current) return;
    const launch = project.execution_records.find(item => item.type === "LAUNCH" && item.launch_id === review.launch_id) as any;
    if (!launch) return;
    deepLaunchInitialized.current = true;
    const date = new Date(launch.occurred_at);
    const start = Number.isNaN(date.getTime()) ? "" : new Date(date.getTime()-date.getTimezoneOffset()*60000).toISOString().slice(0,19);
    setReview(current=>({...current,period_start:current.period_start || start,sales_unit_label:current.sales_unit_label || launch.sales_unit?.label || "",units_per_sale:current.units_per_sale || launch.sales_unit?.units_per_sale?.toString() || ""}));
  }, [project, review.launch_id]);


  const run = async <T,>(key: string, action: () => Promise<T>, success?: string): Promise<T | null> => {
    const operationOwner=params.id;
    setBusy(key); setError(""); setNotice("");
    try {
      const result = await action();
      if(routeIdRef.current!==operationOwner)return null;
      if (success) setNotice(success);
      return result;
    } catch (e) {
      if(routeIdRef.current!==operationOwner)return null;
      setError(e instanceof Error ? e.message : "操作失败");
      return null;
    } finally {
      if(routeIdRef.current===operationOwner)setBusy("");
    }
  };

  const importOE = async () => {
    if (!oeFile) return setError("请选择从 Seller Central 下载的 CSV 或 XLSX 报告");
    const form = new FormData();
    form.append("file", oeFile);
    Object.entries(oeMeta).forEach(([key, value]) => form.append(key, value));
    form.append("column_mapping_json", JSON.stringify(oeMapping));
    await run("oe", async () => {
      const data = await candidateWrite<{ project: Project; snapshot: OpportunitySnapshot; official_refresh?: { status?: string; reason?: string; job_id?: string } }>("/opportunity-explorer/import", { method: "POST", body: form });
      setCurrentProject(data.project);
      setOeFile(null);
      setOePreview(null);
      setOeMapping({});
      const importedSnapshot = data.snapshot;
      setAmazonForm(current => ({
        ...current,
        asin: data.project?.asin || current.asin || importedSnapshot.related_asins?.[0] || "",
        browse_node_id: current.browse_node_id || (importedSnapshot.browse_node_ids?.length === 1 ? importedSnapshot.browse_node_ids[0] : ""),
      }));
      const officialRefresh = data.official_refresh;
      setNotice(
        officialRefresh?.status === "queued"
          ? "官方报告已归档；补充任务已排队，可在下方任务记录中读取。"
          : officialRefresh?.status === "complete"
          ? "官方报告及可用的官方 API 组件已归档，请查看各组件覆盖范围。"
          : officialRefresh?.status === "partial"
          ? "官方报告已归档；API 仅取得部分组件，请查看下方覆盖和失败原因。"
          : `官方报告已归档。${officialRefresh?.reason || "Amazon 官方 API 证据可在下方继续补充。"}`
      );
      return data;
    });
  };

  const previewOE = async () => {
    if (!oeFile) return setError("请先选择官方报告");
    const form = new FormData(); form.append("file", oeFile);
    await run("oe-preview", async () => {
      const res = await fetch(`/api/v1/candidates/${params.id}/opportunity-explorer/preview`, { method: "POST", body: form });
      const payload = await res.json();
      if (!res.ok || !payload.success) throw new Error(payload.detail || payload.message || "字段预览失败");
      setOePreview(payload.data);
      setOeMapping(payload.data.detected_mapping || {});
      return payload.data;
    }, "字段识别完成，请确认站点、报告日期和映射后再归档。");
  };

  const search1688 = async (force = false) => {
    if (!supplierKeyword.trim()) return setError("请输入 1688 搜索关键词");
    if (conflictRef.current) return setError("请先核对最新项目并明确允许重试；输入已保留。");
    if (!Number.isInteger(projectRef.current?.revision)) return setError("项目版本未知，请重新读取后再操作。");
    setSupplierForm(current => ({ ...current, match_confirmed: false }));
    const startedRevision = projectRef.current?.revision;
    const token = pollRef.current + 1; pollRef.current = token;
    await run("supplier-search", async () => {
      const submit = await fetch("/api/v1/supply-chain/search/1688-task", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ keyword: supplierKeyword.trim(), page: 1, page_size: 20, sort: "default", tags: [], force_refresh: force }),
      });
      const payload = await submit.json();
      if (!payload.success) throw new Error(payload.message || "1688 采集任务提交失败");
      for (let attempt = 0; attempt < 50; attempt += 1) {
        if (pollRef.current !== token) return;
        await new Promise(resolve => setTimeout(resolve, attempt ? 1400 : 350));
        const response = await fetch(`/api/v1/supply-chain/search/1688-task/${payload.data.task_id}`);
        const status = await response.json();
        if (pollRef.current !== token) return;
        if (!status.success) {
          setSupplyStatus("本次采集失败，已保留此前的结果");
          throw new Error(status.message || "采集状态读取失败");
        }
        if (status.data?.task?.status === "succeeded") {
          const result = status.data?.result || {};
          setSuppliers(result.results || result.suppliers || []);
          setSupplyStatus(result.source || "来源未标注");
          setSupplyUsable(["1688", "1688_snapshot"].includes(result.source) && result.quality_gate?.passed === true);
          const link = { task_id: payload.data.task_id as string, reused: Boolean(payload.data.reused) };
          setPendingLink(link);
          const linked = await candidateWrite<Project>("/supply-search-links", {
            method: "POST", body: JSON.stringify(link),
          }, startedRevision);
          setCurrentProject(linked);
          setPendingLink(null);
          setNotice(payload.data.reused ? "已复用 24 小时内同条件采集记录。" : "1688 采集完成，请选择并确认规格匹配供应商。");
          return;
        }
        if (status.data?.task?.status === "failed") throw new Error(status.data.task.error || "1688 采集失败");
      }
      throw new Error("1688 采集超时");
    });
  };

  const linkPendingSupply = async () => {
    if (!pendingLink) return;
    const linked = await run("supply-link", () => candidateWrite<Project>("/supply-search-links", { method: "POST", body: JSON.stringify(pendingLink) }));
    if (linked) { setCurrentProject(linked); setPendingLink(null); setNotice("已绑定保留的采集记录。"); }
  };

  const confirmSupplier = async () => {
    const {quote_unit_confirmed, ...supplierValues} = supplierForm;
    const body = {
      ...supplierValues,
      quote_sales_unit: quote_unit_confirmed && project?.sales_unit ? project.sales_unit : null,
      quote_currency: supplierForm.quote_currency || null,
      quote_source: supplierForm.quote_source || null,
      freight_terms: supplierForm.freight_terms || null,
      quantity_min: supplierForm.quantity_min ? Number(supplierForm.quantity_min) : null,
      quantity_max: supplierForm.quantity_max ? Number(supplierForm.quantity_max) : null,
      quoted_at: supplierForm.quoted_at ? new Date(`${supplierForm.quoted_at}T00:00:00`).toISOString() : null,
      quoted_price: supplierForm.quoted_price ? Number(supplierForm.quoted_price) : null,
      moq: supplierForm.moq ? Number(supplierForm.moq) : null,
      lead_time_days: supplierForm.lead_time_days ? Number(supplierForm.lead_time_days) : null,
    };
    const data = await run("supplier-confirm", () => candidateWrite<Project>(
      "/supplier-confirmations",
      { method: "POST", body: JSON.stringify(body) },
    ));
    if (data) {
      setCurrentProject(data); setNotice("供应商匹配已归档；正式报价资格取决于完整的报价依据与规格。");
    }
  };

  const loadSupplyRecord = async (taskId: string) => {
    setSupplierForm(current => ({ ...current, match_confirmed: false }));
    await run(`supply-record-${taskId}`, async () => {
      const response = await fetch(`/api/v1/supply-chain/search/1688-history/${taskId}`);
      const payload = await response.json();
      if (!response.ok || !payload.success) throw new Error(payload.message || "采集记录读取失败");
      const snapshot = payload.data?.snapshot || {};
      const runRecord = payload.data?.run || {};
      setSuppliers(snapshot.results || snapshot.suppliers || []);
      setSupplyStatus(snapshot.source || "来源未标注");
      setSupplyUsable(["1688", "1688_snapshot"].includes(snapshot.source) && snapshot.quality_gate?.passed === true);
      if (runRecord.keyword) setSupplierKeyword(runRecord.keyword);
      if (taskId === returnTask && runRecord.task_id === taskId && runRecord.status === "succeeded" && snapshot.quality_gate?.passed) {
        setPendingLink({ task_id: taskId, reused: true });
        setReturnTask("");
      }
      setNotice(`已读取采集记录 ${taskId}，不会重新采集。`);
      return payload.data;
    });
  };

  const recovery = useWriteRecovery(params.id, project?.revision, candidateWrite);
  const postProject = async (key: string, suffix: string, body: unknown, success: string) => {
    const data = await run(key, () => recovery.send<Project>(suffix, body));
    if (data) {
      const reused = suffix==="/tasks" && data.revision===project?.revision;
      setCurrentProject(data);
      setNotice(reused ? "已复用已有任务，未新增。" : success);
      return true;
    }
    return false;
  };
  const updateTask = async (taskId: string, status: string) => {
    const data = await run(`task-${taskId}`, () => candidateWrite<Project>(
      `/tasks/${taskId}`,
      { method: "PATCH", body: JSON.stringify({ status }) },
    ));
    if (data) setCurrentProject(data);
  };

  const updateTaskDeadline = async (taskId: string, dueDate: string | null) => {
    const data = await run(`task-${taskId}`, () => candidateWrite<Project>(`/tasks/${taskId}`, {
      method: "PATCH", body: JSON.stringify({due_at:dueDate ? new Date(`${dueDate}T23:59:59`).toISOString() : null}),
    }));
    if (data) {setCurrentProject(data);setNotice("任务截止日期已更新。");return true;}
    return false;
  };

  const official = project?.amazon_official;
  const cover = project ? candidateImage(project) : null;
  const assessment: (Assessment & {evidence_gate?: Assessment["amazon_official_gate"]}) | undefined = project?.system_assessment || project?.assessment;
  const gate = assessment?.evidence_gate || assessment?.amazon_official_gate;
  const activeOE = (official?.opportunity_explorer_snapshots || []).find(item => item.snapshot_id === gate?.active_opportunity_snapshot_id);
  const latestApi = (official?.api_snapshots || []).find(item => item.snapshot_id === gate?.active_api_snapshot_id);

  if (loading) return <div className="grid min-h-[60vh] place-items-center"><Loader2 className="animate-spin text-amber-600" /></div>;
  if (!project) return <div className="mx-auto max-w-4xl rounded-xl bg-red-50 p-5 text-red-700">{error || "候选产品不存在"}</div>;

  return (
    <div className="mx-auto max-w-[1440px] space-y-5 pb-16 text-slate-900">
      <Link href="/candidates" className="inline-flex items-center gap-1.5 text-sm text-slate-500 hover:text-slate-900"><ArrowLeft size={15} /> 返回选品工作台</Link>

      <header className="border-b border-slate-200 pb-4"><div className="flex flex-wrap items-center gap-4"><figure className="shrink-0"><ProductImage source={cover?.source || "amazon"} url={cover?.url} fallbackAmazon={cover?.fallbackAmazon} showSource title={project.name} className="h-20 w-20" detail /></figure><div className="flex-1"><p className="text-sm text-slate-500">{project.target_market} · {project.keyword || "未填写关键词"}</p><h1 className="mt-1 text-3xl font-semibold tracking-tight">{project.name}</h1><p className="mt-2 text-sm text-slate-500">执行：{STAGE_LABELS[project.workflow_stage || ""] || "未知"} · 人工决定：{USER_DECISIONS[project.user_decision?.decision || ""] || "未记录"} · ASIN {project.asin || "待绑定"}</p></div><p className="text-sm font-medium">系统评估：{LABELS[assessment?.decision || ""] || assessment?.decision || "未知"}</p></div></header>

      {project.opportunity_origin && <details className="rounded-xl border border-slate-200 bg-white p-4 text-sm"><summary className="cursor-pointer">来源方案：{project.opportunity_origin.concept_snapshot?.name || "产品方案"} · 版本 {project.opportunity_origin.concept_snapshot?.version ?? "未知"}</summary><p className="mt-2 text-slate-600">规格：{project.opportunity_origin.concept_snapshot?.variant?.name || "未知"} · 销售单位：{project.opportunity_origin.concept_snapshot?.sales_unit?.label || "未知"}（{project.opportunity_origin.concept_snapshot?.sales_unit?.units_per_sale ?? "未知"}件）</p><p className="mt-1 text-slate-600">差异化：{project.opportunity_origin.concept_snapshot?.differentiation || "未填写"}</p>{project.origin_available === false ? <p className="mt-2 text-slate-600">来源机会已移除，此处保留创建候选时的资料。</p> : <Link className="mt-2 inline-block text-blue-700 underline" href={`/opportunities/${project.opportunity_origin.opportunity_id}`}>返回来源机会</Link>}<OpportunityOriginHistory origins={project.opportunity_origin_history || []} snapshots={project.decision_snapshots || []} /><OpportunityResearchRefs status={opportunityResearchRefsState} refs={opportunityResearchRefs} missingSnapshotIds={opportunityResearchRefsMissing} hydratedLegacy={opportunityResearchRefsLegacy} error={opportunityResearchRefsError} onRetry={() => void loadOpportunityResearchRefs(currentProjectId, originOpportunityId, originConversionId)} /></details>}
      {recovery.panel}
      {conflict && <div role="alert" className="rounded-2xl border border-amber-300 bg-amber-50 p-5 text-sm text-amber-950"><p className="font-semibold">项目版本冲突</p><p className="mt-2">{conflict.message}</p>{conflict.loaded ? <><p className="mt-2">当前版本 {project.revision} · 系统评估 {LABELS[assessment?.decision || ""] || assessment?.decision || "未知"} · 执行阶段 {STAGE_LABELS[project.workflow_stage || ""] || "未知"}</p><button type="button" className="btn-dark mt-3" onClick={() => { conflictRef.current = false; setConflict(null); }}>我已核对最新项目，允许手动重试</button></> : <button type="button" className="btn-light mt-3" onClick={() => void refreshConflict()}>重新读取最新项目</button>}</div>}
      {(notice || error) && <div className={`flex items-start gap-2 rounded-xl border px-4 py-3 text-sm ${error ? "border-red-200 bg-red-50 text-red-700" : "border-emerald-200 bg-emerald-50 text-emerald-800"}`}>
        {error ? <AlertTriangle size={17} className="mt-0.5 shrink-0" /> : <CheckCircle2 size={17} className="mt-0.5 shrink-0" />}<span>{error || notice}</span>
      </div>}

      <nav aria-label="项目流程导航" className="work-tabs">
        {[["cockpit","概览"],["amazon","市场资料"],["supply","供货"],["profit-risk","执行与复盘"]].map(([key,label])=>{const selected=key==="profit-risk" ? ["profit-risk","execution","review","evidence"].includes(tab) : tab===key;return <button key={key} onClick={()=>navigateWorkspace(key)} aria-current={selected?"page":undefined} className="work-tab">{label}</button>;})}
      </nav>
      {["profit-risk","execution","review","evidence"].includes(tab) && <nav aria-label="执行工作区" className="flex gap-4 overflow-x-auto border-b border-slate-200">{[["profit-risk","利润与风险"],["execution","任务与执行"],["review","复盘"],["evidence","证据账本"]].map(([key,label])=><button key={key} onClick={()=>navigateWorkspace(key)} aria-current={tab===key?"page":undefined} className={`whitespace-nowrap border-b-2 px-1 py-3 text-sm ${tab===key?"border-blue-600 text-blue-700":"border-transparent text-slate-500"}`}>{label}</button>)}</nav>}

      {tab === "cockpit" && project.concept_economics && <ConceptEconomics data={project.concept_economics} onProfit={() => navigateWorkspace("profit-risk", "profit-scenarios")} />}
      {tab === "cockpit" && project.target_market === "US" && <SamplingCosts project={project}
        onProfit={() => navigateWorkspace("profit-risk", "profit-scenarios")} onSupply={() => navigateWorkspace("supply")} />}
      {tab === "cockpit" && <CandidateScopeEditor project={project} write={candidateWrite} onProject={next => { setCurrentProject(next); setSupplierForm(current => ({...current, match_confirmed:false, quote_unit_confirmed:false})); }} />}
      {tab === "cockpit" && <Cockpit project={project} gate={gate} setTab={setTab} navigateWorkspace={navigateWorkspace} busy={busy} onAnalyze={() => postProject("analyze", "/analyze", { include_ai: false }, "市场、风险和辅助证据已重新归档。")} onEvaluate={() => postProject("evaluate", "/evaluate", {}, "已保存新的决策快照。")} />}
      {tab === "cockpit" && <details className="rounded-xl border border-slate-200 bg-white p-4"><summary className="cursor-pointer font-medium">变化与证据摘要</summary><div className="mt-4"><EvidenceChanges projectId={project.project_id} revision={project.revision} write={candidateWrite} onProject={setCurrentProject} candidateConflict={Boolean(conflict)} /></div></details>}
      {tab === "cockpit" && <UserDecision id={project.project_id} onProject={setCurrentProject} write={candidateWrite} />}
      {tab === "cockpit" && <Link href={`/candidates/${project.project_id}/decision-sheet`} className="inline-flex rounded-xl border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700">查看并打印决策单</Link>}
      {tab === "amazon" && <><details id="market-binding" tabIndex={-1} className="rounded-xl border border-slate-200 bg-white p-4"><summary className="cursor-pointer font-medium">导入或选择市场文件</summary><div className="mt-4"><MarketBinding validIds={project.reference_options?.evidence_ids || []} bindings={(project.sections.market?.market_import_bindings || []) as any[]} keyword={project.keyword} write={candidateWrite} onProject={setCurrentProject} /></div></details><details id="demand-input" tabIndex={-1} className="rounded-xl border border-slate-200 bg-white p-4"><summary className="cursor-pointer font-medium">手工需求资料</summary><div className="mt-4"><DemandInput id={project.project_id} keyword={project.keyword} bundles={(project.sections.market?.demand_bundles || []) as any[]} onProject={setCurrentProject} write={candidateWrite} /></div></details><AmazonPanel
        project={project} file={oeFile} setFile={(next: File | null) => { setOeFile(next); setOePreview(null); setOeMapping({}); }} meta={oeMeta} setMeta={setOeMeta}
        previewOE={previewOE} oePreview={oePreview} oeMapping={oeMapping} setOeMapping={setOeMapping}
        importOE={importOE} activeOE={activeOE} latestApi={latestApi} amazonForm={amazonForm}
        setAmazonForm={setAmazonForm} busy={busy} write={candidateWrite} onProject={setCurrentProject} onGenerateTasks={(snapshotId:string)=>postProject("official-followup", `/amazon-official/${encodeURIComponent(snapshotId)}/followup-tasks`, {}, "已处理当前洞察；符合条件的核验任务已保存，已有任务不会重复。")} reviewLatest={async()=>{conflictRef.current=true;await refreshConflict();}}
      /></>}
      {tab === "supply" && <>
        <div className="mb-4 flex flex-wrap items-center gap-3">
          <Link className="btn-light" href={`/supply-chain?tab=supplier1688&candidate_id=${encodeURIComponent(project.project_id)}&keyword=${encodeURIComponent(supplierKeyword.trim())}`}>在独立找货页核对详情</Link>
          {returnTask && <button className="btn-light" disabled={Boolean(busy)} onClick={() => loadSupplyRecord(returnTask)}>读取带回的采集记录（核对后再绑定）</button>}
        </div><SourceDetails project={project} write={candidateWrite} onProject={next => { setCurrentProject(next); setSupplierForm(current => ({...current, match_confirmed:false, quote_unit_confirmed:false})); }} /><SupplyPanel
        keyword={supplierKeyword} setKeyword={setSupplierKeyword} search={() => search1688(false)}
        refresh={() => search1688(true)} pendingLink={pendingLink} linkPending={linkPendingSupply} conflict={Boolean(conflict)} suppliers={suppliers} supplyUsable={supplyUsable} supplyStatus={supplyStatus} busy={busy}
        selectSupplier={supplier => {
          setSupplierForm(current => ({ ...current, ...emptyTerms, supplier_name: supplier.name,
            match_confirmed: false, quoted_price: "", moq: "", quantity_min: "", quantity_max: "",
            reason: "", quote_unit_confirmed: false, quote_currency: "", quote_reference: "", quoted_at: "",
            offer_id: supplier.offer_id || "", variant: "", lead_time_days: "" }));
        }}
        form={supplierForm} setForm={(next: typeof supplierForm) => setSupplierForm(current => { const changed = ["supplier_name","quoted_price","moq","reason","quote_currency","quote_reference","quoted_at","offer_id","variant","sku_id","quantity_min","quantity_max","freight_terms","quote_source"].some(key => next[key as keyof typeof next] !== current[key as keyof typeof current]); return changed ? {...next,match_confirmed:false,quote_unit_confirmed:false} : next; })} confirm={confirmSupplier} project={project}
        loadRecord={loadSupplyRecord}
      /></>}
      <div hidden={tab !== "profit-risk"}><ProfitRiskPanel
        busy={busy} project={project} setProject={setCurrentProject} write={candidateWrite} candidateConflict={Boolean(conflict)} riskForm={riskForm} setRiskForm={setRiskForm}
        saveRisk={async () => {
          if (await postProject("risk", "/risk-relevance", riskForm, "风险相关性复核已归档并重新执行门禁。")) {
            setRiskForm({ subject_type: "PATENT", subject_id: "", title: "", relevance: "UNCERTAIN", reason: "" });
          }
        }}
      /></div>
      {tab === "execution" && <div className="space-y-5"><FulfillmentLedger key={project.project_id} project={project} busy={busy} post={postProject}/><ExecutionPanel
        project={project} taskTitle={taskTitle} setTaskTitle={(value:string) => {setTaskTitle(value);taskRequestRef.current=null}} taskGroup={taskGroup} setTaskGroup={(value:string) => {setTaskGroup(value);taskRequestRef.current=null}} taskDueDate={taskDueDate} setTaskDueDate={(value:string) => {setTaskDueDate(value);taskRequestRef.current=null}} busy={busy}
        createTask={async () => { const requestId = taskRequestRef.current || crypto.randomUUID(); taskRequestRef.current = requestId; if (await postProject("task", "/tasks", { type: "DATA", title: taskTitle, request_id:requestId, ...(taskGroup ? {action_key:`gate:${taskGroup}`} : {}), ...(taskDueDate ? {due_at:new Date(`${taskDueDate}T23:59:59`).toISOString()} : {}) }, "任务已加入本项目。")) {setTaskTitle("");setTaskGroup("");setTaskDueDate("");taskRequestRef.current=null;} }}
        updateTask={updateTask} updateTaskDeadline={updateTaskDeadline} execution={execution} setExecution={(next: typeof execution) => { executionRequestRef.current = null; setExecution(next); }}
        saveExecution={async () => {
          const requestId = executionRequestRef.current || crypto.randomUUID(); executionRequestRef.current = requestId;
          const body = {type:execution.type, notes:execution.notes, request_id:requestId, ...(execution.occurred_at ? {occurred_at:new Date(execution.occurred_at).toISOString()} : {}), ...(execution.type === "LAUNCH" ? {timezone:Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Shanghai"} : {})};
          if (await postProject("execution", "/execution-records", body, "执行记录已保存。")) {setExecution(current => ({...current, notes:"", occurred_at:""})); executionRequestRef.current = null;}
        }}
      /></div>}
      {tab === "review" && <ReviewPanel project={project} form={review} setForm={(next: typeof review) => {reviewRequestRef.current=null;setReview(next);}} busy={busy} onExecution={() => navigateWorkspace("execution", "execution-log")} save={async () => {
        const actualKeys = ["sold_units", "selling_price", "net_profit_per_unit", "platform_fees_per_unit", "ad_ratio", "return_rate", "purchase_cost", "shipping_cost"];
        const batch=project.execution_records.find(r=>r.launch_id===review.launch_id);
        const due=project.system_assessment?.workflow?.review_schedule?.find(r=>r.launch_id===review.launch_id && r.horizon_days===Number(review.horizon_days))?.due_at;
        const numeric = review.settlement ? {sold_units:Number(review.sold_units),settlement:Object.fromEntries(Object.entries(review.settlement).map(([k,v])=>[k,Number(v)]))} : Object.fromEntries(actualKeys.filter(key => review[key as keyof typeof review] !== "").map(key => [key, Number(review[key as keyof typeof review])]));
        const actual = {period_start:exactBoundary(review.period_start,batch?.occurred_at),period_end:exactBoundary(review.period_end,due),currency:"USD",sales_unit:{label:review.sales_unit_label,units_per_sale:Number(review.units_per_sale)},data_mode:review.data_mode,source_reference:review.source_reference,...numeric};
        const requestId=reviewRequestRef.current || crypto.randomUUID(); reviewRequestRef.current=requestId;
        const body = { launch_id:review.launch_id, horizon_days: Number(review.horizon_days), request_id:requestId, actual, lessons: review.lessons, rule_feedback:review.rule_feedback, failure_reasons: review.failure_reasons.split(/[,，]/).map(item => item.trim()).filter(Boolean), ...(review.supersedes_review_id ? {supersedes_review_id:review.supersedes_review_id} : {}) };
        if (await postProject("review", "/reviews", body, `${review.horizon_days} 天复盘已归档。`)) {reviewRequestRef.current=null;setReview(current => ({ ...current, lessons: "", failure_reasons: "",rule_feedback:"",supersedes_review_id:"" }));}
      }} />}
      {tab === "evidence" && <EvidenceLedger project={project} />}
    </div>
  );
}

function OpportunityOriginHistory({ origins, snapshots }: { origins: any[]; snapshots: any[] }) {
  const priorResearch = origins.filter((origin) => Object.prototype.hasOwnProperty.call(origin || {}, "research_refs"));
  const baselines = snapshots.filter((snapshot: any) => snapshot?.snapshot_kind === "opportunity_reuse_baseline");
  if (!origins.length && !baselines.length) return null;
  return <section className="mt-4 space-y-3 border-t border-slate-100 pt-3">
    {origins.length > 0 && <details>
      <summary className="cursor-pointer text-xs text-slate-600">历史关联 {origins.length} 次 · 原方案与报价保持历史</summary>
      <div className="mt-3 space-y-2">{origins.slice().reverse().map((origin:any,index:number) => <div key={`${origin.conversion_id || origin.concept_version_id || "origin"}-${index}`} className="rounded-lg bg-slate-50 p-3 text-xs">
        <p className="font-medium">{origin.concept_snapshot?.name || "产品方案"} · 版本 {origin.concept_snapshot?.version ?? "未知"} · {origin.converted_at || "时间未知"}</p>
        <p className="mt-1 text-slate-600">货源：{origin.match_snapshot?.supplier_name || origin.match_snapshot?.offer_id || "未知"} · 报价：{origin.quote_snapshot ? `${origin.quote_snapshot.quote_currency || "币种未知"} ${origin.quote_snapshot.quoted_price ?? "未知"} · MOQ ${origin.quote_snapshot.moq ?? "未知"} · 数量档 ${origin.quote_snapshot.quantity_min ?? "不限"}–${origin.quote_snapshot.quantity_max ?? "不限"} · ${origin.quote_snapshot.quoted_at || "日期未知"} · v${origin.quote_snapshot.quote_version ?? "未知"} · ${origin.quote_snapshot.match_confirmed ? "已核对" : "待核对"}` : "未选报价"}</p>
        {origin.concept_benchmark && <details className="mt-2 border-t border-slate-200 pt-2">
          <summary className="cursor-pointer text-blue-700">当时的方案报价对照</summary>
          <p className="mt-1">目标售价 {origin.concept_benchmark.target_price_usd == null ? "未知" : `USD ${origin.concept_benchmark.target_price_usd}`} · {origin.concept_benchmark.sales_unit?.label || "销售单位未知"}（{origin.concept_benchmark.sales_unit?.units_per_sale ?? "未知"} 件）</p>
          {(origin.concept_benchmark.prices || []).map((price: any) => <p key={price.asin} className="mt-1">{price.asin} · {price.price_min_usd == null ? "未取得报价" : `USD ${price.price_min_usd}–${price.price_max_usd}`}{price.snapshot_id && <> · <Link className="text-blue-700 underline" href={`/opportunities/${encodeURIComponent(origin.opportunity_id)}?workspace=references&anchor=opportunity-research&decision_research=${encodeURIComponent(price.snapshot_id)}`}>报价出处</Link></>}</p>)}
          {origin.concept_benchmark.fee_reference && <p className="mt-1">参考费用估算 USD {origin.concept_benchmark.fee_reference.amount_usd} · {origin.concept_benchmark.fee_reference.fulfillment}</p>}
        </details>}
        {origin.research_refs === undefined ? <p className="mt-1 text-amber-800">此历史转换未冻结研究引用；适用范围未知。</p> : origin.research_refs.length === 0 ? <p className="mt-1 text-slate-500">此历史选择未包含匹配的价格、费用或上架限制研究。</p> : <details className="mt-2 border-t border-slate-200 pt-2"><summary className="cursor-pointer text-blue-700">历史研究引用 {origin.research_refs.length} 项</summary><div className="mt-2 space-y-2">{origin.research_refs.map((ref:any,refIndex:number)=><div key={`${ref.snapshot_id}:${ref.component_key}:${refIndex}`} className="rounded border border-slate-200 bg-white p-2"><p>{ref.operation} · {ref.asin || "ASIN 未知"} · {ref.marketplace || "站点未知"} · {ref.observed_at || "观察时间未知"}</p><pre className="mt-1 max-h-36 overflow-auto whitespace-pre-wrap break-words text-[10px] text-slate-500">{JSON.stringify(ref.payload ?? null,null,2)}</pre></div>)}</div></details>}
      </div>)}</div>
    </details>}
    {baselines.length > 0 && <details>
      <summary className="cursor-pointer text-xs text-slate-600">复用前评估快照 {baselines.length} 份 · 原预测没有覆盖</summary>
      <div className="mt-3 space-y-2">{baselines.slice().reverse().map((snapshot:any,index:number)=>{
        const assessment=snapshot.assessment || {};
        const system=snapshot.system_assessment || {};
        const decision=assessment.decision || system.decision || "未知";
        const margin=assessment.profit_margin_range || system.profit_margin_range;
        const marginValues=Array.isArray(margin) ? margin : null;
        const safeMargin=marginValues && marginValues.length===2 && marginValues.every((value:any)=>value!==null && value!=="" && Number.isFinite(Number(value))) ? `${Number(marginValues[0])}%–${Number(marginValues[1])}%` : "未知";
        return <details key={`${snapshot.snapshot_id || "baseline"}-${index}`} className="rounded-lg bg-slate-50 p-3 text-xs">
          <summary className="cursor-pointer">{snapshot.created_at || "时间未知"} · 决策 {decision} · 利润预测 {safeMargin}</summary>
          <p className="mt-2 text-slate-600">人工决定：{snapshot.user_decision?.decision || "未记录"} · 工作阶段：{snapshot.workflow_stage || "未知"}</p>
          <pre className="mt-2 max-h-56 overflow-auto whitespace-pre-wrap break-words rounded bg-white p-2 text-[10px] text-slate-500">{JSON.stringify({ assessment: snapshot.assessment, system_assessment: snapshot.system_assessment, cost: snapshot.sections?.cost, user_decision: snapshot.user_decision }, null, 2)}</pre>
        </details>;
      })}</div>
    </details>}
  </section>;
}

function Cockpit({ project, gate, setTab, navigateWorkspace, busy, onAnalyze, onEvaluate }: any) {
  const checks = gate?.checks || {};
  const gaps = (gate?.readiness_gaps || project.system_assessment?.readiness_gaps || []).filter((item:any)=>item.status !== "passed");
  const blockers = project.system_assessment?.hard_blockers || project.assessment?.hard_blockers || [];
  const destination = (key:string): [string,string] => {
    const targets:Record<string,[string,string]> = {
      amazon_demand:["amazon","market-binding"],
      amazon_gap_or_competition:["amazon","demand-input"],
      customer_feedback:["amazon","official-research"],
      supplier_match:["supply","supplier-confirmations"],
      supplier_freshness:["supply","supplier-confirmations"],
      formal_cost:["profit-risk","profit-scenarios"],
      pessimistic_profit:["profit-risk","profit-scenarios"],
      cost_freshness:["profit-risk","profit-scenarios"],
      cash_pressure:["profit-risk","profit-scenarios"],
      risk_review:["profit-risk","risk-review"],
      evidence_conflicts:["profit-risk","risk-review"],
      hard_blocker:["profit-risk","risk-review"],
    };
    if (key === "return_risk_review") {
      const taskId=(checks.return_risk_review?.task_ids || []).find((id:string)=>(project.tasks || []).some((task:Task)=>task.task_id===id));
      return taskId ? ["execution",`task-${taskId}`] : ["amazon","official-research"];
    }
    return targets[key] || ["cockpit","gate-overview"];
  };
  return <section id="gate-overview" tabIndex={-1} className="rounded-xl border border-slate-200 bg-white p-5"><div className="flex flex-wrap items-center justify-between gap-2"><h2 className="text-xl font-semibold">打样条件</h2><span className={`rounded-full px-3 py-1 text-xs font-medium ${gate?.passed ? "bg-emerald-100 text-emerald-800" : "bg-amber-100 text-amber-800"}`}>{gate?.passed ? "条件已通过" : "条件未通过"}</span></div>
    {blockers.length>0 && <div role="alert" className="mt-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800"><strong>阻断项</strong>{blockers.map((item:any,index:number)=><p key={index} className="mt-1">{typeof item === "string" ? item : item.message || item.label || "存在阻断，需核对风险"}</p>)}</div>}
    {gate?.conflicts?.length > 0 && <div className="mt-4 space-y-2">{gate.conflicts.map((item:any)=><p key={`${item.type}-${item.message}`} className={`rounded-lg p-3 text-sm ${item.severity === "BLOCKING" ? "bg-red-50 text-red-800" : "bg-amber-50 text-amber-800"}`}>{item.message}</p>)}</div>}
    <h3 className="mt-5 text-sm font-semibold">待处理</h3>{gaps.length ? <div className="mt-2 divide-y divide-slate-100">{gaps.slice(0,3).map((gap:any)=><button key={gap.key} className="flex w-full items-center justify-between gap-3 py-3 text-left text-sm hover:text-blue-700" onClick={()=>navigateWorkspace(...destination(gap.key || ""))}><span>{gap.next_action || gap.label}</span><span aria-hidden="true">→</span></button>)}</div> : <p className="mt-2 text-sm text-slate-500">{gate?.passed ? "当前没有待处理的打样条件。" : "暂无明确待办，请查看全部核验项。"}</p>}
    <details className="mt-4 border-t border-slate-200 pt-4"><summary className="cursor-pointer text-sm font-medium">全部核验项</summary><div className="mt-3 grid gap-2 md:grid-cols-2">{Object.entries(checks).map(([key,raw]:any)=><button id={`gate-${key}`} key={key} onClick={()=>navigateWorkspace(...destination(key))} className="flex items-start gap-2 rounded-lg border border-slate-200 p-3 text-left"><StatusIcon status={key === "return_risk_review" && raw.value === 0 ? "missing" : raw.status}/><span className="text-sm">{raw.label}<span className="mt-1 block text-xs text-slate-500">{key === "return_risk_review" && raw.value === 0 ? "不适用：当前没有退货主题" : raw.status === "passed" ? "已归档" : raw.required === false ? "可选" : "待核对"}</span></span></button>)}</div></details>
    <div className="mt-4 flex flex-wrap gap-2"><button onClick={onAnalyze} disabled={!!busy} className="btn-light">更新辅助分析</button><button onClick={onEvaluate} disabled={!!busy} className="btn-light">保存决策快照</button></div>
  </section>;
}

function AmazonPanel({ project, file, setFile, meta, setMeta, previewOE, oePreview, oeMapping, setOeMapping, importOE, activeOE, latestApi, amazonForm, setAmazonForm, busy, write, onProject, onGenerateTasks, reviewLatest }: any) {
  return <div className="space-y-5">
    <div className="flex gap-2 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs leading-5 text-amber-900"><AlertTriangle size={16} className="mt-0.5 shrink-0" /><span>Amazon 官方数据仅用于辅助业务判断，不保证销售结果；任何高机会信号都不能覆盖专利、认证、危险品、平台政策或负利润阻断。</span></div>
    <div className="grid gap-5 xl:grid-cols-[.85fr_1.15fr]">
      <section className="rounded-2xl border border-slate-200 bg-white p-6">
        <Eyebrow>Official export</Eyebrow><h2 className="mt-1 font-serif text-2xl font-semibold">导入 Opportunity Explorer</h2>
        <p className="mt-2 text-sm leading-6 text-slate-500">原始文件按 SHA-256 不可变归档；重复文件不会重复入库。Amazon AI 摘要只作文本证据，不直接加分。</p>
        <label className="mt-5 grid min-h-36 cursor-pointer place-items-center rounded-2xl border border-dashed border-slate-300 bg-slate-50 text-center hover:border-amber-500">
          <input type="file" accept=".csv,.xlsx" className="hidden" onChange={event => setFile(event.target.files?.[0] || null)} />
          <span><UploadCloud className="mx-auto text-amber-700" /><span className="mt-2 block text-sm font-medium">{file?.name || "选择官方 CSV / XLSX 报告"}</span><span className="mt-1 block text-xs text-slate-400">支持中英文列名和列映射</span></span>
        </label>
        <div className="mt-4 grid grid-cols-2 gap-3">
          <Field label="账号别名"><input value={meta.seller_account_alias} onChange={e => setMeta({ ...meta, seller_account_alias: e.target.value })} className="field" /></Field>
          <Field label="站点"><input value={meta.marketplace} onChange={e => setMeta({ ...meta, marketplace: e.target.value.toUpperCase() })} className="field" /></Field>
          <Field label="报告日期"><input type="date" value={meta.report_date} onChange={e => setMeta({ ...meta, report_date: e.target.value })} className="field" /></Field>
          <Field label="Niche ID"><input value={meta.niche_id} onChange={e => setMeta({ ...meta, niche_id: e.target.value })} className="field" placeholder="可选" /></Field>
          <Field label="Niche 名称"><input value={meta.niche_name} onChange={e => setMeta({ ...meta, niche_name: e.target.value })} className="field" placeholder="可选" /></Field>
        </div>
        <div className="mt-4 grid grid-cols-2 gap-2">
          <button onClick={previewOE} disabled={!file || busy === "oe-preview"} className="btn-light justify-center">{busy === "oe-preview" ? <Loader2 className="animate-spin" size={16} /> : <FileText size={16} />}解析字段预览</button>
          <button onClick={importOE} disabled={!file || !oePreview || busy === "oe"} className="btn-dark justify-center">{busy === "oe" ? <Loader2 className="animate-spin" size={16} /> : <FileUp size={16} />}确认并归档</button>
        </div>
        {oePreview && <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-3">
          <div className="flex justify-between text-xs"><b>字段映射预览</b><span>{oePreview.row_count} 行 · {oePreview.ready ? "核心字段可用" : "需要补充映射"}</span></div>
          <div className="mt-3 grid grid-cols-2 gap-2">
            {OE_CORE_FIELDS.map(key => <MappingField key={key} fieldKey={key} columns={oePreview.columns} mapping={oeMapping} setMapping={setOeMapping} />)}
          </div>
          <details className="mt-3 rounded-lg border border-slate-200 bg-white p-3">
            <summary className="cursor-pointer text-xs font-medium text-slate-700">补充字段映射（增长、销量、价格、竞争、趋势与评价/退货）</summary>
            <div className="mt-3 grid grid-cols-2 gap-2">
              {(oePreview.available_fields || []).map((field: { key: string }) => field.key).filter((key: string) => !OE_CORE_FIELDS.includes(key)).map((key: string) => <MappingField key={key} fieldKey={key} columns={oePreview.columns} mapping={oeMapping} setMapping={setOeMapping} />)}
            </div>
          </details>
          {oePreview.warnings?.map((warning: string) => <p key={warning} className="mt-2 text-xs text-amber-700">{warning}</p>)}
        </div>}
      </section>
      <OpportunityEvidence snapshot={activeOE} />
    </div>

    <section id="official-research" tabIndex={-1} className="rounded-2xl border border-slate-200 bg-white p-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div><Eyebrow>SP-API evidence</Eyebrow><h2 className="mt-1 font-serif text-2xl font-semibold">评价、退货与上架约束</h2><p className="mt-2 text-sm text-slate-500">按站点 + ASIN、站点 + Browse Node 分开保存；定时刷新仅对设置中启用且选定的候选生效。打开页面不会实时请求。</p></div>
        {latestApi && <span className="rounded-full bg-slate-100 px-3 py-1 text-xs text-slate-600">{latestApi.status} · {dateTime(latestApi.captured_at)}</span>}
      </div>
      <div className="mt-5 grid gap-3 md:grid-cols-3">
        <Field label="ASIN"><input value={amazonForm.asin} onChange={e => setAmazonForm({ ...amazonForm, asin: e.target.value.toUpperCase() })} className="field" placeholder="B0..." /></Field>
        <Field label="Browse Node"><input value={amazonForm.browse_node_id} onChange={e => setAmazonForm({ ...amazonForm, browse_node_id: e.target.value })} className="field" placeholder="可由 Catalog 自动识别" /></Field>
        <Field label="Product Type"><input value={amazonForm.product_type} onChange={e => setAmazonForm({ ...amazonForm, product_type: e.target.value })} className="field" placeholder="可由 Catalog 自动识别" /></Field>
      </div>
      {Boolean(activeOE?.related_asins?.length || activeOE?.browse_node_ids?.length) && <div className="mt-3 rounded-xl border border-slate-200 bg-slate-50 p-3">
        <p className="text-xs font-medium text-slate-600">报告识别的官方补充目标 · 点击带入查询</p>
        <div className="mt-2 flex flex-wrap gap-2">
          {activeOE?.related_asins?.slice(0, 12).map((asin: string) => <button key={asin} onClick={() => setAmazonForm({ ...amazonForm, asin })} className={`rounded-lg border px-2.5 py-1.5 font-mono text-xs ${amazonForm.asin === asin ? "border-amber-600 bg-amber-50 text-amber-800" : "border-slate-200 bg-white text-slate-600 hover:border-amber-400"}`}>{asin}</button>)}
          {activeOE?.browse_node_ids?.slice(0, 8).map((node: string) => <button key={node} onClick={() => setAmazonForm({ ...amazonForm, browse_node_id: node })} className={`rounded-lg border px-2.5 py-1.5 text-xs ${amazonForm.browse_node_id === node ? "border-amber-600 bg-amber-50 text-amber-800" : "border-slate-200 bg-white text-slate-600 hover:border-amber-400"}`}>Node {node}</button>)}
        </div>
      </div>}
      <OfficialRefreshJobs projectId={project.project_id} revision={project.revision} canStart={Boolean(amazonForm.asin || amazonForm.browse_node_id)} request={{...amazonForm,marketplace:project.target_market || "US",seller_account_alias:project.seller_account_alias || "default",force_refresh:false}} write={write} onProject={onProject} reviewLatest={reviewLatest} />
      {!latestApi && <p className="mt-4 text-xs text-slate-500">当前商品范围尚无适用的官方 API 快照；历史快照不会用于当前展示。</p>}
      {(project.amazon_official?.api_snapshots || []).some((item:ApiSnapshot)=>item.snapshot_id !== latestApi?.snapshot_id) && <details className="mt-3 rounded-lg bg-slate-50 p-3 text-xs text-slate-600"><summary className="cursor-pointer">查看历史快照（不作为当前证据）</summary>{(project.amazon_official?.api_snapshots || []).filter((item:ApiSnapshot)=>item.snapshot_id !== latestApi?.snapshot_id).map((item:ApiSnapshot)=><p key={item.snapshot_id} className="mt-2">{item.marketplace || "站点未知"} · ASIN {item.asin || "未知"} · 观察 {dateTime(item.captured_at)} · {item.status || "状态未知"}</p>)}</details>}
      {latestApi?.components && <><OfficialComponents components={latestApi.components} assembledAt={latestApi.assembled_at} /><OfficialTopics title="评价主题" items={latestApi.review_topics || []} /><OfficialTopics title="退货主题" items={latestApi.return_topics || []} /><div className="mt-4"><h3 className="text-sm font-semibold">商品类型要求</h3><p className="mt-1 text-xs text-slate-500">解析状态：{latestApi.schema_resolution?.status || "未知"}；未解析约束不可视为已满足。</p>{latestApi.schema_resolution?.limitations?.map((item:string)=><p key={item} className="mt-1 text-xs text-amber-700">{item}</p>)}{latestApi.listing_requirements?.slice(0,20).map(item=><p key={item.field} className="mt-1 text-xs text-slate-600">{item.title || item.field}</p>)}</div></>}
      {latestApi && !latestApi.components && <p className="mt-4 rounded-lg bg-amber-50 p-3 text-xs text-amber-900">历史版本不含逐端点完整状态；以下主题仅供历史查看，空列表不代表没有问题。</p>}
      {latestApi && !latestApi.components && <div className="mt-6 grid gap-5 lg:grid-cols-3">
        <TopicList title="评价主题" items={latestApi.review_topics} empty="尚无评价主题官方响应" />
        <TopicList title="退货主题" items={latestApi.return_topics} empty="尚无 Browse Node 退货主题" />
        <div><h3 className="text-sm font-semibold">上架必填约束</h3><div className="mt-3 max-h-64 space-y-2 overflow-auto">{latestApi.listing_requirements?.slice(0, 20).map(item => <div key={item.field} className="rounded-lg bg-slate-50 p-2.5 text-xs"><b>{item.title}</b><span className="ml-2 text-slate-400">{item.field}</span></div>)}{!latestApi.listing_requirements?.length && <Empty text="尚无 Product Type Definitions 响应" />}</div></div>
      </div>}
      {latestApi && <div className="mt-5 rounded-xl border border-amber-200 bg-amber-50 p-4"><p className="text-xs leading-5 text-amber-900">先核对上方洞察；需要跟进时，可将负向问题、类目退货主题和上架约束生成为核验任务。正向优势不会自动当作痛点。</p><button type="button" disabled={Boolean(busy)} onClick={()=>void onGenerateTasks(latestApi.snapshot_id)} className="btn-light mt-3 disabled:opacity-50">{busy === "official-followup" ? "正在生成…" : "将洞察生成为核验任务"}</button></div>}
      {latestApi && <div className="mt-5 grid gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs md:grid-cols-4">
        <EvidenceMeta label="账号 / 站点 / 语言" value={`${latestApi.seller_account_alias || "default"} / ${latestApi.marketplace} / ${latestApi.locale || "未知"}`} />
        {!latestApi.components && <EvidenceMeta label="ASIN 缓存" value={latestApi.cache_hits?.customer_feedback_asin === true ? "数据库命中" : latestApi.cache_hits?.customer_feedback_asin === false ? "本次未命中缓存" : "未知或未取得"} />}
        {!latestApi.components && <EvidenceMeta label="Browse Node 缓存" value={latestApi.browse_node_id ? (latestApi.cache_hits?.customer_feedback_browse_node === true ? "数据库命中" : latestApi.cache_hits?.customer_feedback_browse_node === false ? "本次未命中缓存" : "未知或未取得") : "未提供"} />}
        <EvidenceMeta label="反馈观察时间" value={dateTime(latestApi.customer_feedback?.cached_at)} />
        <EvidenceMeta label="反馈缓存到期" value={dateTime(latestApi.customer_feedback?.next_refresh_at)} />
        <div className="md:col-span-4"><p className="font-medium text-slate-500">官方报告周期</p><p className="mt-1 text-slate-700">{latestApi.customer_feedback?.report_periods?.length ? latestApi.customer_feedback.report_periods.slice(0, 6).map(period => `${feedbackEndpointLabel(period.endpoint)}：${period.start_date || period.label || "起始未知"}${period.end_date ? ` → ${period.end_date}` : ""}`).join(" · ") : "官方响应未提供可识别的报告周期"}</p></div>
        <div className="md:col-span-4"><p className="font-medium text-slate-500">覆盖范围</p><p className="mt-1 text-slate-700">{latestApi.customer_feedback?.available_endpoints?.length ? latestApi.customer_feedback.available_endpoints.join(" · ") : "尚未取得 Customer Feedback 官方端点响应"}</p>{latestApi.customer_feedback?.coverage_limitations?.map(item => <p key={item} className="mt-1 text-amber-700">{item}</p>)}{latestApi.errors?.map(item => <p key={`${item.source}-${item.message}`} className="mt-1 text-red-700">{item.source}：{item.message}</p>)}</div>
      </div>}
    </section>
  </div>;
}

function OpportunityEvidence({ snapshot }: { snapshot?: OpportunitySnapshot }) {
  if (!snapshot) return <section className="grid min-h-[430px] place-items-center rounded-2xl border border-slate-200 bg-[#f7f3e8] p-8 text-center"><div><BookOpen className="mx-auto text-amber-700" size={34} /><h3 className="mt-4 font-serif text-2xl font-semibold">等待第一份官方报告</h3><p className="mt-2 max-w-md text-sm leading-6 text-slate-500">导入后，这里会呈现需求、缺口、竞争、季节性与原始来源版本。</p></div></section>;
  const metrics = [["搜索量", snapshot.metrics.search_volume], ["销量", snapshot.metrics.units_sold], ["搜索增长", pct(snapshot.metrics.search_volume_growth)], ["转化率", pct(snapshot.metrics.conversion_rate)], ["竞争饱和", pct(snapshot.metrics.saturation)], ["产品数", snapshot.metrics.product_count], ["品牌数", snapshot.metrics.brand_count], ["平均价格", snapshot.metrics.average_price]];
  return <section className="rounded-2xl border border-slate-200 bg-[#f7f3e8] p-6">
    <div className="flex items-start justify-between gap-4"><div><Eyebrow>Active official snapshot</Eyebrow><h2 className="mt-1 font-serif text-2xl font-semibold">{snapshot.niche_name || snapshot.filename}</h2><p className="mt-1 text-xs text-slate-500">{snapshot.seller_account_alias || "default"} · {snapshot.marketplace} · {snapshot.report_date} · {snapshot.row_count} 行</p></div><div className="grid h-16 w-16 place-items-center rounded-full border-4 border-amber-700 text-xl font-bold text-amber-800">{snapshot.score.total ?? "—"}</div></div>
    <div className="mt-5 grid grid-cols-2 gap-2 md:grid-cols-4">{metrics.map(([label, value]) => <div key={label as string} className="rounded-xl bg-white/70 p-3"><p className="text-[11px] text-slate-500">{label}</p><p className="mt-1 font-semibold">{value ?? "未提供"}</p></div>)}</div>
    <div className="mt-5 grid gap-4 md:grid-cols-4"><ChipBlock title="热门搜索词" values={snapshot.top_search_terms?.map(item => item.value)} /><ChipBlock title="未满足需求" values={snapshot.unmet_demand} /><ChipBlock title="季节与历史趋势" values={snapshot.seasonality} /><ChipBlock title="退货风险（不计分）" values={snapshot.return_topics} /></div>
    {snapshot.warnings?.length > 0 && <div className="mt-4 space-y-1">{snapshot.warnings.map(item => <p key={item} className="text-xs text-amber-800">字段覆盖提醒：{item}</p>)}</div>}
    {snapshot.amazon_ai_summaries?.length > 0 && <div className="mt-4 border-l-2 border-amber-700 pl-4"><p className="text-[10px] font-semibold uppercase tracking-widest text-amber-800">Amazon AI 文本证据 · 不计分</p><p className="mt-2 text-sm leading-6 text-slate-700">{snapshot.amazon_ai_summaries[0]}</p></div>}
    <p className="mt-5 break-all text-[10px] text-slate-400">{snapshot.raw_file_hash}</p>
  </section>;
}

function SupplyPanel({ keyword, setKeyword, search, refresh, pendingLink, linkPending, conflict, suppliers, supplyUsable, supplyStatus, busy, selectSupplier, form, setForm, confirm, project, loadRecord }: any) {
  const confirmations = (project.sections.supply_chain?.supplier_confirmations || []) as any[];
  const searchRecords = (project.sections.supply_chain?.search_records || []) as any[];
  return <div className="space-y-5">
    <section className="rounded-2xl border border-slate-200 bg-white p-6">
      <div className="flex flex-wrap items-end gap-3"><div className="min-w-[240px] flex-1"><Eyebrow>1688 sourcing</Eyebrow><h2 className="mt-1 font-serif text-2xl font-semibold">搜索、选择、确认在同一处完成</h2><div className="relative mt-4"><Search className="absolute left-3 top-3 text-slate-400" size={18} /><input value={keyword} onChange={e => setKeyword(e.target.value)} className="field pl-10" placeholder="输入中文采购关键词" /></div></div><button onClick={search} disabled={busy === "supplier-search"} className="btn-dark">{busy === "supplier-search" ? <Loader2 className="animate-spin" size={16} /> : <Search size={16} />}搜索 / 复用</button><button onClick={refresh} disabled={busy === "supplier-search"} className="btn-light">重新采集</button></div>
      {pendingLink && <div className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">采集结果已保留，尚未绑定到项目。核对最新项目后可手动绑定，无需重新采集。<button type="button" className="btn-light ml-3" disabled={conflict || busy === "supply-link"} onClick={linkPending}>绑定已保留的采集记录</button></div>}
      <p className="mt-4 text-xs text-slate-500">采集状态：{supplyStatus}。字段来源逐项标注；结果须人工核对。</p>
      {suppliers.length > 0 && <div className="mt-6 grid gap-3 md:grid-cols-2 xl:grid-cols-3">{suppliers.slice(0, 12).map((supplier: Supplier, index: number) => <button key={`${supplier.name}-${index}`} onClick={() => selectSupplier(supplier)} disabled={!supplyUsable} className="disabled:opacity-50 rounded-xl border border-slate-200 p-4 text-left hover:border-amber-500 hover:bg-amber-50/30"><div className="flex justify-between gap-3"><h3 className="line-clamp-1 text-sm font-semibold">{supplier.name}</h3><span className="shrink-0 font-serif text-lg text-amber-800">{supplier.price_currency === "CNY" && supplier.price_rmb != null ? `¥${supplier.price_rmb}` : supplier.price_currency === "BRL" ? "R$，不可按人民币计价" : "币种或价格待核对"}<span className="ml-1 text-xs">{evidenceLabel(supplier.field_evidence?.price_rmb)}</span></span></div><p className="mt-2 text-sm">{supplier.description}</p>
          <p className="text-xs text-amber-800">{supplier.title_match?.conflicts?.join("、") || supplier.title_match?.missing?.join("、") || "仍需人工核对同款"}</p>
          <p className="mt-2 text-xs text-slate-500">MOQ {supplier.moq ?? "待确认"}（{evidenceLabel(supplier.field_evidence?.moq)}） · 月销 {supplier.monthly_sales ?? "未知"}（{evidenceLabel(supplier.field_evidence?.monthly_sales)}） · {supplier.location || "地区未知"}</p><div className="mt-3 text-xs font-medium text-amber-800">仅带入供应商和商品 ID，另行核对报价 →</div></button>)}</div>}
      {searchRecords.length > 0 && <div className="mt-5 border-t border-slate-100 pt-4"><p className="text-xs font-semibold text-slate-500">已绑定采集记录 · 点击直接回看</p><div className="mt-2 flex flex-wrap gap-2">{searchRecords.slice().reverse().slice(0, 8).map(record => <button key={record.task_id} onClick={() => loadRecord(record.task_id)} disabled={busy === `supply-record-${record.task_id}`} className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-left text-xs hover:border-amber-400"><span className="font-medium">{record.keyword}</span><span className="ml-2 text-slate-400">{record.result_count} 条 · {dateTime(record.finished_at)}</span></button>)}</div></div>}
    </section>
    <section className="grid gap-5 rounded-2xl border border-slate-200 bg-[#f7f7f2] p-6 lg:grid-cols-[1fr_.8fr]">
      <div id="supplier-confirmations" tabIndex={-1}><Eyebrow>Human confirmation</Eyebrow><h2 className="mt-1 font-serif text-2xl font-semibold">规格匹配确认</h2><p className="mt-2 text-sm text-slate-500">只有人工核对材质、尺寸、工艺和包装后，报价/MOQ 才进入正式门禁。</p>
        <div className="mt-5 grid gap-3 md:grid-cols-3"><Field label="供应商"><input value={form.supplier_name} onChange={e => setForm({ ...form, supplier_name: e.target.value })} className="field" /></Field><Field label="每销售单位报价金额（按下方币种）"><input type="number" value={form.quoted_price} onChange={e => setForm({ ...form, quoted_price: e.target.value })} className="field" /></Field><Field label="MOQ"><input type="number" value={form.moq} onChange={e => setForm({ ...form, moq: e.target.value })} className="field" /></Field></div>
        <div className="mt-3 grid gap-3 md:grid-cols-2">{[["quote_reference","报价依据"],["quoted_at","报价日期"],["offer_id","1688 商品 ID（默认当前货源）"],["variant","报价规格（须与候选规格一致）"]].map(([key,label]) => <Field key={key} label={label}><input type={key === "quoted_at" ? "date" : "text"} value={form[key]} onChange={e => setForm({...form,[key]:e.target.value})} className="field" /></Field>)}<Field label="报价币种"><select className="field" value={form.quote_currency} onChange={e=>setForm({...form,quote_currency:e.target.value})}><option value="">未确认</option><option value="CNY">CNY 人民币</option><option value="USD">USD 美元</option></select></Field></div>
        <SupplierQuoteFields value={{ sku_id: form.sku_id, quote_source: form.quote_source, freight_terms: form.freight_terms }} onChange={terms => setForm({...form, ...terms})} />
        <div className="my-3 grid grid-cols-2 gap-3">{[["quantity_min","数量档下限"],["quantity_max","数量档上限（不限可留空）"]].map(([key,label]) =>
          <Field key={key} label={label}><input type="number" min={1} step={1} value={form[key]} className="field" onChange={e => setForm({...form,[key]:e.target.value})} /></Field>)}</div>
        <Field label="匹配依据"><textarea value={form.reason} onChange={e => setForm({ ...form, reason: e.target.value })} className="field mt-1 min-h-24" placeholder="记录材质、尺寸、工艺、包装和沟通凭证" /></Field>
        <label className="mt-4 flex items-center gap-2 text-sm text-slate-700"><input type="checkbox" checked={form.quote_unit_confirmed} onChange={e => setForm({ ...form, quote_unit_confirmed: e.target.checked })} disabled={!project.sales_unit} />报价对应当前销售单位：{project.sales_unit ? `${project.sales_unit.label}（${project.sales_unit.units_per_sale} 件）` : "尚未绑定销售单位"}</label>
        <label className="mt-4 flex items-center gap-2 text-sm text-slate-700"><input type="checkbox" checked={form.match_confirmed} onChange={e => setForm({ ...form, match_confirmed: e.target.checked })} />我已核对规格和报价依据</label>
        <button onClick={confirm} disabled={!form.match_confirmed || !form.supplier_name || form.reason.trim().length < 2 || busy === "supplier-confirm"} className="btn-dark mt-4"><PackageCheck size={16} />确认规格匹配并归档</button>
      </div>
      <div><h3 className="text-sm font-semibold">已归档供应商</h3><div className="mt-3 space-y-2">{confirmations.slice().reverse().map(item => <div key={item.confirmation_id} className="rounded-xl border border-slate-200 bg-white p-3"><div className="flex justify-between gap-2 text-sm font-medium"><span>{item.supplier_name}</span><span className="text-emerald-700">{item.match_confirmed ? "已匹配" : "不匹配"}</span></div><p className="mt-1 text-xs text-slate-500">{item.quote_id && (project.reference_options?.quote_ids || []).includes(item.quote_id) ? "当前范围的报价依据" : item.quote_id ? "历史范围报价，需重新核验" : "匹配记录，报价依据待补"} · {item.quote_currency || "币种未知"} {item.quoted_price ?? "—"} · MOQ {item.moq ?? "—"} · SKU {item.sku_id || "待核对"} · 数量档 {item.quantity_min ?? "待核对"}–{item.quantity_max ?? "不限"} · {item.freight_terms === "included" ? "含运费" : item.freight_terms === "excluded" ? "运费另计" : "运费待核对"} · {item.reason}</p></div>)}{!confirmations.length && <Empty text="尚未确认规格匹配供应商" />}</div></div>
    </section>
  </div>;
}

function ProfitRiskPanel({ busy, project, setProject, write, candidateConflict, riskForm, setRiskForm, saveRisk }: any) {
  return <div className="grid gap-5 xl:grid-cols-[1.15fr_.85fr]">
    <PlatformFeeCheck key={project.project_id + ":" + project.revision} write={write}
      asin={project.opportunity_origin?.primary_reference_snapshot?.asin}
      price={project.sections.cost?.scenarios?.base?.selling_price} disabled={!!busy || candidateConflict}/>
    <ScenarioLedger cost={project.sections.cost}/><div id="profit-scenarios" tabIndex={-1}><ProfitWorkbench key={project.project_id} draftContext={profitDraftContext(project)} candidateConflict={candidateConflict} initialCategory={project.category || "general"} planPriceUsd={project.concept_economics?.state === "current" ? project.concept_economics.target_price_usd : null} candidateId={project.project_id} candidateWrite={write} quotes={(project.sections.supply_chain?.supplier_confirmations || []).filter((q: any) => q.quote_id && (project.reference_options?.quote_ids || []).includes(q.quote_id))} evidence={[...((project.sections.market?.market_import_bindings || []) as any[]).map(x=>({id:x.binding_id,label:`市场文件 ${x.display_name || "已绑定证据"}`})),...((project.sections.market?.demand_bundles || []) as any[]).map(x=>({id:x.bundle_id,label:`人工需求证据 ${x.reference || "已记录"}`})),...((project.sections.risk?.manual_reviews || []) as any[]).map(x=>({id:x.review_id,label:`风险复核 ${x.reviewed_at || "已记录"}`}))].filter(x=>(project.reference_options?.evidence_ids || []).includes(x.id))} onProject={setProject} /></div>
    <div id="risk-review" tabIndex={-1}><RiskReview id={project.project_id} reviews={(project.sections.risk?.manual_reviews || []) as any[]} onProject={setProject} write={write} /></div>
  </div>;
}

function ExecutionPanel({ project, taskTitle, setTaskTitle, taskGroup, setTaskGroup, taskDueDate, setTaskDueDate, busy, createTask, updateTask, updateTaskDeadline, execution, setExecution, saveExecution }: any) {
  return <div className="grid gap-5 xl:grid-cols-[1.1fr_.9fr]"><section id="task-queue" tabIndex={-1} className="rounded-2xl border border-slate-200 bg-white p-6"><Eyebrow>Action queue</Eyebrow><h2 className="mt-1 font-serif text-2xl font-semibold">证据自动生成任务，人负责闭环</h2><div className="mt-4 flex gap-2"><input value={taskTitle} onChange={e => setTaskTitle(e.target.value)} className="field" placeholder="新增自定义任务" /><button onClick={createTask} disabled={!taskTitle || busy === "task"} className="btn-dark">添加</button></div><label className="mt-3 block text-xs text-slate-500">关联工作（可选）<select value={taskGroup} onChange={e=>setTaskGroup(e.target.value)} className="field mt-1"><option value="">独立任务</option><option value="market">市场证据</option><option value="supply">供应商与报价</option><option value="economics">利润与现金</option><option value="risk">风险核验</option><option value="qc">验货核验</option></select></label><label className="mt-3 block text-xs text-slate-500">截止日期（本地当天结束，可选）<input type="date" value={taskDueDate} onChange={e=>setTaskDueDate(e.target.value)} className="field mt-1" /></label><p className="mt-2 text-xs text-slate-500">完成任务只记录执行进度；证据或风险门禁仍需单独核验。</p><div className="mt-5 space-y-2">{project.tasks.slice().reverse().map((task: Task) => <div id={`task-${task.task_id}`} tabIndex={-1} key={task.task_id} className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 p-3"><div className="flex min-w-0 gap-3"><StatusIcon status={task.status === "DONE" ? "passed" : task.status === "FAILED" ? "failed" : "missing"} /><div><p className="text-sm font-medium">{task.title}</p><p className="text-xs text-slate-400">{task.type}{task.generated ? " · 官方证据生成" : ""}</p><TaskDeadlineEditor task={task} busy={busy === `task-${task.task_id}`} save={updateTaskDeadline} /></div></div><div className="flex gap-1">{task.status !== "DONE" && <button onClick={() => updateTask(task.task_id, "DONE")} className="text-xs text-emerald-700">完成</button>}{!["DONE", "CANCELLED"].includes(task.status) && <button onClick={() => updateTask(task.task_id, "CANCELLED")} className="ml-2 text-xs text-slate-400">取消</button>}</div></div>)}</div></section>
    <section id="execution-log" tabIndex={-1} className="rounded-2xl border border-slate-200 bg-[#f7f7f2] p-6"><Eyebrow>Execution log</Eyebrow><h2 className="mt-1 font-serif text-2xl font-semibold">补记历史事件（不作为采购凭证）</h2><label className="mt-5 block text-xs text-slate-500">执行类型<select value={execution.type} onChange={e => setExecution({ ...execution, type: e.target.value })} className="field mt-1"><option value="INQUIRY">询价</option><option value="SAMPLE">样品</option><option value="ORDER">下单</option><option value="LAUNCH">上架</option><option value="ACTUALS">实际结果记录</option><option value="NOTE">其他记录</option></select></label><label className="mt-3 block text-xs text-slate-500">发生时间（本地时间，留空为现在）<input type="datetime-local" step="1" value={execution.occurred_at} onChange={e => setExecution({...execution, occurred_at:e.target.value})} className="field mt-1" /></label>{execution.type === "LAUNCH" && <p className="mt-2 text-xs leading-5 text-amber-800">上架时固定当时可用的预测作为复盘基线。补录过去的上架时间会标记为事后基线，仅用于历史复盘。</p>}<textarea value={execution.notes} onChange={e => setExecution({ ...execution, notes: e.target.value })} className="field mt-3 min-h-28" placeholder="记录询价或样品结果、订单或上架信息" /><p className="mt-2 text-xs text-slate-500">记录执行结果不替代正式报价或风险核验。放弃候选请在人工决定中填写理由。</p><button onClick={saveExecution} disabled={!execution.notes || busy === "execution"} className="btn-dark mt-3"><Rocket size={16} />保存执行节点</button><div className="mt-5 space-y-2">{project.execution_records.slice().reverse().slice(0, 8).map((item: any) => <div key={item.record_id} className="border-l-2 border-slate-300 pl-3"><p className="text-xs font-semibold">{item.type}{item.retrospective ? " · 事后基线" : ""}</p><p className="text-sm text-slate-600">{item.notes}</p><p className="text-[10px] text-slate-400">{dateTime(item.occurred_at)}{item.timezone ? ` · ${item.timezone}` : ""}</p></div>)}</div></section></div>;
}

function TaskDeadlineEditor({task,busy,save}:{task:Task;busy:boolean;save:(id:string,date:string|null)=>Promise<boolean>}) {
  const [editing,setEditing]=useState(false); const [day,setDay]=useState("");
  const raw=task.due_at; const aware=!!raw && /(?:Z|[+-]\d{2}:?\d{2})$/i.test(raw); const parsed=aware ? new Date(raw!) : null;
  const label=!raw ? "未设置截止时间" : !aware || !parsed || Number.isNaN(parsed.getTime()) ? "旧截止时间缺少有效时区，需确认" : `截止 ${parsed.toLocaleString("zh-CN",{timeZoneName:"short"})}`;
  return <div className="mt-1"><p className="text-xs text-slate-500">{label} <button type="button" className="text-amber-800 underline" onClick={()=>setEditing(!editing)}>{editing?"收起":"修改"}</button></p>{editing && <div className="mt-2 flex flex-wrap items-end gap-2"><label className="text-xs text-slate-500">本地截止日期<input type="date" className="field mt-1" value={day} onChange={e=>setDay(e.target.value)} /></label><button type="button" className="btn-light" disabled={busy||!day} onClick={async()=>{if(await save(task.task_id,day)){setEditing(false);setDay("")}}}>保存日期</button><button type="button" className="btn-light" disabled={busy||!raw} onClick={async()=>{if(await save(task.task_id,null)){setEditing(false);setDay("")}}}>清除截止日期</button></div>}</div>;
}

function ReviewPanel({ project, form, setForm, busy, save, onExecution }: any) {
  const fields: Record<string, string> = {sold_units:"实际售出数量（销售单位）",selling_price:"平均售价 USD / 销售单位",purchase_cost:"采购成本 USD / 销售单位",shipping_cost:"物流成本 USD / 销售单位",platform_fees_per_unit:"平台费用 USD / 销售单位",net_profit_per_unit:"结算核对净利润 USD / 售出单位",ad_ratio:"广告占比（0–1）",return_rate:"退货率（0–1）"};
  const labels: Record<string,string> = {...fields,profit_margin_pct:"利润率（%）",monthly_units:"销量（30 日折算）"};
  const launches = project.execution_records.filter((item: any) => item.type === "LAUNCH" && item.launch_id);
  if (!launches.length) return <section id="review-form" tabIndex={-1} className="rounded-2xl border border-slate-200 bg-white p-6"><Eyebrow>Learning loop</Eyebrow><h2 className="mt-1 font-serif text-2xl font-semibold">30 / 60 / 90 天复盘</h2><div className="mt-4 rounded-xl border border-dashed border-slate-300 bg-slate-50 p-5"><p className="font-medium text-slate-800">还没有可复盘的上架批次</p><p className="mt-1 text-sm text-slate-600">复盘依赖已有的真实上架批次，目前没有可选批次。可以查看执行记录或继续其他研究工作；这里不会创建上架记录。</p><button type="button" className="btn-dark mt-3" onClick={onExecution}>查看执行记录</button></div>{project.reviews.length>0 && <div className="mt-5 space-y-3"><h3 className="text-sm font-semibold">历史复盘记录</h3>{project.reviews.map((item:any)=><article key={item.review_id} className="rounded-lg border border-slate-200 p-3 text-sm"><p>{item.horizon_days} 天 · {dateTime(item.reviewed_at)} · 历史记录</p><p className="mt-1 text-xs text-slate-500">{item.lessons || "未填写经验总结"}</p><details className="mt-2 text-xs"><summary className="cursor-pointer text-blue-700">查看历史复盘详情</summary><pre className="mt-2 max-h-72 overflow-auto whitespace-pre-wrap break-words">{JSON.stringify(item,null,2)}</pre></details></article>)}</div>}</section>;
  const selected = launches.find((item: any) => item.launch_id === form.launch_id);
  const reviews = project.reviews.filter((item: any) => item.launch_id === form.launch_id && String(item.horizon_days) === form.horizon_days);
  const schedule = project.system_assessment?.workflow?.review_schedule?.find((item:any)=>item.launch_id === form.launch_id && String(item.horizon_days) === form.horizon_days);
  const ready = (!form.settlement || (form.sold_units!=="" && Object.keys(statementFields).every(k=>form.settlement[k]?.trim()))) && !!(selected && form.period_start && form.period_end && new Date(form.period_end) > new Date(form.period_start) && form.sales_unit_label.trim() && Number.isInteger(Number(form.units_per_sale)) && Number(form.units_per_sale) >= 1 && (form.data_mode === "unknown" || form.source_reference.trim()));
  const display = (value: unknown) => value == null ? "未知" : typeof value === "number" ? Number(value.toFixed(3)).toString() : String(value);
  const metric = (key:string,value:unknown) => value == null ? "未知" : typeof value === "number" && ["ad_ratio","return_rate"].includes(key) ? `${display(value * 100)}%` : typeof value === "number" && key === "profit_margin_pct" ? `${display(value)}%` : display(value);
  const localDate = (value:string|undefined) => { if (!value) return ""; const d=new Date(value); if (Number.isNaN(d.getTime())) return ""; return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,19); };
  const chooseLaunch = (id:string,horizon_days=form.horizon_days) => { const launch=launches.find((item:any)=>item.launch_id===id); setForm({...form,horizon_days,settlement:null,launch_id:id,supersedes_review_id:"",period_start:localSecond(launch?.occurred_at),period_end:"",sales_unit_label:launch?.sales_unit?.label || "",units_per_sale:launch?.sales_unit?.units_per_sale?.toString() || "",data_mode:"unknown",source_reference:"",sold_units:"",selling_price:"",purchase_cost:"",shipping_cost:"",platform_fees_per_unit:"",net_profit_per_unit:"",ad_ratio:"",return_rate:"",lessons:"",failure_reasons:"",rule_feedback:""}); };
  const chooseRevision = (id:string) => {const item=reviews.find((r:any)=>r.review_id===id); if (!item) {chooseLaunch(form.launch_id); return;} const a=item.actual || {}; const val=(key:string)=>a[key] == null ? "" : String(a[key]); setForm({...form,settlement:a.settlement?Object.fromEntries(Object.entries(a.settlement).map(([k,v])=>[k,String(v)])):null,supersedes_review_id:id,period_start:localDate(a.period_start),period_end:localDate(a.period_end),sales_unit_label:a.sales_unit?.label || "",units_per_sale:a.sales_unit?.units_per_sale?.toString() || "",data_mode:a.data_mode || "unknown",source_reference:a.source_reference || "",sold_units:val("sold_units"),selling_price:val("selling_price"),purchase_cost:val("purchase_cost"),shipping_cost:val("shipping_cost"),platform_fees_per_unit:val("platform_fees_per_unit"),net_profit_per_unit:val("net_profit_per_unit"),ad_ratio:val("ad_ratio"),return_rate:val("return_rate"),lessons:item.lessons || "",failure_reasons:(item.failure_reasons || []).join("，"),rule_feedback:item.rule_feedback || ""});};
  const reasonLabel=(reason:string)=>({NO_SALES:"无销量，该指标不适用",DATA_MODE_NOT_OBSERVED:"来源并非实际观测",SALES_UNIT_MISMATCH:"销售单位不一致",MISSING_ACTUAL:"实际值未知",MISSING_PREDICTION:"上市预测未知",RETROSPECTIVE_BASELINE:"事后基线",HORIZON_NOT_MATURE:"观察周期尚未成熟"} as Record<string,string>)[reason] || reason;
  return <section id="review-form" tabIndex={-1} className="rounded-2xl border border-slate-200 bg-white p-6"><Eyebrow>Learning loop</Eyebrow><h2 className="mt-1 font-serif text-2xl font-semibold">30 / 60 / 90 天复盘</h2><p className="mt-2 text-sm text-slate-500">选择具体上架批次，核对当时固定的预测与该期间实际结果。空白表示未知，零表示明确为零。</p>
    <div className="mt-5 grid gap-3 md:grid-cols-3"><Field label="上架批次"><select value={form.launch_id} onChange={e=>chooseLaunch(e.target.value)} className="field"><option value="">请选择上架批次</option>{launches.map((item:any)=><option key={item.launch_id} value={item.launch_id}>{dateTime(item.occurred_at)}{item.retrospective ? " · 事后基线" : ""} · {item.notes || "上架"}</option>)}</select></Field><Field label="复盘周期"><select value={form.horizon_days} onChange={e=>chooseLaunch(form.launch_id,e.target.value)} className="field"><option value="30">30 天</option><option value="60">60 天</option><option value="90">90 天</option></select></Field><Field label="记录类型"><select value={form.supersedes_review_id} onChange={e=>chooseRevision(e.target.value)} className="field"><option value="">新复盘</option>{reviews.filter((item:any)=>item.review_id === schedule?.review_id).map((item:any)=><option key={item.review_id} value={item.review_id}>修订 {dateTime(item.reviewed_at)}</option>)}</select></Field></div>
    {selected && <div className="mt-4 rounded-xl bg-slate-50 p-4 text-sm"><p className="font-semibold">上市时固定预测 {selected.retrospective ? "· 事后基线，仅供历史复盘" : ""}</p><p className="mt-2 text-xs text-slate-500">上架：{dateTime(selected.occurred_at)}{schedule ? ` · 本周期成熟：${dateTime(schedule.due_at)}（${schedule.timezone}）` : ""}。观察期按开始含、结束不含记录；完整复盘须从上架时刻连续覆盖到期日，最多延长一天。其他区间仅作阶段观察。</p><div className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-xs text-slate-600">{Object.keys(labels).filter(k=>k !== "sold_units").map(k=><span key={k}>{labels[k]}：{metric(k,selected.predicted?.[k])}</span>)}</div></div>}
    {selected ? <>
    {schedule && Date.parse(schedule.due_at)<=Date.now() && <button type="button" className="mt-3 text-sm text-teal-800 underline" onClick={()=>setForm({...form,period_start:localSecond(selected.occurred_at),period_end:localSecond(schedule.due_at)})}>填入完整周期</button>}
    <label className="mt-4 block text-sm"><input type="checkbox" checked={!!form.settlement} onChange={e=>setForm({...form,settlement:e.target.checked?Object.fromEntries(Object.keys(statementFields).map(k=>[k,""])):null})}/> 按结算单录入合计（USD，各费用只计一次，无发生填 0）</label>
    <div className="mt-5 grid gap-3 md:grid-cols-3"><Field label="观察开始（本地时间）"><input type="datetime-local" step="1" value={form.period_start} onChange={e=>setForm({...form,period_start:e.target.value})} className="field" /></Field><Field label="观察结束（本地时间）"><input type="datetime-local" step="1" value={form.period_end} onChange={e=>setForm({...form,period_end:e.target.value})} className="field" /></Field><Field label="数据方法"><select value={form.data_mode} onChange={e=>setForm({...form,data_mode:e.target.value})} className="field"><option value="unknown">方法未知</option><option value="observed">实际观测</option><option value="estimated">估算或预测</option></select></Field><Field label="实际销售单位（如套、盒）"><input value={form.sales_unit_label} onChange={e=>setForm({...form,sales_unit_label:e.target.value})} className="field" /></Field><Field label="每销售单位包含件数"><input type="number" min="1" step="1" value={form.units_per_sale} onChange={e=>setForm({...form,units_per_sale:e.target.value})} className="field" /></Field><Field label="来源说明（实测或估算必填）"><input value={form.source_reference} onChange={e=>setForm({...form,source_reference:e.target.value})} className="field" /></Field>{form.settlement && Object.entries(statementFields).map(([key,label])=><Field key={key} label={label}><input className="field" type="number" min="0" step={key==="returned_units"?"1":"0.01"} value={form.settlement[key]} onChange={e=>setForm({...form,settlement:{...form.settlement,[key]:e.target.value}})}/></Field>)}{Object.entries(fields).filter(([key])=>!form.settlement||key==="sold_units").map(([key,label])=><Field key={key} label={label}><input type="number" step={key==='sold_units'?'1':'any'} min={key==='net_profit_per_unit'?undefined:'0'} max={key==='ad_ratio'||key==='return_rate'?'1':undefined} value={form[key]} onChange={e=>setForm({...form,[key]:e.target.value})} className="field" /></Field>)}</div><p className="mt-3 text-xs text-slate-500">销售均价为期内每销售单位的实际收入均值；净利润请按结算核对。零销量时每售出单位指标不适用。</p>
    <textarea value={form.lessons} onChange={e=>setForm({...form,lessons:e.target.value})} className="field mt-4 min-h-24" placeholder="复盘结论" /><input value={form.failure_reasons} onChange={e=>setForm({...form,failure_reasons:e.target.value})} className="field mt-3" placeholder="经验标签 / 失败原因，用逗号分隔" /><input value={form.rule_feedback} onChange={e=>setForm({...form,rule_feedback:e.target.value})} className="field mt-3" placeholder="规则反馈（可选）" /><button onClick={save} disabled={!ready || busy === "review"} className="btn-dark mt-4"><ClipboardCheck size={16} />{form.supersedes_review_id ? "追加修订" : form.data_mode === "observed" ? "保存观察记录" : "保存研究记录"}</button>
    </> : <p role="status" className="mt-4 rounded-lg border border-dashed border-slate-300 bg-slate-50 p-4 text-sm text-slate-600">请选择有效的上架批次，再查看对应预测并填写观察结果。未选择批次时不会创建复盘。</p>}
    <div className="mt-6 space-y-4">{project.reviews.slice().reverse().map((item:any)=><div key={item.review_id} className="rounded-xl border border-slate-200 p-4"><p className="font-semibold">{item.horizon_days} 天 · {dateTime(item.reviewed_at)}{item.supersedes_review_id ? " · 修订" : ""} · {project.system_assessment?.workflow?.review_schedule?.some((s:any)=>s.review_id===item.review_id) ? "当前记录" : "历史记录"} · {item.completed ? "测试观察已归档" : item.horizon_mature ? "研究记录，待真实观察" : "观察区间未覆盖完整周期"}</p><p className="mt-1 text-xs text-slate-500">{item.settlement_summary && <span className="block font-semibold text-teal-900">结算 USD · 销售 {item.settlement_summary.gross_sales} − 扣减 {item.settlement_summary.deductions} = 净利润 {item.settlement_summary.net_profit}</span>}上架批次：{dateTime(launches.find((l:any)=>l.launch_id===item.launch_id)?.occurred_at)} · {({observed:"实际观测",estimated:"估算或预测",unknown:"方法未知"} as Record<string,string>)[item.eligibility?.data_mode] || "方法未知"}</p><p className="mt-1 text-xs text-slate-500">观察期：{dateTime(item.observation?.period_start)} 至 {dateTime(item.observation?.period_end)} · 来源：{item.actual?.source_reference || "未填写"} · 销售单位：{item.actual?.sales_unit?.label || "未知"}（{item.actual?.sales_unit?.units_per_sale ?? "未知"} 件）</p><div className="mt-3 overflow-x-auto"><table className="w-full text-left text-xs"><thead><tr><th>指标</th><th>上市预测</th><th>实际</th><th>差异</th><th>资格与原因</th></tr></thead><tbody>{Object.entries(item.variance || {}).map(([key,raw])=>{const v=raw as any;return <tr key={key} className="border-t border-slate-100"><td className="py-2">{labels[key] || key}</td><td>{metric(key,v.predicted)}</td><td>{item.observation?.sold_units === 0 && ["selling_price","net_profit_per_unit","profit_margin_pct","ad_ratio","return_rate"].includes(key) ? "无销量，不适用" : metric(key,v.actual)}</td><td>{v.delta_pp != null ? `${display(v.delta_pp)} 百分点` : display(v.delta)}</td><td>{v.comparable ? "可比较" : "不可比较"}{v.reason_messages?.length ? ` · ${v.reason_messages.join('；')}` : v.reasons?.length ? ` · ${v.reasons.map(reasonLabel).join('；')}` : ""}</td></tr>})}</tbody></table></div>{item.observation?.sold_units === 0 && <p className="mt-2 text-xs text-amber-800">实际售出 0；每售出单位收入、利润及相关比率不适用。</p>}<p className="mt-2 text-xs text-slate-500">{item.eligibility?.has_comparable_values ? "存在可比较指标" : "暂无可比较指标"}{item.eligibility?.has_learning_values ? " · 可用于学习" : " · 暂不可用于学习"}{item.eligibility?.reason_messages?.length ? ` · ${item.eligibility.reason_messages.join("；")}` : item.eligibility?.reasons?.length ? ` · ${item.eligibility.reasons.map(reasonLabel).join("；")}` : ""}</p><p className="mt-2 text-sm text-slate-600">{item.lessons || "未填写经验总结"}</p></div>)}</div>
  </section>;
}

function EvidenceLedger({ project }: { project: Project }) {
  const refs = (project.sections.evidence?.amazon_official_snapshots || []) as any[];
  const supplyRecords = (project.sections.supply_chain?.search_records || []) as any[];
  return <div className="grid gap-5 lg:grid-cols-[.7fr_1.3fr]"><section className="rounded-2xl border border-slate-200 bg-[#17211c] p-6 text-white"><Eyebrow light>Evidence provenance</Eyebrow><h2 className="mt-1 font-serif text-2xl font-semibold">每个结论都能回到原始证据</h2><div className="mt-5 space-y-3">{refs.slice().reverse().map(item => { const isOE = item.source_type === "AMAZON_OPPORTUNITY_EXPLORER_EXPORT"; const href = isOE ? `/api/v1/candidates/${project.project_id}/opportunity-explorer/${item.snapshot_id}/raw` : `/api/v1/candidates/${project.project_id}/amazon-official/${item.snapshot_id}`; return <AuthenticatedLink key={item.snapshot_id} href={href} className="block w-full text-left rounded-xl border border-white/10 bg-white/5 p-3 hover:border-amber-300/50"><p className="text-xs font-semibold">{item.source_type}</p><p className="mt-1 break-all text-[10px] text-white/45">{item.snapshot_id}</p><p className="text-[10px] text-white/45">{item.captured_at || item.status}</p><p className="mt-2 text-[10px] text-amber-200">{isOE ? "下载原始报告 ↗" : "查看原始 API 快照 ↗"}</p></AuthenticatedLink>; })}{supplyRecords.slice().reverse().map(item => <AuthenticatedLink key={item.task_id} href={`/api/v1/supply-chain/search/1688-history/${item.task_id}`} className="block w-full text-left rounded-xl border border-white/10 bg-white/5 p-3 hover:border-amber-300/50"><p className="text-xs font-semibold">1688 采集记录 · {item.keyword}</p><p className="mt-1 break-all text-[10px] text-white/45">{item.task_id}</p><p className="mt-2 text-[10px] text-amber-200">查看采集快照 ↗</p></AuthenticatedLink>)}{!refs.length && !supplyRecords.length && <p className="text-sm text-white/50">尚无官方或供应链证据快照。</p>}</div></section><section className="overflow-x-auto rounded-2xl border border-slate-200 bg-white"><table className="min-w-[640px] w-full text-left text-sm"><thead className="bg-slate-50 text-xs text-slate-500"><tr><th className="p-3">字段</th><th>值</th><th>来源</th><th>置信度</th></tr></thead><tbody>{Object.entries(project.sections).flatMap(([section, values]) => Object.entries(values || {}).filter(([, raw]) => !(Array.isArray(raw) || (typeof raw === "object" && raw && !("value" in (raw as any))))).map(([key, raw]) => ({ section, key, raw }))).map(({ section, key, raw }) => { const point = typeof raw === "object" && raw ? raw as any : null; return <tr key={`${section}.${key}`} className="border-t border-slate-100"><td className="p-3 font-mono text-xs">{section}.{key}</td><td className="max-w-64 truncate">{String(point ? (point.value ?? "未知") : (raw ?? "未知"))}</td><td className="text-xs">{point ? evidenceLabel(point) : "来源未标注"}</td><td>{point?.confidence == null ? "—" : `${Math.round(Number(point.confidence) * 100)}%`}</td></tr>; })}</tbody></table></section></div>;
}

function HeroMetric({ label, value }: { label: string; value: string }) { return <div className="min-w-24 bg-[#1e2b24] px-4 py-4"><p className="text-[10px] uppercase tracking-wider text-white/45">{label}</p><p className="mt-1 font-serif text-lg font-semibold">{value}</p></div>; }
function Eyebrow({ children, light = false }: { children: React.ReactNode; light?: boolean }) { return <p className={`text-[10px] font-semibold uppercase tracking-[.18em] ${light ? "text-amber-200" : "text-amber-800"}`}>{children}</p>; }
function SamplingCosts({ project, onProfit, onSupply }: { project: Project; onProfit: () => void; onSupply: () => void }) {
  const stored = project.sections.cost as {calculated_at?: string; scenarios?: {base?: {selling_price?: number}};
    fees?: {fba_fee?: number}; estimated_platform_breakdown?: {fba_fee?: number};
    stress_test?: {max_landed_cost_at_10pct_margin?: number | null; landed_cost_per_unit?: number}} | undefined;
  const costAge = Date.now() - Date.parse(stored?.calculated_at || "");
  const planPrice = project.target_price && project.target_price > 0 ? project.target_price : undefined;
  const basis = stored?.scenarios?.base;
  const current = costAge >= 0 && costAge <= 30 * 86_400_000 && !!basis && (!planPrice || basis.selling_price === planPrice) &&
    (!project.concept_economics || project.concept_economics.state === "current" && project.concept_economics.scenario?.state === "current");
  const estimate = current ? stored : null;
  const reference = project.opportunity_cost_threshold;
  const threshold = !estimate && !reference?.stale ? reference : undefined;
  const ceiling = estimate ? estimate.stress_test?.max_landed_cost_at_10pct_margin : threshold?.limit;
  const landed = estimate?.stress_test?.landed_cost_per_unit;
  const quoteMissing = !project.reference_options?.quote_ids.length;
  const usd = (number?: number | null) => number == null ? "待核对" : `$${number.toFixed(2)}`;
  const status = ceiling === null || (ceiling != null && landed != null && landed > ceiling) ? "当前成本假设下先暂停打样"
    : quoteMissing ? "先补有效供应商报价和 MOQ" : !estimate ? "先复算配送、头程与到岸成本" : "对照实际包装和头程，再决定是否拿样";
  return <section className="rounded-xl border border-slate-200 bg-white p-4" aria-label="测品成本门槛">
    <div className="flex flex-wrap justify-between gap-2"><h2 className="font-semibold">测品成本门槛</h2>
      <div className="flex gap-3 text-sm text-primary-700"><button type="button" className="underline" onClick={onSupply}>核对供货</button><button type="button" className="underline" onClick={onProfit}>复算费用</button></div>
    </div>
    <dl className="mt-3 grid gap-2 text-sm sm:grid-cols-3">
      <div><dt className="text-xs text-slate-600">计划售价</dt><dd className="font-medium">{usd(planPrice ?? (estimate ? basis?.selling_price : undefined))}</dd></div>
      <div><dt className="text-xs text-slate-600">FBA 配送估算</dt><dd className="font-medium">{usd(estimate?.fees?.fba_fee ?? estimate?.estimated_platform_breakdown?.fba_fee ?? threshold?.fba_fee)}</dd></div>
      <div><dt className="text-xs text-slate-600">10% 净利到岸上限</dt><dd className="font-medium">{ceiling === null ? "当前假设下不可达" : usd(ceiling)}</dd></div>
    </dl>
    {threshold && <div className="mt-2"><p className="text-xs font-medium">来源机会的方案估算 · 待复核</p><ThresholdDetails value={threshold} /></div>}
    {!estimate && reference?.stale && <p className="mt-2 text-xs text-amber-800">来源机会的成本上限待更新</p>}
    <p className="mt-2 text-sm text-slate-600">{status}</p>
  </section>;
}

function Field({ label, children }: { label: string; children: React.ReactNode }) { return <label className="block"><span className="mb-1.5 block text-xs font-medium text-slate-500">{label}</span>{children}</label>; }
function StatusIcon({ status }: { status: string }) { return status === "passed" ? <span className="grid h-6 w-6 shrink-0 place-items-center rounded-full bg-emerald-100 text-emerald-700"><Check size={13} /></span> : status === "failed" ? <span className="grid h-6 w-6 shrink-0 place-items-center rounded-full bg-red-100 text-red-700"><AlertTriangle size={13} /></span> : <span className="grid h-6 w-6 shrink-0 place-items-center rounded-full bg-slate-100 text-slate-400"><Circle size={11} /></span>; }
function Empty({ text }: { text: string }) { return <div className="rounded-xl border border-dashed border-slate-300 p-5 text-center text-xs text-slate-400">{text}</div>; }
function ChipBlock({ title, values = [] }: { title: string; values?: string[] }) { return <div><p className="text-xs font-semibold text-slate-700">{title}</p><div className="mt-2 flex flex-wrap gap-1.5">{values.slice(0, 8).map(value => <span key={value} className="rounded-md bg-white/80 px-2 py-1 text-xs text-slate-600">{value}</span>)}{!values.length && <span className="text-xs text-slate-400">报告未提供</span>}</div></div>; }
function OfficialTopics({title,items}:{title:string;items:any[]}) {
  return <div className="mt-4"><h3 className="text-sm font-semibold">{title}</h3>{items.length === 0 ? <p className="mt-2 text-xs text-slate-500">未显示主题；请结合各端点状态判断是否取得结果。</p> : <div className="mt-2 grid gap-2 md:grid-cols-2">{items.map((item,index)=><div key={`${item.source_evidence_id || "source"}-${item.topic_id || index}`} className="rounded-lg bg-slate-50 p-3 text-xs"><p className="font-medium">{item.topic || "主题未知"} · {item.sentiment === "positive" ? "正向" : item.sentiment === "negative" ? "负向" : item.sentiment === "return" ? "退货主题" : "倾向未知"}</p><p className="mt-1 text-slate-500">{feedbackEndpointLabel(item.endpoint || "")} · {item.entity_type || "对象未知"} {item.entity_id || ""}</p><p className="mt-1 text-slate-500">来源 {item.source_evidence_id || "未知"} · 版本 {item.evidence_version ?? "未知"}</p>{Object.entries(item.metrics || {}).flatMap(([entity,values])=>formatOfficialTopicMetrics(entity,values).map((line,index)=><p key={`${entity}-${index}`} className="mt-1 text-slate-500">{line}</p>))}</div>)}</div>}</div>;
}

function OfficialComponents({components,assembledAt}:{components:NonNullable<ApiSnapshot["components"]>;assembledAt?:string}) {
  const labels:Record<string,string>={catalog:"商品目录",item_review_topics:"ASIN 评价主题",item_review_trends:"ASIN 评价趋势",browse_node_review_topics:"类目评价主题",browse_node_review_trends:"类目评价趋势",browse_node_return_topics:"类目退货主题",browse_node_return_trends:"类目退货趋势",product_type_definition:"商品类型约束"};
  const statuses:Record<string,string>={available:"已取得",empty:"已取得，结果为空",failed:"本次失败",not_requested:"未请求",running:"进行中",unsupported:"不支持",forbidden:"访问被拒绝",rate_limited:"请求受限",unresolved:"尚未确定",not_attempted:"尚未尝试",skipped:"未请求",unavailable:"未取得",unknown:"未知"};
  return <div className="mt-5 rounded-xl border border-slate-200 p-4"><p className="text-sm font-semibold">逐端点覆盖</p><p className="mt-1 text-xs text-slate-500">本次组装：{dateTime(assembledAt)}。失败时保留的上次成功仅供历史参考，不代表本次已取得。</p><div className="mt-3 grid gap-2 md:grid-cols-2">{Object.entries(components).map(([key,item])=><div key={key} className="rounded-lg bg-slate-50 p-3 text-xs text-slate-700"><p className="font-medium">{labels[key] || key} · {statuses[item.status || ""] || "状态未知"}{item.last_success?.expires_at && Date.parse(item.last_success.expires_at) < Date.now() ? " · 上次成功已过期" : ""}</p><p className="mt-1">对象：{item.entity_type || "未知"} {item.entity_id || "未知"} · 站点：{item.marketplace || "未知"}</p><p className="mt-1">{["available","empty"].includes(item.status || "") && item.cache_hit === true ? "本次采用缓存 · " : ""}本次尝试：{dateTime(item.last_attempt?.attempted_at)}{item.last_attempt?.error_code ? ` · ${item.last_attempt.error_code}` : ""}</p><p className="mt-1">上次成功观察：{dateTime(item.last_success?.observed_at)} · 到期：{dateTime(item.last_success?.expires_at)}</p></div>)}</div></div>;
}

function TopicList({ title, items = [], empty }: { title: string; items?: Array<{ topic: string; mentions?: number; star_rating_impact?: number }>; empty: string }) { return <div><h3 className="text-sm font-semibold">{title}</h3><div className="mt-3 max-h-64 space-y-2 overflow-auto">{items.slice(0, 20).map(item => <div key={item.topic} className="rounded-lg bg-slate-50 p-2.5 text-xs"><div className="flex justify-between gap-2"><span>{item.topic}</span><span className="text-slate-400">{item.mentions ?? "—"} mentions</span></div>{item.star_rating_impact != null && <p className="mt-1 text-[10px] text-amber-700">评分影响 {item.star_rating_impact > 0 ? "+" : ""}{item.star_rating_impact}</p>}</div>)}{!items.length && <Empty text={empty} />}</div></div>; }
function EvidenceMeta({ label, value }: { label: string; value: string }) { return <div><p className="font-medium text-slate-500">{label}</p><p className="mt-1 text-slate-800">{value}</p></div>; }
function MappingField({ fieldKey, columns, mapping, setMapping }: { fieldKey: string; columns: string[]; mapping: Record<string, string>; setMapping: (value: Record<string, string>) => void }) { return <label className="min-w-0 text-[11px] text-slate-500"><span className="mb-1 block truncate" title={fieldKey}>{OE_FIELD_LABELS[fieldKey] || fieldKey}</span><select value={mapping[fieldKey] || ""} onChange={event => setMapping({ ...mapping, [fieldKey]: event.target.value })} className="field !py-1.5 !text-xs"><option value="">未映射</option>{columns.map(column => <option key={column} value={column}>{column}</option>)}</select></label>; }
function formatRange(range?: [number | null, number | null]) { return !range || range[0] == null || range[1] == null ? "待测算" : `${range[0]}% ~ ${range[1]}%`; }
function pct(value?: number) { if (value == null) return undefined; return `${Math.round((Math.abs(value) <= 1 ? value * 100 : value) * 10) / 10}%`; }
function dateTime(value?: string) { if (!value) return "时间未知"; const date = new Date(value); return Number.isNaN(date.getTime()) ? value : date.toLocaleString("zh-CN"); }
function feedbackEndpointLabel(value: string) { return ({ item_review_topics: "ASIN 评价主题", item_review_trends: "ASIN 评价趋势", browse_node_review_topics: "类目评价主题", browse_node_review_trends: "类目评价趋势", browse_node_return_topics: "类目退货主题", browse_node_return_trends: "类目退货趋势" } as Record<string, string>)[value] || value; }
