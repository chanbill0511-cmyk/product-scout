"use client";

import React, { useEffect, useRef, useState } from "react";
import { apiFetch as fetch } from "@/lib/api";
import { Upload, FileSpreadsheet, Loader2, CheckCircle2, AlertTriangle, Download, Database, Search } from "lucide-react";
import Tag from "@/components/ui/Tag";
import AmazonReportInbox from "@/components/market/AmazonReportInbox";

type ImportType = "auto" | "competition" | "traffic_keywords" | "reviews";

interface TemplateMeta {
  label: string;
  import_type: string;
  purpose: string;
  required_fields: string[];
  recommended_fields: string[];
  minimum_rows: number;
  ideal_rows: number;
  next_action: string;
}

interface ValidationTypeSummary {
  status: "pass" | "warning" | "fail" | string;
  score: number;
  matched_required: string[];
  missing_required: string[];
  matched_recommended: string[];
  missing_recommended: string[];
  row_count: number;
  parsed_rows?: number;
  minimum_rows: number;
  ideal_rows?: number;
  next_action?: string;
}

interface ValidationSummary {
  status: "pass" | "warning" | "fail" | string;
  detected_types: string[];
  type_summaries: Record<string, ValidationTypeSummary>;
  row_count: number;
  warning_count: number;
  ready_for_radar: boolean;
}

interface ImportResult {
  filename: string;
  import_type: string;
  keyword: string;
  asin: string;
  detected_types: string[];
  field_validation: {
    columns: string[];
    row_count?: number;
    recognized: Record<string, Record<string, string>>;
    requirements: Record<string, string[]>;
    validation_by_type?: Record<string, ValidationTypeSummary>;
  };
  warnings: string[];
  evidence_records: { type: string; entity_type?: string; entity_id?: string; record_id?: string; source?: string; saved_at?: string }[];
  validation_summary?: ValidationSummary;
  next_actions?: string[];
  decision_run?: { run_id: string; created_at: string; entrypoint: string; decision: string; confidence: number } | null;
  opportunity_radar_url?: string;
  competition?: { import_count: number; opportunity_score: number; confidence: number } | null;
  traffic_keywords?: { count: number; items: { keyword: string; search_volume?: number | null }[] } | null;
  reviews?: { review_count: number; average_rating: number; negative_pct: number; sentiment_risk: string; top_negative_terms?: { term: string; count: number }[] } | null;
}

interface RiskMaterialResult {
  material_id: string;
  record_id: string;
  entity_type: string;
  entity_id: string;
  material_type: string;
  material_label: string;
  filename: string;
  size_bytes: number;
}

const MATERIAL_TYPES = [
  { value: "certification", label: "认证/检测报告" },
  { value: "supplier_authorization", label: "供应商授权/资质" },
  { value: "patent_search", label: "专利/商标检索记录" },
  { value: "insurance", label: "保险/责任险" },
  { value: "qc", label: "样品/质检记录" },
  { value: "other", label: "其他资料" },
];

const IMPORT_TYPES: { value: ImportType; label: string; detail: string }[] = [
  { value: "auto", label: "自动识别", detail: "适合不确定文件类型时使用" },
  { value: "competition", label: "竞品 CSV", detail: "ASIN、标题、品牌、价格、评论、评分" },
  { value: "traffic_keywords", label: "真实流量词", detail: "关键词、搜索量、ABA、点击/转化份额" },
  { value: "reviews", label: "评论 CSV", detail: "评分、标题、内容、日期、ASIN" },
];

