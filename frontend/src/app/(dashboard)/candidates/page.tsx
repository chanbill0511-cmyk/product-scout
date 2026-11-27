"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, ClipboardList, Loader2, Plus } from "lucide-react";
import { apiRequest } from "@/lib/api";
import { MoveToTrashButton } from "@/components/product/SelectionTrash";
import { candidateWorkspaceHref } from "@/lib/journeyNavigation";
import ProductImage from "@/components/product/ProductImage";
import { candidateImage, type CandidateImageContext } from "@/lib/productImageUrl";
import SourceCandidate from "@/components/candidate/SourceCandidate";
import { ScreenLine, type ScreenSummary } from "@/components/candidate/OpportunityProfitScreen";

type Candidate = CandidateImageContext & {
  project_id: string;
  revision: number;
  name: string;
  keyword: string;
  category: string;
  target_market: string;
  seller_account_alias: string;
  status: string;
  profit_screen_summary?: ScreenSummary & { estimate: boolean };
  workflow_stage?: string; user_decision?: {decision:string} | null; system_assessment?: Candidate["assessment"] & {decision:string; evidence_gate?: Candidate["assessment"]["amazon_official_gate"]};
  updated_at: string;
  assessment: {
    evidence_completeness: number | null;
    confidence: number;
    next_actions: string[];
    opportunity_index?: number;
    amazon_official_gate?: {
      passed: boolean;
      checks: Record<string, { status: string; label: string }>;
    };
  };
};

const STATUS_STYLE: Record<string, string> = {
  BLOCKED: "bg-red-50 text-red-700",
  INSUFFICIENT_DATA: "bg-amber-50 text-blue-700",
  VALIDATE: "bg-blue-50 text-blue-700",
  SAMPLE: "bg-emerald-50 text-emerald-700",
  WATCH: "bg-slate-100 text-slate-700",
  REJECT: "bg-red-50 text-red-700",
  LAUNCHED: "bg-purple-50 text-purple-700",
};

const STATUS_LABEL: Record<string, string> = {
  BLOCKED: "已阻断",
  INSUFFICIENT_DATA: "待补数据",
  VALIDATE: "继续验证",
  SAMPLE: "可以打样",
  WATCH: "观察",
  REJECT: "放弃",
  LAUNCHED: "已上架",
};

const STAGE_LABELS: Record<string,string> = { COLLECTED:"已收集", RESEARCH:"研究中", INQUIRY:"询价中", SAMPLE:"打样中", PURCHASE:"采购中", LAUNCHED:"已上架", REVIEWED:"已复盘" };
const USER_DECISIONS: Record<string,string> = { CONTINUE:"继续研究", WATCH:"观察", REJECT:"放弃", SAMPLE:"打样" };