export default function DataImportPage() {
  const [keyword, setKeyword] = useState("");
  const [asin, setAsin] = useState("");
  const [importType, setImportType] = useState<ImportType>("auto");
  const [file, setFile] = useState<File | null>(null);
  const [marketplace, setMarketplace] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<ImportResult | null>(null);
  const [templates, setTemplates] = useState<Record<string, string>>({});
  const [templateMeta, setTemplateMeta] = useState<Record<string, TemplateMeta>>({});
  const [materialFile, setMaterialFile] = useState<File | null>(null);
  const [materialType, setMaterialType] = useState("certification");
  const [materialNotes, setMaterialNotes] = useState("");
  const [materialLoading, setMaterialLoading] = useState(false);
  const [materialError, setMaterialError] = useState("");
  const [materialResult, setMaterialResult] = useState<RiskMaterialResult | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const materialInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    fetch("/api/v1/import/center/templates")
      .then((res) => res.json())
      .then((data) => {
        if (data.success) {
          setTemplates(data.data || {});
          setTemplateMeta(data.data?.template_meta || {});
        }
      })
      .catch(() => {
        setTemplates({});
        setTemplateMeta({});
      });
  }, []);

  const handleUpload = async () => {
    if (!file) {
      setError("请选择 CSV 文件");
      return;
    }
    if (importType !== "reviews" && !keyword.trim()) {
      setError("竞品和流量词导入必须填写关键词");
      return;
    }
    if (!marketplace) { setError("请选择数据所属的 Amazon 站点"); return; }
    setLoading(true);
    setError("");
    setResult(null);
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("keyword", keyword.trim());
      form.append("platform", "amazon");
      form.append("marketplace", marketplace);
      form.append("asin", asin.trim());
      form.append("import_type", importType);
      form.append("top_n", "10");
      const res = await fetch("/api/v1/import/center/csv", { method: "POST", body: form });
      const data = await res.json();
      if (!data.success) {
        setResult(data.data || null);
        throw new Error(data.message || "导入失败");
      }
      setResult(data.data);
    } catch (err: any) {
      setError(err.message || "导入失败");
    } finally {
      setLoading(false);
    }
  };

  const downloadTemplate = (key: string) => {
    const text = templates[key];
    if (!text) return;
    const blob = new Blob([text], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${key}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleMaterialUpload = async () => {
    if (!materialFile) {
      setMaterialError("请选择风险资料文件");
      return;
    }
    if (!keyword.trim() && !asin.trim()) {
      setMaterialError("上传风险资料必须填写关键词或 ASIN");
      return;
    }
    setMaterialLoading(true);
    setMaterialError("");
    setMaterialResult(null);
    try {
      const form = new FormData();
      form.append("file", materialFile);
      form.append("keyword", keyword.trim());
      form.append("asin", asin.trim());
      form.append("material_type", materialType);
      form.append("target_market", "US");
      form.append("notes", materialNotes.trim());
      const res = await fetch("/api/v1/import/center/risk-material", { method: "POST", body: form });
      const data = await res.json();
      if (!data.success) throw new Error(data.message || "上传失败");
      setMaterialResult(data.data);
    } catch (err: any) {
      setMaterialError(err.message || "上传失败");
    } finally {
      setMaterialLoading(false);
    }
  };

  return (
    <div className="max-w-6xl mx-auto space-y-6">
      <div>
        <h2 className="text-3xl font-bold text-slate-900">数据导入中心</h2>
        <p className="text-slate-500 mt-1">统一导入竞品、真实流量词和评论数据，导入后自动进入证据账本。</p>
      </div>

      <AmazonReportInbox />
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <section className="lg:col-span-2 bg-white border border-slate-200 rounded-xl p-6">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mb-5">
            <label className="block">
              <span className="text-sm font-medium text-slate-700">关键词</span>
              <input
                value={keyword}
                onChange={(e) => setKeyword(e.target.value)}
                placeholder="如 neck fan"
                className="mt-1 w-full px-3 py-2.5 rounded-lg border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-primary/20 focus:border-primary"
              />
            </label>
            <label className="block">
              <span className="text-sm font-medium text-slate-700">ASIN（评论导入可用）</span>
              <input
                value={asin}
                onChange={(e) => setAsin(e.target.value)}
                placeholder="如 B0XXXXXXX"
                className="mt-1 w-full px-3 py-2.5 rounded-lg border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-primary/20 focus:border-primary"
              />
            </label>
          </div>

          <label className="mb-5 block text-sm font-medium text-slate-700">数据所属站点<select value={marketplace} onChange={e => setMarketplace(e.target.value)} className="mt-1 block w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm"><option value="">请选择站点</option><option value="US">Amazon 美国站</option></select></label>
          <div className="mb-5">
            <p className="text-sm font-medium text-slate-700 mb-2">导入类型</p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              {IMPORT_TYPES.map((item) => (
                <button
                  key={item.value}
                  type="button"
                  onClick={() => setImportType(item.value)}
                  className={`text-left rounded-lg border px-4 py-3 transition ${
                    importType === item.value ? "border-primary bg-primary-50" : "border-slate-200 hover:border-primary/40"
                  }`}
                >
                  <span className="text-sm font-semibold text-slate-900">{item.label}</span>
                  <span className="block text-xs text-slate-500 mt-0.5">{item.detail}</span>
                </button>
              ))}
            </div>
          </div>

          <div
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              const picked = e.dataTransfer.files?.[0];
              if (picked) setFile(picked);
            }}
            className="border-2 border-dashed border-slate-200 rounded-xl p-8 text-center bg-slate-50"
          >
            <FileSpreadsheet size={36} className="mx-auto text-primary mb-3" />
            <p className="font-medium text-slate-800">{file ? file.name : "拖入 CSV 文件，或点击选择"}</p>
            <p className="text-xs text-slate-400 mt-1">支持 UTF-8 / GBK 编码</p>
            <input ref={inputRef} type="file" accept=".csv,text/csv" className="hidden" onChange={(e) => setFile(e.target.files?.[0] || null)} />
            <button
              type="button"
              onClick={() => inputRef.current?.click()}
              className="mt-4 px-4 py-2 rounded-lg border border-slate-200 bg-white text-sm text-slate-700 hover:border-primary/40"
            >
              选择文件
            </button>
          </div>

          {error && (
            <div className="mt-4 rounded-lg border border-danger/20 bg-danger-50 px-4 py-3 text-sm text-danger flex items-center gap-2">
              <AlertTriangle size={16} />
              {error}
            </div>
          )}

          <button
            type="button"
            onClick={handleUpload}
            disabled={loading}
            className="mt-5 inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-primary text-white font-medium hover:bg-primary-700 disabled:opacity-50"
          >
            {loading ? <Loader2 size={17} className="animate-spin" /> : <Upload size={17} />}
            {loading ? "导入中..." : "导入并写入证据"}
          </button>
        </section>

        <aside className="space-y-4">
          <section className="bg-white border border-slate-200 rounded-xl p-5">
            <h3 className="font-semibold text-slate-900 mb-3">示例模板</h3>
            {[
              ["competition_csv", "竞品 CSV"],
              ["traffic_keywords_csv", "真实流量词 CSV"],
              ["reviews_csv", "评论 CSV"],
            ].map(([key, label]) => {
              const meta = templateMeta[key];
              return (
                <button
                  key={key}
                  type="button"
                  onClick={() => downloadTemplate(key)}
                  className="w-full mb-3 rounded-lg border border-slate-200 px-3 py-3 text-left text-sm text-slate-700 hover:border-primary/40"
                >
                  <span className="flex items-center justify-between gap-2 font-semibold text-slate-900">
                    {meta?.label || label}
                    <Download size={15} className="shrink-0 text-slate-400" />
                  </span>
                  {meta && (
                    <>
                      <span className="block mt-1 text-xs leading-5 text-slate-500">{meta.purpose}</span>
                      <span className="block mt-2 text-[11px] text-slate-400">
                        必填 {meta.required_fields.length} 项 · 建议 {meta.recommended_fields.length} 项 · 最低 {meta.minimum_rows} 行
                      </span>
                    </>
                  )}
                </button>
              );
            })}
          </section>

          <section className="bg-white border border-slate-200 rounded-xl p-5">
            <h3 className="font-semibold text-slate-900 mb-2">写入标准</h3>
            <div className="space-y-2 text-sm text-slate-600">
              <p className="flex gap-2"><CheckCircle2 size={16} className="text-success shrink-0 mt-0.5" />竞品结构写入 competition_structure</p>
              <p className="flex gap-2"><CheckCircle2 size={16} className="text-success shrink-0 mt-0.5" />流量词写入 traffic_keywords</p>
              <p className="flex gap-2"><CheckCircle2 size={16} className="text-success shrink-0 mt-0.5" />评论写入 review_signals</p>
            </div>
          </section>
        </aside>
      </div>

      {result && (
        <section className="bg-white border border-slate-200 rounded-xl p-6">
          <div className="flex items-start justify-between gap-4 mb-5">
            <div>
              <h3 className="text-lg font-bold text-slate-900 flex items-center gap-2">
                <Database size={18} className="text-primary" />
                导入结果
              </h3>
              <p className="text-sm text-slate-500 mt-1">{result.filename} · {result.detected_types.join(" / ")}</p>
            </div>
            <div className="flex flex-wrap gap-1">
              {result.detected_types.map((type) => <Tag key={type} color="success" size="sm">{type}</Tag>)}
            </div>
          </div>

          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 mb-5">
            <Metric label="竞品" value={result.competition?.import_count ?? 0} />
            <Metric label="流量词" value={result.traffic_keywords?.count ?? 0} />
            <Metric label="评论" value={result.reviews?.review_count ?? 0} />
            <Metric label="证据记录" value={result.evidence_records?.length ?? 0} />
          </div>

          {result.validation_summary && (
            <div className="mb-5 rounded-lg border border-slate-200 bg-slate-50 p-4">
              <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
                <div>
                  <p className="text-sm font-semibold text-slate-800">字段校验</p>
                  <p className="text-xs text-slate-500">
                    总行数 {result.validation_summary.row_count} · 警告 {result.validation_summary.warning_count} ·
                    {result.validation_summary.ready_for_radar ? " 可进入机会雷达复评" : " 暂不建议进入机会雷达"}
                  </p>
                </div>
                <Tag
                  color={result.validation_summary.status === "pass" ? "success" : result.validation_summary.status === "fail" ? "danger" : "warning"}
                  size="sm"
                >
                  {result.validation_summary.status}
                </Tag>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                {Object.entries(result.validation_summary.type_summaries || {}).map(([type, summary]) => (
                  <ValidationCard key={type} type={type} summary={summary} />
                ))}
              </div>
            </div>
          )}

          {result.reviews && (
            <div className="mb-5 rounded-lg bg-slate-50 p-4">
              <p className="text-sm font-semibold text-slate-800 mb-2">评论信号</p>
              <div className="flex flex-wrap gap-2 text-xs">
                <span className="px-2 py-1 rounded bg-white border border-slate-100">均分 {result.reviews.average_rating}</span>
                <span className="px-2 py-1 rounded bg-white border border-slate-100">负面 {result.reviews.negative_pct}%</span>
                <span className="px-2 py-1 rounded bg-white border border-slate-100">风险 {result.reviews.sentiment_risk}</span>
              </div>
            </div>
          )}

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div>
              <p className="text-sm font-semibold text-slate-700 mb-2 flex items-center gap-1"><Search size={15} />字段识别</p>
              <div className="rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
                <p className="mb-2">列：{result.field_validation.columns.join(", ") || "未识别"}</p>
                {Object.entries(result.field_validation.recognized).map(([type, fields]) => (
                  <div key={type} className="mb-1">
                    <span className="font-medium">{type}: </span>
                    <span>{Object.keys(fields).join(", ") || "无"}</span>
                  </div>
                ))}
              </div>
            </div>
            <div>
              <p className="text-sm font-semibold text-slate-700 mb-2">警告反馈</p>
              <div className="rounded-lg bg-slate-50 p-3 min-h-[92px]">
                {result.warnings?.length ? (
                  <div className="flex flex-wrap gap-1">
                    {result.warnings.slice(0, 10).map((warning) => (
                      <span key={warning} className="px-2 py-0.5 rounded bg-amber-50 text-amber-700 border border-amber-100 text-[11px]">{warning}</span>
                    ))}
                  </div>
                ) : (
                  <p className="text-xs text-slate-400">未发现字段级警告。</p>
                )}
              </div>
            </div>
          </div>

          {(result.next_actions?.length || result.decision_run) && (
            <div className="mt-5 grid grid-cols-1 lg:grid-cols-2 gap-4">
              {result.next_actions?.length ? (
                <div className="rounded-lg bg-primary-50 border border-primary/15 p-4">
                  <p className="text-sm font-semibold text-slate-800 mb-2">下一步动作</p>
                  <div className="space-y-1.5">
                    {result.next_actions.map((action) => (
                      <p key={action} className="text-xs text-slate-600 flex gap-2">
                        <CheckCircle2 size={14} className="text-primary shrink-0 mt-0.5" />
                        <span>{action}</span>
                      </p>
                    ))}
                  </div>
                </div>
              ) : null}
              {result.decision_run ? (
                <div className="rounded-lg bg-slate-50 border border-slate-200 p-4">
                  <p className="text-sm font-semibold text-slate-800 mb-2">决策单记录</p>
                  <div className="grid grid-cols-2 gap-2 text-xs text-slate-600">
                    <span>入口：{result.decision_run.entrypoint}</span>
                    <span>结论：{result.decision_run.decision}</span>
                    <span>置信度：{Math.round((result.decision_run.confidence || 0) * 100)}%</span>
                    <span className="truncate" title={result.decision_run.run_id}>ID：{result.decision_run.run_id}</span>
                  </div>
                </div>
              ) : null}
            </div>
          )}
        </section>
      )}

      <section className="bg-white border border-slate-200 rounded-xl p-6">
        <div className="flex items-start justify-between gap-4 mb-5">
          <div>
            <h3 className="text-lg font-bold text-slate-900">风险资料上传</h3>
            <p className="text-sm text-slate-500 mt-1">上传证书、检测报告、授权文件或专利检索记录，写入风险资料包证据。</p>
          </div>
          <Tag color="warning" size="sm">risk_material</Tag>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-4">
          <label className="block">
            <span className="text-sm font-medium text-slate-700">资料类型</span>
            <select
              value={materialType}
              onChange={(e) => setMaterialType(e.target.value)}
              className="mt-1 w-full px-3 py-2.5 rounded-lg border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-primary/20 focus:border-primary"
            >
              {MATERIAL_TYPES.map((item) => (
                <option key={item.value} value={item.value}>{item.label}</option>
              ))}
            </select>
          </label>
          <label className="block md:col-span-2">
            <span className="text-sm font-medium text-slate-700">备注</span>
            <input
              value={materialNotes}
              onChange={(e) => setMaterialNotes(e.target.value)}
              placeholder="如供应商提供、覆盖型号、有效期等"
              className="mt-1 w-full px-3 py-2.5 rounded-lg border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-primary/20 focus:border-primary"
            />
          </label>
        </div>

        <div className="flex flex-col md:flex-row md:items-center gap-3">
          <input ref={materialInputRef} type="file" className="hidden" onChange={(e) => setMaterialFile(e.target.files?.[0] || null)} />
          <button
            type="button"
            onClick={() => materialInputRef.current?.click()}
            className="px-4 py-2 rounded-lg border border-slate-200 text-sm text-slate-700 hover:border-primary/40"
          >
            {materialFile ? materialFile.name : "选择资料文件"}
          </button>
          <button
            type="button"
            onClick={handleMaterialUpload}
            disabled={materialLoading}
            className="inline-flex items-center gap-2 px-5 py-2 rounded-lg bg-slate-900 text-white text-sm font-medium hover:bg-slate-800 disabled:opacity-50"
          >
            {materialLoading ? <Loader2 size={16} className="animate-spin" /> : <Upload size={16} />}
            上传资料
          </button>
        </div>

        {materialError && (
          <div className="mt-4 rounded-lg border border-danger/20 bg-danger-50 px-4 py-3 text-sm text-danger flex items-center gap-2">
            <AlertTriangle size={16} />
            {materialError}
          </div>
        )}
        {materialResult && (
          <div className="mt-4 rounded-lg border border-success/20 bg-success-50 px-4 py-3 text-sm text-success">
            已写入证据：{materialResult.material_label} · {materialResult.filename} · {materialResult.entity_type}:{materialResult.entity_id}
          </div>
        )}
      </section>
    </div>
  );
}

function Metric({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-lg bg-slate-50 p-4">
      <p className="text-xs text-slate-500">{label}</p>
      <p className="text-2xl font-bold text-slate-900">{value}</p>
    </div>
  );
}

function ValidationCard({ type, summary }: { type: string; summary: ValidationTypeSummary }) {
  const missingRequired = summary.missing_required || [];
  const missingRecommended = summary.missing_recommended || [];
  return (
    <div className="rounded-lg bg-white border border-slate-100 p-3">
      <div className="flex items-start justify-between gap-2 mb-2">
        <div>
          <p className="text-sm font-semibold text-slate-800">{type}</p>
          <p className="text-[11px] text-slate-400">
            解析 {summary.parsed_rows ?? 0} / 表格 {summary.row_count} 行
          </p>
        </div>
        <Tag color={summary.status === "pass" ? "success" : summary.status === "fail" ? "danger" : "warning"} size="sm">
          {summary.score}
        </Tag>
      </div>
      {missingRequired.length ? (
        <p className="text-[11px] leading-5 text-danger">缺必填：{missingRequired.join(", ")}</p>
      ) : (
        <p className="text-[11px] leading-5 text-success">必填字段完整</p>
      )}
      {missingRecommended.length ? (
        <p className="text-[11px] leading-5 text-amber-700">建议补：{missingRecommended.slice(0, 4).join(", ")}</p>
      ) : (
        <p className="text-[11px] leading-5 text-slate-500">建议字段完整</p>
      )}
    </div>
  );
}