export default function CandidatesPage() {
  const [records, setRecords] = useState<Candidate[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [summary, setSummary] = useState({ total: 0, pending_tasks: 0, due_reviews: 0, average_profit_margin_variance: null as number | null });
  const [backtest, setBacktest] = useState<{
    reviewed_project_count: number; reviewed_projects?: {project_id: string; horizons: number[]}[]; profit_margin_mae: number | null;
    minimum_sample_warning?: string | null; experience_tags?: Array<{ tag: string; count: number }>;
    official_signal_validation?: Array<{ signal: string; outcome: string; sample_count: number; correlation: number | null; interpretation: string }>;
    weight_calibration?: { eligible: boolean; mode: string; note: string };
  }>({ reviewed_project_count: 0, profit_margin_mae: null });
  const projectsById = new Map(records.map((project) => [project.project_id, project]));
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");
  const [form, setForm] = useState({ name: "", keyword: "", asin: "", source_1688_url: "", target_market: "US", seller_account_alias: "default" });

  const load = async () => {
    setLoading(true);
    try {
      const [data, calibration] = await Promise.all([
        apiRequest<{ records: Candidate[]; summary: typeof summary }>("/api/v1/candidates"),
        apiRequest<typeof backtest>("/api/v1/candidates/analytics/backtest"),
      ]);
      setRecords(data.records);
      setSummary(data.summary);
      setBacktest(calibration);
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "加载失败");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { void load(); }, []);

  const create = async () => {
    setCreating(true);
    try {
      const project = await apiRequest<Candidate>("/api/v1/candidates", {
        method: "POST",
        body: JSON.stringify(form),
      });
      window.location.href = `/candidates/${project.project_id}`;
    } catch (e) {
      setError(e instanceof Error ? e.message : "创建失败");
    } finally {
      setCreating(false);
    }
  };

  return (
    <div className="max-w-6xl mx-auto space-y-6">
      <div>
        <h2 className="mt-1 text-2xl font-semibold text-slate-900 sm:text-3xl">选品项目工作台</h2>

      </div>

      <details className="rounded-xl border border-slate-200 bg-white p-4"><summary className="cursor-pointer font-medium">新建候选</summary><div className="mt-4"><SourceCandidate />

      <div className="bg-white border border-slate-200 rounded-2xl p-5">
        <div className="flex items-center gap-2 font-semibold text-slate-900 mb-4">
          <Plus size={18} className="text-blue-700" /> 从一个候选方向开始
        </div>
        <div className="grid md:grid-cols-3 xl:grid-cols-6 gap-3">
          <input className="input" placeholder="产品名称" value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} />
          <input className="input" placeholder="关键词" value={form.keyword} onChange={e => setForm({ ...form, keyword: e.target.value })} />
          <input className="input" placeholder="ASIN（可选）" value={form.asin} onChange={e => setForm({ ...form, asin: e.target.value })} />
          <input className="input" placeholder="1688 链接（可选）" value={form.source_1688_url} onChange={e => setForm({ ...form, source_1688_url: e.target.value })} />
          <input className="input" placeholder="Amazon 账号别名" value={form.seller_account_alias} onChange={e => setForm({ ...form, seller_account_alias: e.target.value })} />
          <button
            onClick={create}
            disabled={creating || ![form.name, form.keyword, form.asin, form.source_1688_url].some(value => value.trim())}
            className="bg-white text-slate-900 rounded-xl px-4 py-2.5 font-medium disabled:opacity-50 flex items-center justify-center gap-2"
          >
            {creating ? <Loader2 className="animate-spin" size={18} /> : <Plus size={18} />} 创建项目
          </button>
        </div>
      </div>

      </div></details>
      {error && <div className="bg-red-50 text-red-700 rounded-xl p-4 text-sm">{error}</div>}

      <details className="rounded-xl border border-slate-200 bg-white p-4"><summary className="cursor-pointer font-medium">复盘与统计</summary><div className="mt-4 grid grid-cols-2 md:grid-cols-4 gap-3 sm:gap-4">
        <SummaryCard label="候选产品" value={summary.total} />
        <SummaryCard label="待处理任务" value={summary.pending_tasks} />
        <SummaryCard label="到期复盘" value={summary.due_reviews} />
        <SummaryCard label="利润率平均偏差" value={summary.average_profit_margin_variance == null ? "待积累" : `${summary.average_profit_margin_variance}%`} />
      </div>

      <div className="grid gap-4 rounded-2xl border border-slate-200 bg-white p-5 text-slate-900 md:grid-cols-[1fr_auto_auto]">
        <div>

          <p className="mt-1 text-xl font-semibold">复盘校准状态</p>
          <p className="mt-1 text-xs text-slate-500">{backtest.minimum_sample_warning || "复盘样本已达到校准观察门槛"}</p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-slate-50 px-5 py-3"><p className="text-[10px] text-slate-500">已复盘项目</p><p className="mt-1 text-xl">{backtest.reviewed_project_count}</p></div>
        <div className="rounded-xl border border-slate-200 bg-slate-50 px-5 py-3"><p className="text-[10px] text-slate-500">利润率 MAE</p><p className="mt-1 text-xl">{backtest.profit_margin_mae == null ? "待积累" : `${backtest.profit_margin_mae} 个百分点`}</p></div>
      </div>
      <div className="rounded-2xl border border-slate-200 bg-white p-5">
        <div className="flex flex-wrap items-start justify-between gap-3"><div><h3 className="mt-1 text-xl font-semibold">官方信号与实际结果的观察</h3></div><span className={`rounded-full px-3 py-1 text-xs ${backtest.weight_calibration?.eligible ? "bg-emerald-100 text-emerald-700" : "bg-slate-100 text-slate-600"}`}>{backtest.weight_calibration?.eligible ? "可人工复核样本" : "继续积累样本"}</span></div>
        <p className="mt-2 text-xs text-slate-500">{backtest.weight_calibration?.note || "等待 30/60/90 天复盘数据"}</p>
        <div className="mt-4 grid gap-2 md:grid-cols-3">{backtest.official_signal_validation?.slice(0, 6).map(item => <div key={`${item.signal}-${item.outcome}`} className="rounded-xl bg-slate-50 p-3 text-xs"><p className="font-medium text-slate-700">{signalLabel(item.signal)} → {outcomeLabel(item.outcome)}</p><p className="mt-1 text-slate-500">样本 {item.sample_count} · {item.correlation == null ? "相关性待计算" : `相关系数 ${item.correlation}`}</p><p className="mt-1 text-blue-700">{item.interpretation}</p></div>)}{!backtest.official_signal_validation?.length && <p className="text-xs text-slate-400">尚无同时包含官方信号与真实结果的复盘项目。</p>}</div>
      </div>

      <section className="mt-4 border-t border-slate-200 pt-4" aria-label="复盘项目">
        <h3 className="font-semibold">复盘项目</h3>
        {!(backtest.reviewed_projects || []).length && <p className="mt-2 text-sm text-slate-600">暂无复盘记录。</p>}
        <ul className="divide-y divide-slate-200">
          {(backtest.reviewed_projects || []).map((row) => {
            const project = projectsById.get(row.project_id);
            if (!project) return null;
            return <li key={row.project_id}><Link href={candidateWorkspaceHref(row.project_id, "review")} className="flex items-center gap-3 py-3 hover:text-primary-700">
              <ProductImage {...candidateImage(project)} title={project.name} className="h-14 w-14" />
              <div className="min-w-0"><p className="break-words font-medium">{project.name}</p><p className="text-xs text-slate-600">复盘周期 · {row.horizons.map(days => `${days} 天`).join(" / ")}</p></div>
            </Link></li>;
          })}
        </ul>
      </section>
      </details>
      {records.length > 0 && <div className="sticky top-16 z-10 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4"><p role="status" className="text-sm text-slate-600">已选 {selected.length} 个候选 · 选择 2–5 个进行比较</p>{selected.length >= 2 ? <Link className="btn-dark" href={`/compare?${new URLSearchParams({project_ids:selected.join(",")}).toString()}`}>比较所选候选</Link> : <button type="button" className="btn-light" disabled>比较所选候选</button>}</div>}
      {loading ? (
        <div className="py-16 flex justify-center"><Loader2 className="animate-spin text-primary" /></div>
      ) : records.length === 0 ? (
        <div className="bg-white border border-dashed border-slate-300 rounded-2xl py-16 text-center">
          <ClipboardList className="mx-auto text-slate-300 mb-3" size={38} />
          <p className="text-slate-600">还没有候选产品，从一个关键词或 1688 链接开始。</p>
        </div>
      ) : (
        <div className="grid md:grid-cols-2 gap-4">
          {records.map(project => (
            <div key={project.project_id} className="space-y-2">
            <Link href={`/candidates/${project.project_id}`} className="group block bg-white border border-slate-200 rounded-2xl p-5 hover:border-blue-400 hover:shadow-[0_14px_40px_rgba(23,33,28,.08)] transition">
              <div className="flex items-start gap-3">
                <ProductImage {...candidateImage(project)} title={project.name} className="h-14 w-14" />
                <div className="min-w-0 flex-1">
                  <h3 className="break-words font-semibold text-slate-900">{project.name}</h3>
                  <p className="text-sm text-slate-500 mt-1">{project.keyword || "未填写关键词"} · {project.target_market} · {project.seller_account_alias || "default"} · {project.category}</p>
                </div>
                <span className={`px-2.5 py-1 rounded-full text-xs font-medium ${STATUS_STYLE[project.system_assessment?.decision || project.status] || STATUS_STYLE.WATCH}`}>
                  系统：{STATUS_LABEL[project.system_assessment?.decision || project.status] || project.system_assessment?.decision || project.status}
                </span>
              </div>
              <p className="mt-3 text-xs text-slate-500">执行：{STAGE_LABELS[project.workflow_stage || ""] || "未知"} · 人工决定：{USER_DECISIONS[project.user_decision?.decision || ""] || "未记录"}</p>
              <p className="mt-2 text-xs"><ScreenLine summary={project.profit_screen_summary} estimate={project.profit_screen_summary?.estimate} /></p>
              <div className="mt-5">
                <div className="flex justify-between text-xs text-slate-500 mb-1.5">
                  <span>证据完整度</span>
                  <span>{project.assessment?.evidence_completeness == null ? "未知" : `${Math.round(project.assessment.evidence_completeness * 100)}%`}</span>
                </div>
                {project.assessment?.evidence_completeness != null && <div className="h-2 bg-slate-100 rounded-full overflow-hidden">
                  <div className="h-full bg-amber-600 rounded-full" style={{ width: `${project.assessment.evidence_completeness * 100}%` }} />
                </div>}
              </div>
              <div className="mt-4 grid grid-cols-4 gap-1">
                {["amazon_demand", "supplier_match", "pessimistic_profit", "risk_review"].map(key => {
                  const check = (project.system_assessment?.evidence_gate || project.assessment?.amazon_official_gate)?.checks?.[key];
                  return <span key={key} title={check?.label || key} className={`h-1.5 rounded-full ${check?.status === "passed" ? "bg-emerald-500" : check?.status === "failed" ? "bg-red-500" : "bg-slate-200"}`} />;
                })}
              </div>
              <div className="mt-4 flex items-center justify-between text-sm">
                <span className="text-slate-500 line-clamp-1">{project.assessment?.next_actions?.[0] || "打开项目继续分析"}</span>
                <ArrowRight size={16} className="text-blue-700 shrink-0 transition-transform group-hover:translate-x-1" />
              </div>
            </Link>
            <div className="flex flex-wrap items-start justify-between gap-2 px-1"><label className="flex min-w-0 items-center gap-2 px-2 text-sm text-slate-600"><input type="checkbox" checked={selected.includes(project.project_id)} disabled={!selected.includes(project.project_id) && selected.length >= 5} onChange={() => setSelected(current => current.includes(project.project_id) ? current.filter(id => id !== project.project_id) : current.length < 5 ? [...current, project.project_id] : current)} />选择 {project.name} 进行比较</label>
              <MoveToTrashButton kind="candidates" id={project.project_id} revision={project.revision} name={project.name}
                onMoved={() => {
                  setRecords(current => current.filter(item => item.project_id !== project.project_id));
                  setSelected(current => current.filter(id => id !== project.project_id));
                  void load();
                }} />
            </div>
            </div>
          ))}
        </div>
      )}
      <style jsx>{`.input { width:100%; border:1px solid rgb(226 232 240); border-radius:.75rem; padding:.625rem .75rem; font-size:.875rem; outline:none } .input:focus { border-color:rgb(59 130 246) }`}</style>
    </div>
  );
}

function SummaryCard({ label, value }: { label: string; value: string | number }) {
  return <div className="bg-white border border-slate-200 rounded-xl p-4"><p className="text-xs text-slate-500">{label}</p><p className="text-xl font-bold text-slate-900 mt-1">{value}</p></div>;
}

function signalLabel(value: string) {
  return ({ amazon_opportunity_score: "官方机会分", demand_strength: "需求强度", competition_accessibility: "竞争可进入性", trend_stability: "趋势稳定性" } as Record<string, string>)[value] || value;
}

function outcomeLabel(value: string) {
  return ({ monthly_units: "实际销量", return_rate: "实际退货率", profit_margin_pct: "实际利润率" } as Record<string, string>)[value] || value;
}
