"use client";

import React, { useState } from "react";
import { apiFetch as fetch } from "@/lib/api";
import { Shield, AlertTriangle, CheckCircle, XCircle, Loader2, FileText, Scale, Globe, Truck, Gavel, Info, Brain, Image as ImageIcon, Upload, ClipboardCheck } from "lucide-react";
import ProgressBar from "@/components/ui/ProgressBar";
import Tag from "@/components/ui/Tag";
import DataSourceBadge from "@/components/ui/DataSourceBadge";
import AmazonCategorySelect from "@/components/ui/AmazonCategorySelect";

interface RiskResult {
  risk_score: number;
  risk_level: string;
  is_blocked: boolean;
  risk_gate?: string;
  dimensions: Record<string, { score: number; label: string; detail: string; status?: string }>;
  warning_flags: string[];
  summary: string;
  patent_matches?: any[];
  missing_certs: any[];
  tariff_info: any;
  category_context?: { amazon_category_label: string; amazon_category_path: string[]; risk_category: string; match_type: string };
  design_patent?: {
    design_risk_score: number;
    risk_level: string;
    risk_gate: string;
    legal_status: string;
    visual_features: string[];
    shape_keywords?: string[];
    locarno_candidates: { class_no: string; label: string; reason?: string }[];
    search_queries: string[];
    matches: {
      patent_number: string; title: string; assignee?: string; relevance: number;
      risk_score: number; risk_level: string; recommendation?: string; source?: string;
      patent_id?: string; source_url?: string; matched_terms?: string[];
    }[];
    sources_checked?: string[];
    source_status?: Record<string, any>;
    manual_review_links?: { source: string; url: string; purpose: string; required_for?: string[] }[];
    reason_codes: string[];
    next_actions: string[];
    confidence: number;
    data_source: string;
    search_executed?: boolean;
    search_performed: boolean;
    image_evidence?: { provided: boolean; source: string; filename?: string; url?: string };
    disclaimer?: string;
  };
  ai_analysis?: {
    headline: string; risk_notes: string[]; compliance_focus: string[];
    platform_notes: string[]; next_actions: string[]; confidence_warning: string;
  };
  ai_meta?: { source?: string; confidence?: number; warnings?: string[] };
  prelaunch_checklist?: {
    gate: string;
    label: string;
    summary: string;
    required_before_launch: string[];
    documents_to_collect: string[];
    disclaimer: string;
    items: {
      key: string;
      title: string;
      status: "PASS" | "PENDING" | "NEEDS_REVIEW" | "BLOCKED";
      detail: string;
      actions: string[];
    }[];
  };
  risk_package?: {
    package_id: string;
    gate: "READY" | "NEEDS_REVIEW" | "BLOCKED";
    label: string;
    completion: { total: number; passed: number; missing: number; needs_review: number; blocked: number; pct: number };
    documents: {
      key: string;
      title: string;
      owner: string;
      stage: string;
      status: "PASS" | "PENDING" | "NEEDS_REVIEW" | "BLOCKED" | "MISSING";
      required: boolean;
      source_detail?: string;
      actions: string[];
    }[];
    blockers: { key: string; title: string; status: string; owner: string; stage: string }[];
    next_actions: string[];
    disclaimer: string;
  };
}

const levelColors: Record<string, string> = {
  LOW: "bg-success-50 text-success border-success/20",
  MEDIUM: "bg-warning-50 text-warning border-warning/20",
  HIGH: "bg-orange-50 text-orange-600 border-orange-200",
  BLOCKED: "bg-danger-50 text-danger border-danger/20",
};

const levelIcons: Record<string, React.ReactNode> = {
  LOW: <CheckCircle size={48} className="text-success" />,
  MEDIUM: <AlertTriangle size={48} className="text-warning" />,
  HIGH: <AlertTriangle size={48} className="text-orange-500" />,
  BLOCKED: <XCircle size={48} className="text-danger" />,
};

const levelLabels: Record<string, string> = {
  LOW: "低风险 — 未见明显阻断",
  MEDIUM: "中等风险 — 建议关注以下维度",
  HIGH: "高风险 — 需要谨慎评估",
  BLOCKED: "阻断 — 不建议选品",
};

const dimIcons: Record<string, React.ReactNode> = {
  patent: <FileText size={16} />,
  trademark: <Gavel size={16} />,
  compliance: <Scale size={16} />,
  platform: <Globe size={16} />,
  supply_chain: <Truck size={16} />,
  design_patent: <ImageIcon size={16} />,
};

const dimDescriptions: Record<string, string> = {
  patent: "专利风险评估 — 扫描USPTO数据库，识别外观、实用新型专利冲突",
  trademark: "商标风险评估 — 检测商标冲突、品牌相似度及侵权可能性",
  compliance: "合规风险评估 — 检查FCC/CE/FDA等强制认证要求",
  platform: "平台风险评估 — 分析亚马逊政策、类目限制、账号安全",
  supply_chain: "供应链风险评估 — 关税、供应商稳定性、物流成本",
  design_patent: "外观专利粗筛 — 基于图片/标题提取外观特征，生成 LOC 和设计专利检索候选",
};

const designGateLabels: Record<string, string> = {
  PASS: "未见明显候选",
  NEEDS_REVIEW: "待确认",
  HIGH_RISK: "高风险复核",
  BLOCKED: "阻断",
};

const checklistStatusLabels: Record<string, string> = {
  PASS: "通过",
  PENDING: "待确认",
  NEEDS_REVIEW: "需复核",
  BLOCKED: "阻断",
  MISSING: "缺失",
};

function checklistTone(status?: string) {
  if (status === "PASS") return "bg-success-50 text-success border-success/20";
  if (status === "BLOCKED") return "bg-danger-50 text-danger border-danger/20";
  if (status === "MISSING") return "bg-orange-50 text-orange-600 border-orange-200";
  if (status === "NEEDS_REVIEW" || status === "PENDING") return "bg-warning-50 text-warning border-warning/20";
  return "bg-slate-100 text-slate-600 border-slate-200";
}

function riskScoreTone(score: number) {
  return score > 70 ? "text-danger" : score > 40 ? "text-warning" : "text-success";
}

function designGateTone(gate?: string) {
  if (gate === "HIGH_RISK" || gate === "BLOCKED") return "bg-danger-50 text-danger border-danger/20";
  if (gate === "NEEDS_REVIEW") return "bg-warning-50 text-warning border-warning/20";
  return "bg-success-50 text-success border-success/20";
}

export default function RiskPage() {
  const [title, setTitle] = useState("");
  const [category, setCategory] = useState("electronics");
  const [market, setMarket] = useState("US");
  const [supplierCount, setSupplierCount] = useState(3);
  const [supplierRating, setSupplierRating] = useState(4.0);
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<RiskResult | null>(null);
  const [activeTab, setActiveTab] = useState<string>("overview");
  const [dataSource, setDataSource] = useState<{ source: string; timestamp: string | null }>({ source: "mock", timestamp: null });
  const [enableDesignScan, setEnableDesignScan] = useState(true);
  const [imageUrl, setImageUrl] = useState("");
  const [imageBase64, setImageBase64] = useState("");
  const [imageFileName, setImageFileName] = useState("");

  const handleScan = async () => {
    if (!title.trim()) return;
    setLoading(true);
    setActiveTab("overview");
    try {
      const res = await fetch("/api/v1/risk/assess", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title, category, target_market: market,
          supplier_count: supplierCount, supplier_rating: supplierRating,
          image_url: imageUrl,
          image_base64: imageBase64,
          enable_design_patent_scan: enableDesignScan,
        }),
      });
      const data = await res.json();
      setResult(data.data);
      setDataSource({ source: data.source || "mock", timestamp: data.data_timestamp || null });
    } finally {
      setLoading(false);
    }
  };

  const handleImageFile = (file?: File) => {
    if (!file) {
      setImageBase64("");
      setImageFileName("");
      return;
    }
    setImageFileName(file.name);
    const reader = new FileReader();
    reader.onload = () => {
      const value = String(reader.result || "");
      setImageBase64(value.split(",", 2)[1] || value);
    };
    reader.readAsDataURL(file);
  };

  const presets = [
    "Portable Blender", "LED Desk Lamp", "Wireless Earbuds",
    "Yoga Mat", "Silicone Kitchen Utensils", "Dog Toys",
    "Phone Case", "Resistance Bands", "Water Bottle",
  ];

  return (
    <div className="max-w-5xl mx-auto">
      <div className="flex items-center justify-between mb-3">
        <div>
          <h2 className="text-3xl font-bold text-slate-900">风险扫描</h2>
          <p className="text-slate-500">专利 · 商标 · 合规 · 平台 · 供应链 — 五维风险评估，输出详细报告</p>
        </div>
        {result && <DataSourceBadge source={dataSource.source as "real" | "ai" | "mock" | "mixed"} timestamp={dataSource.timestamp} />}
      </div>

      {/* Input */}
      <div className="bg-white rounded-xl border border-slate-200 p-6 mb-6">
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4 mb-4">
          <div className="lg:col-span-2">
            <label className="text-xs text-slate-500 mb-1 block">产品名称</label>
            <input
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && handleScan()}
              placeholder="如 Portable Blender USB Rechargeable"
              className="w-full px-4 py-2.5 rounded-lg border border-slate-200 focus:outline-none focus:ring-2 focus:ring-primary/20"
            />
          </div>
          <div>
            <label className="text-xs text-slate-500 mb-1 block">品类</label>
            <AmazonCategorySelect
              value={category}
              onChange={setCategory}
              className="w-full px-4 py-2.5 rounded-lg border border-slate-200 bg-white focus:outline-none focus:ring-2 focus:ring-primary/20"
            />
          </div>
          <div>
            <label className="text-xs text-slate-500 mb-1 block">目标市场</label>
            <select
              value={market}
              onChange={(e) => setMarket(e.target.value)}
              className="w-full px-4 py-2.5 rounded-lg border border-slate-200 bg-white focus:outline-none focus:ring-2 focus:ring-primary/20"
            >
              <option value="US">美国 (US)</option>
              <option value="EU">欧盟 (EU)</option>
              <option value="JP">日本 (JP)</option>
              <option value="UK">英国 (UK)</option>
              <option value="CA">加拿大 (CA)</option>
              <option value="GLOBAL">全球补充复核 (GLOBAL)</option>
            </select>
          </div>
        </div>

        <div className="mb-4 rounded-xl border border-slate-200 bg-slate-50 p-4">
          <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-3 mb-3">
            <div className="flex items-center gap-2">
              <div className="w-8 h-8 rounded-lg bg-primary/10 text-primary flex items-center justify-center">
                <ImageIcon size={16} />
              </div>
              <div>
                <p className="text-sm font-semibold text-slate-800">外观专利风险粗筛</p>
                <p className="text-xs text-slate-500">AI 提取外观特征和 LOC 候选，真实检索缺失时保持“待确认”</p>
              </div>
            </div>
            <label className="inline-flex items-center gap-2 text-sm text-slate-600">
              <input
                type="checkbox"
                checked={enableDesignScan}
                onChange={(e) => setEnableDesignScan(e.target.checked)}
                className="rounded border-slate-300"
              />
              启用粗筛
            </label>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <div>
              <label className="text-xs text-slate-500 mb-1 block">产品图片 URL</label>
              <input
                type="url"
                value={imageUrl}
                onChange={(e) => setImageUrl(e.target.value)}
                placeholder="https://..."
                className="w-full px-3 py-2 rounded-lg border border-slate-200 bg-white text-sm focus:outline-none focus:ring-2 focus:ring-primary/20"
              />
            </div>
            <div>
              <label className="text-xs text-slate-500 mb-1 block">上传产品图</label>
              <label className="h-[38px] px-3 rounded-lg border border-dashed border-slate-300 bg-white text-sm text-slate-500 hover:border-primary/40 hover:text-primary transition flex items-center gap-2 cursor-pointer">
                <Upload size={15} />
                <span className="truncate">{imageFileName || "选择图片文件"}</span>
                <input
                  type="file"
                  accept="image/*"
                  onChange={(e) => handleImageFile(e.target.files?.[0])}
                  className="hidden"
                />
              </label>
            </div>
          </div>
        </div>

        {/* Advanced Options */}
        <details className="mb-4">
          <summary className="text-xs text-slate-400 cursor-pointer hover:text-slate-600">高级选项</summary>
          <div className="grid grid-cols-2 gap-4 mt-2 pt-2 border-t border-slate-100">
            <div>
              <label className="text-xs text-slate-500 mb-1 block">供应商数量</label>
              <input type="number" value={supplierCount} onChange={e => setSupplierCount(+e.target.value)} min={0} max={10} className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm" />
            </div>
            <div>
              <label className="text-xs text-slate-500 mb-1 block">供应商评分</label>
              <input type="number" value={supplierRating} onChange={e => setSupplierRating(+e.target.value)} min={0} max={5} step={0.1} className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm" />
            </div>
          </div>
        </details>

        <div className="flex gap-3">
          <button
            onClick={handleScan}
            disabled={loading || !title.trim()}
            className="flex-1 py-3 bg-primary text-white rounded-xl font-medium hover:bg-primary-700 disabled:opacity-50 transition flex items-center justify-center gap-2"
          >
            {loading ? <Loader2 size={20} className="animate-spin" /> : <Shield size={20} />}
            {loading ? "扫描中..." : "开始五维风险扫描"}
          </button>
        </div>

        {/* Quick presets */}
        <div className="mt-4 flex flex-wrap gap-2">
          <span className="text-xs text-slate-400 self-center mr-1">快速选择:</span>
          {presets.map(p => (
            <button
              key={p}
              onClick={() => { setTitle(p); }}
              className="text-xs px-2 py-1 bg-slate-50 border border-slate-200 rounded hover:bg-primary-50 hover:border-primary/30 transition"
            >
              {p}
            </button>
          ))}
        </div>
      </div>

      {/* Results */}
      {result && (
        <div className="space-y-6">
          {/* Score Overview */}
          <div className="bg-white rounded-xl border border-slate-200 p-8 text-center">
            <div className="flex justify-center mb-4">
              {levelIcons[result.risk_level]}
            </div>
            <div className="text-5xl font-bold mb-2 text-slate-900">{result.risk_score}</div>
            <div className={`inline-block px-4 py-1 rounded-full text-sm font-medium ${levelColors[result.risk_level]}`}>
              {levelLabels[result.risk_level]}
            </div>
            {result.is_blocked && (
              <div className="mt-4 p-3 bg-danger-50 text-danger rounded-lg text-sm font-medium border border-danger/20">
                该产品触发阻断条件，强烈不建议选品
              </div>
            )}
          </div>

          {result.design_patent && (
            <div className="bg-white rounded-xl border border-slate-200 p-6">
              <div className="flex flex-col md:flex-row md:items-start md:justify-between gap-4">
                <div>
                  <h3 className="font-semibold text-slate-900 flex items-center gap-2">
                    <ImageIcon size={18} className="text-primary" />外观专利风险粗筛
                  </h3>
                  <p className="text-sm text-slate-500 mt-1">
                    {result.design_patent.legal_status} · 置信度 {Math.round(result.design_patent.confidence * 100)}%
                  </p>
                </div>
                <div className="flex items-center gap-3">
                  <span className={`px-3 py-1 rounded-full text-sm font-medium border ${designGateTone(result.design_patent.risk_gate)}`}>
                    {designGateLabels[result.design_patent.risk_gate] || result.design_patent.risk_gate}
                  </span>
                  <div className="text-right">
                    <div className={`text-3xl font-bold ${riskScoreTone(result.design_patent.design_risk_score)}`}>
                      {result.design_patent.design_risk_score}
                    </div>
                    <div className="text-xs text-slate-400">外观风险分</div>
                  </div>
                </div>
              </div>
              {!result.design_patent.search_executed && (
                <div className="mt-4 p-3 rounded-lg bg-amber-50 border border-amber-200 text-sm text-amber-700 flex items-start gap-2">
                  <AlertTriangle size={16} className="mt-0.5 shrink-0" />
                  <span>真实外观专利检索未完成，当前只能作为待确认线索，不能作为放行依据。</span>
                </div>
              )}
              <div className="mt-4 grid grid-cols-1 md:grid-cols-3 gap-3">
                <div className="p-3 bg-slate-50 rounded-lg">
                  <p className="text-xs text-slate-400 mb-1">图片证据</p>
                  <p className="text-sm font-medium text-slate-700">
                    {result.design_patent.image_evidence?.provided ? (result.design_patent.image_evidence.source === "upload" ? "已上传图片" : "图片 URL") : "未提供"}
                  </p>
                </div>
                <div className="p-3 bg-slate-50 rounded-lg">
                  <p className="text-xs text-slate-400 mb-1">LOC 候选</p>
                  <p className="text-sm font-medium text-slate-700">
                    {(result.design_patent.locarno_candidates || []).slice(0, 2).map(x => x.class_no).join("、") || "—"}
                  </p>
                </div>
                <div className="p-3 bg-slate-50 rounded-lg">
                  <p className="text-xs text-slate-400 mb-1">候选命中</p>
                  <p className="text-sm font-medium text-slate-700">
                    {result.design_patent.matches?.length || 0} 个设计/外观候选
                  </p>
                </div>
                <div className="p-3 bg-slate-50 rounded-lg md:col-span-3">
                  <p className="text-xs text-slate-400 mb-1">已检查真实数据源</p>
                  <p className="text-sm font-medium text-slate-700">
                    {(result.design_patent.sources_checked || []).join("、") || "未完成官方检索"}
                  </p>
                </div>
              </div>
            </div>
          )}

          {result.prelaunch_checklist && (
            <div className="bg-white rounded-xl border border-slate-200 p-6">
              <div className="flex flex-col md:flex-row md:items-start md:justify-between gap-4">
                <div>
                  <h3 className="font-semibold text-slate-900 flex items-center gap-2">
                    <ClipboardCheck size={18} className="text-primary" />上架前检查清单
                  </h3>
                  <p className="text-sm text-slate-500 mt-1">{result.prelaunch_checklist.summary}</p>
                </div>
                <span className={`px-3 py-1 rounded-full text-sm font-medium border ${checklistTone(result.prelaunch_checklist.gate === "PASS" ? "PASS" : result.prelaunch_checklist.gate === "BLOCKED" ? "BLOCKED" : "NEEDS_REVIEW")}`}>
                  {result.prelaunch_checklist.label}
                </span>
              </div>
              {result.prelaunch_checklist.required_before_launch.length > 0 && (
                <div className="mt-4 flex flex-wrap gap-2">
                  {result.prelaunch_checklist.required_before_launch.slice(0, 6).map((item) => (
                    <span key={item} className="px-2.5 py-1 rounded-full bg-amber-50 text-amber-700 border border-amber-100 text-xs">
                      {item}
                    </span>
                  ))}
                </div>
              )}
            </div>
          )}

          {result.risk_package && (
            <div className="bg-white rounded-xl border border-slate-200 p-6">
              <div className="flex flex-col md:flex-row md:items-start md:justify-between gap-4">
                <div>
                  <h3 className="font-semibold text-slate-900 flex items-center gap-2">
                    <FileText size={18} className="text-primary" />风险资料包
                  </h3>
                  <p className="text-sm text-slate-500 mt-1">
                    完成 {result.risk_package.completion.passed}/{result.risk_package.completion.total} 项，
                    缺失 {result.risk_package.completion.missing} 项，需复核 {result.risk_package.completion.needs_review} 项。
                  </p>
                </div>
                <span className={`px-3 py-1 rounded-full text-sm font-medium border ${
                  result.risk_package.gate === "READY" ? checklistTone("PASS") :
                  result.risk_package.gate === "BLOCKED" ? checklistTone("BLOCKED") : checklistTone("NEEDS_REVIEW")
                }`}>
                  {result.risk_package.label}
                </span>
              </div>
              {result.risk_package.blockers.length > 0 && (
                <div className="mt-4 flex flex-wrap gap-2">
                  {result.risk_package.blockers.slice(0, 6).map((item) => (
                    <span key={item.key} className="px-2.5 py-1 rounded-full bg-orange-50 text-orange-700 border border-orange-100 text-xs">
                      {item.title}
                    </span>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Tabs */}
          <div className="flex gap-1 bg-white rounded-xl border border-slate-200 p-1">
            {[
              { key: "overview", label: "概览", icon: <Info size={14} /> },
              { key: "checklist", label: "上架清单", icon: <ClipboardCheck size={14} /> },
              { key: "package", label: "资料包", icon: <FileText size={14} /> },
              { key: "dimensions", label: "维度详情", icon: <Shield size={14} /> },
              { key: "design", label: "外观专利", icon: <ImageIcon size={14} /> },
              { key: "ai", label: "AI 分析", icon: <Brain size={14} /> },
              { key: "compliance", label: "合规清单", icon: <Scale size={14} /> },
              { key: "tariff", label: "关税分析", icon: <Globe size={14} /> },
            ].map(tab => (
              <button
                key={tab.key}
                onClick={() => setActiveTab(tab.key)}
                className={`flex-1 py-2.5 rounded-lg text-sm font-medium flex items-center justify-center gap-1.5 transition ${
                  activeTab === tab.key ? "bg-primary text-white" : "text-slate-500 hover:bg-slate-50"
                }`}
              >
                {tab.icon}{tab.label}
              </button>
            ))}
          </div>

          {/* Tab: Overview */}
          {activeTab === "overview" && (
            <div className="space-y-4">
              {/* Summary */}
              <div className="bg-white rounded-xl border border-slate-200 p-6">
                <h3 className="font-semibold text-slate-900 mb-3 flex items-center gap-2">
                  <FileText size={18} className="text-primary" />风险摘要
                </h3>
                <p className="text-slate-600 leading-relaxed">{result.summary}</p>
                {result.category_context && (
                  <div className="mt-4 grid grid-cols-1 md:grid-cols-3 gap-3 text-sm">
                    <div className="p-3 bg-slate-50 rounded-lg">
                      <p className="text-xs text-slate-400 mb-1">Amazon 类目路径</p>
                      <p className="font-medium text-slate-700">{result.category_context.amazon_category_path?.join(" › ")}</p>
                    </div>
                    <div className="p-3 bg-slate-50 rounded-lg">
                      <p className="text-xs text-slate-400 mb-1">风险品类</p>
                      <p className="font-medium text-slate-700">{result.category_context.risk_category}</p>
                    </div>
                    <div className="p-3 bg-slate-50 rounded-lg">
                      <p className="text-xs text-slate-400 mb-1">匹配方式</p>
                      <p className="font-medium text-slate-700">{result.category_context.match_type}</p>
                    </div>
                  </div>
                )}
              </div>

              {/* Dimensions quick view */}
              <div className="bg-white rounded-xl border border-slate-200 p-6">
                <h3 className="font-semibold text-slate-900 mb-4">五维风险概览</h3>
                <div className="space-y-4">
                  {Object.entries(result.dimensions).map(([key, dim]) => (
                    <div key={key}>
                      <div className="flex items-center justify-between text-sm mb-1.5">
                        <span className="font-medium text-slate-700 flex items-center gap-2">
                          {dimIcons[key] || <Shield size={14} />}
                          {dim.label}
                        </span>
                        <span className={`font-bold ${dim.score > 70 ? "text-danger" : dim.score > 40 ? "text-warning" : "text-success"}`}>
                          {dim.score}/100
                        </span>
                      </div>
                      <ProgressBar value={dim.score} max={100} size="sm" />
                      <p className="text-xs text-slate-400 mt-1">{dim.detail}</p>
                    </div>
                  ))}
                </div>
              </div>

              {/* Warning Flags */}
              {result.warning_flags.length > 0 && (
                <div className="bg-white rounded-xl border border-slate-200 p-6">
                  <h3 className="font-semibold text-slate-900 mb-3 flex items-center gap-2">
                    <AlertTriangle size={18} className="text-warning" />警告标志
                  </h3>
                  <div className="flex flex-wrap gap-2">
                    {result.warning_flags.map((flag) => (
                      <span key={flag} className="px-3 py-1.5 bg-amber-50 text-amber-700 rounded-full text-sm font-medium border border-amber-200">
                        {flag}
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Tab: Prelaunch Checklist */}
          {activeTab === "checklist" && (
            result.prelaunch_checklist ? (
              <div className="space-y-4">
                <div className="bg-white rounded-xl border border-slate-200 p-6">
                  <div className="flex items-start justify-between gap-4 mb-4">
                    <div>
                      <h3 className="font-semibold text-slate-900">上架前必须完成的检查</h3>
                      <p className="text-sm text-slate-500 mt-1">{result.prelaunch_checklist.disclaimer}</p>
                    </div>
                    <Tag color={result.prelaunch_checklist.gate === "PASS" ? "success" : result.prelaunch_checklist.gate === "BLOCKED" ? "danger" : "warning"} size="sm">
                      {result.prelaunch_checklist.label}
                    </Tag>
                  </div>
                  <div className="space-y-3">
                    {result.prelaunch_checklist.items.map((item) => (
                      <div key={item.key} className="rounded-lg border border-slate-200 p-4">
                        <div className="flex items-start justify-between gap-3">
                          <div>
                            <h4 className="font-semibold text-slate-800">{item.title}</h4>
                            <p className="text-sm text-slate-500 mt-1">{item.detail}</p>
                          </div>
                          <span className={`px-2.5 py-1 rounded-full text-xs font-medium border shrink-0 ${checklistTone(item.status)}`}>
                            {checklistStatusLabels[item.status] || item.status}
                          </span>
                        </div>
                        {item.actions.length > 0 && (
                          <div className="mt-3 grid grid-cols-1 md:grid-cols-2 gap-2">
                            {item.actions.slice(0, 4).map((action, index) => (
                              <div key={`${item.key}-${index}`} className="flex items-start gap-2 text-xs text-slate-600 bg-slate-50 rounded-lg p-2">
                                <span className="w-5 h-5 rounded-full bg-white text-primary flex items-center justify-center shrink-0 border border-slate-200">{index + 1}</span>
                                <span>{action}</span>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>

                <div className="bg-white rounded-xl border border-slate-200 p-6">
                  <h3 className="font-semibold text-slate-900 mb-3">资料包</h3>
                  <div className="flex flex-wrap gap-2">
                    {result.prelaunch_checklist.documents_to_collect.map((doc) => (
                      <span key={doc} className="px-2.5 py-1 rounded-full bg-slate-50 text-slate-600 border border-slate-200 text-xs">
                        {doc}
                      </span>
                    ))}
                  </div>
                </div>
              </div>
            ) : (
              <div className="bg-white rounded-xl border border-slate-200 p-10 text-center text-slate-400">
                <ClipboardCheck size={40} className="mx-auto mb-3 text-slate-300" />
                <p>本次扫描未生成上架前检查清单。</p>
              </div>
            )
          )}

          {activeTab === "package" && (
            result.risk_package ? (
              <div className="space-y-4">
                <div className="bg-white rounded-xl border border-slate-200 p-6">
                  <div className="flex items-start justify-between gap-4 mb-4">
                    <div>
                      <h3 className="font-semibold text-slate-900">上架资料包状态</h3>
                      <p className="text-sm text-slate-500 mt-1">{result.risk_package.disclaimer}</p>
                    </div>
                    <Tag color={result.risk_package.gate === "READY" ? "success" : result.risk_package.gate === "BLOCKED" ? "danger" : "warning"} size="sm">
                      {result.risk_package.label}
                    </Tag>
                  </div>
                  <div className="grid grid-cols-2 md:grid-cols-5 gap-3 mb-5">
                    <div className="rounded-lg bg-slate-50 p-3">
                      <p className="text-xs text-slate-400">完成度</p>
                      <p className="text-xl font-bold text-slate-900">{result.risk_package.completion.pct}%</p>
                    </div>
                    <div className="rounded-lg bg-slate-50 p-3">
                      <p className="text-xs text-slate-400">通过</p>
                      <p className="text-xl font-bold text-success">{result.risk_package.completion.passed}</p>
                    </div>
                    <div className="rounded-lg bg-slate-50 p-3">
                      <p className="text-xs text-slate-400">缺失</p>
                      <p className="text-xl font-bold text-orange-600">{result.risk_package.completion.missing}</p>
                    </div>
                    <div className="rounded-lg bg-slate-50 p-3">
                      <p className="text-xs text-slate-400">复核</p>
                      <p className="text-xl font-bold text-warning">{result.risk_package.completion.needs_review}</p>
                    </div>
                    <div className="rounded-lg bg-slate-50 p-3">
                      <p className="text-xs text-slate-400">阻断</p>
                      <p className="text-xl font-bold text-danger">{result.risk_package.completion.blocked}</p>
                    </div>
                  </div>
                  <div className="space-y-3">
                    {result.risk_package.documents.map((doc) => (
                      <div key={doc.key} className="rounded-lg border border-slate-200 p-4">
                        <div className="flex items-start justify-between gap-3">
                          <div>
                            <h4 className="font-semibold text-slate-800">{doc.title}</h4>
                            <p className="text-xs text-slate-400 mt-1">
                              {doc.owner} · {doc.stage}{doc.source_detail ? ` · ${doc.source_detail}` : ""}
                            </p>
                          </div>
                          <span className={`px-2.5 py-1 rounded-full text-xs font-medium border shrink-0 ${checklistTone(doc.status)}`}>
                            {checklistStatusLabels[doc.status] || doc.status}
                          </span>
                        </div>
                        {doc.actions.length > 0 && (
                          <div className="mt-3 flex flex-wrap gap-1">
                            {doc.actions.slice(0, 3).map((action) => (
                              <span key={action} className="px-2 py-0.5 rounded bg-slate-50 text-slate-600 text-[11px] border border-slate-100">
                                {action}
                              </span>
                            ))}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            ) : (
              <div className="bg-white rounded-xl border border-slate-200 p-10 text-center text-slate-400">
                <FileText size={40} className="mx-auto mb-3 text-slate-300" />
                <p>本次扫描未生成风险资料包。</p>
              </div>
            )
          )}

          {/* Tab: Dimensions */}
          {activeTab === "dimensions" && (
            <div className="space-y-4">
              {Object.entries(result.dimensions).map(([key, dim]) => (
                <div key={key} className="bg-white rounded-xl border border-slate-200 p-6">
                  <div className="flex items-center gap-3 mb-3">
                    <div className={`w-10 h-10 rounded-lg flex items-center justify-center ${dim.score > 70 ? "bg-danger-50 text-danger" : dim.score > 40 ? "bg-warning-50 text-warning" : "bg-success-50 text-success"}`}>
                      {dimIcons[key] || <Shield size={20} />}
                    </div>
                    <div>
                      <h3 className="font-semibold text-slate-900">{dim.label}</h3>
                      <p className="text-xs text-slate-400">{dimDescriptions[key] || "风险评估"}</p>
                    </div>
                    <div className="ml-auto text-right">
                      <span className={`text-2xl font-bold ${dim.score > 70 ? "text-danger" : dim.score > 40 ? "text-warning" : "text-success"}`}>
                        {dim.score}
                      </span>
                      <span className="text-xs text-slate-400">/100</span>
                    </div>
                  </div>
                  <ProgressBar value={dim.score} max={100} />
                  <p className="text-sm text-slate-600 mt-3">{dim.detail}</p>
                </div>
              ))}
            </div>
          )}

          {/* Tab: Design Patent */}
          {activeTab === "design" && (
            result.design_patent ? (
              <div className="space-y-4">
                <div className="bg-white rounded-xl border border-slate-200 p-6">
                  <div className="flex items-start justify-between gap-4 mb-4">
                    <div>
                      <h3 className="font-semibold text-slate-900 flex items-center gap-2">
                        <ImageIcon size={18} className="text-primary" />外观特征与 LOC 候选
                      </h3>
                      <p className="text-xs text-slate-500 mt-1">{result.design_patent.disclaimer}</p>
                    </div>
                    <Tag color={result.design_patent.search_executed ? "success" : "warning"} size="sm">
                      {result.design_patent.search_executed ? "已执行 USPTO 检索" : "待确认"}
                    </Tag>
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div className="p-4 bg-slate-50 rounded-lg">
                      <p className="text-sm font-semibold text-slate-800 mb-2">视觉特征</p>
                      <div className="flex flex-wrap gap-2">
                        {(result.design_patent.visual_features || []).map((item, i) => (
                          <span key={i} className="px-2 py-1 rounded bg-white border border-slate-200 text-xs text-slate-600">{item}</span>
                        ))}
                      </div>
                    </div>
                    <div className="p-4 bg-slate-50 rounded-lg">
                      <p className="text-sm font-semibold text-slate-800 mb-2">LOC 候选分类</p>
                      <div className="space-y-2">
                        {(result.design_patent.locarno_candidates || []).map((item, i) => (
                          <div key={i} className="text-xs text-slate-600">
                            <span className="font-semibold text-slate-800">{item.class_no || "LOC"}</span>
                            {item.label ? ` · ${item.label}` : ""}
                            {item.reason ? <div className="text-slate-400 mt-0.5">{item.reason}</div> : null}
                          </div>
                        ))}
                      </div>
                    </div>
                  </div>
                </div>

                <div className="bg-white rounded-xl border border-slate-200 p-6">
                  <h3 className="font-semibold text-slate-900 mb-3">检索词与原因码</h3>
                  <div className="flex flex-wrap gap-2 mb-4">
                    {(result.design_patent.search_queries || []).map((q, i) => (
                      <span key={i} className="px-2.5 py-1 rounded-full bg-blue-50 text-blue-700 border border-blue-100 text-xs">{q}</span>
                    ))}
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {(result.design_patent.reason_codes || []).map((code) => (
                      <span key={code} className="px-2.5 py-1 rounded-full bg-amber-50 text-amber-700 border border-amber-100 text-xs">{code}</span>
                    ))}
                  </div>
                </div>

                <div className="bg-white rounded-xl border border-slate-200 p-6">
                  <h3 className="font-semibold text-slate-900 mb-3">数据源与人工复核入口</h3>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3 mb-4">
                    <div className="p-3 bg-slate-50 rounded-lg">
                      <p className="text-xs text-slate-400 mb-1">USPTO 状态</p>
                      <p className="text-sm font-medium text-slate-700">{result.design_patent.source_status?.uspto || "unknown"}</p>
                      {result.design_patent.source_status?.uspto_api_mode && (
                        <p className="text-xs text-slate-400 mt-1">{result.design_patent.source_status.uspto_api_mode}</p>
                      )}
                    </div>
                    <div className="p-3 bg-slate-50 rounded-lg">
                      <p className="text-xs text-slate-400 mb-1">辅助源状态</p>
                      <div className="text-xs text-slate-600 space-y-1">
                        <p>Google: {result.design_patent.source_status?.google_patents || "manual_link_only"}</p>
                        <p>EUIPO: {result.design_patent.source_status?.euipo || "manual_link_only"}</p>
                        <p>WIPO: {result.design_patent.source_status?.wipo || "manual_link_only"}</p>
                      </div>
                    </div>
                  </div>
                  {result.design_patent.source_status?.errors?.length > 0 && (
                    <div className="mb-4 p-3 rounded-lg bg-amber-50 border border-amber-200">
                      <p className="text-xs font-semibold text-amber-700 mb-1">数据源提示</p>
                      <div className="flex flex-wrap gap-1.5">
                        {result.design_patent.source_status.errors.map((err: string) => (
                          <span key={err} className="px-2 py-0.5 rounded bg-white border border-amber-100 text-[11px] text-amber-700">{err}</span>
                        ))}
                      </div>
                    </div>
                  )}
                  <div className="space-y-2">
                    {(result.design_patent.manual_review_links || []).map((link) => (
                      <a
                        key={`${link.source}-${link.url}`}
                        href={link.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="block p-3 rounded-lg border border-slate-200 hover:border-primary/30 hover:bg-primary-50/20 transition"
                      >
                        <div className="text-sm font-medium text-slate-800">{link.source}</div>
                        <div className="text-xs text-slate-500 mt-1">{link.purpose}</div>
                      </a>
                    ))}
                  </div>
                </div>

                <div className="bg-white rounded-xl border border-slate-200 p-6">
                  <h3 className="font-semibold text-slate-900 mb-4">设计/外观专利候选</h3>
                  {result.design_patent.matches?.length ? (
                    <div className="space-y-3">
                      {result.design_patent.matches.map((match, i) => (
                        <div key={`${match.patent_number || i}`} className="p-4 bg-slate-50 rounded-lg border border-slate-100">
                          <div className="flex items-start justify-between gap-3">
                            <div>
                              <p className="font-medium text-slate-800">{match.title || match.patent_number || "未命名候选"}</p>
                              <p className="text-xs text-slate-500 mt-1">
                                {match.patent_number || "无专利号"}{match.assignee ? ` · ${match.assignee}` : ""}{match.source ? ` · ${match.source}` : ""}
                              </p>
                              {match.source_url && (
                                <a href={match.source_url} target="_blank" rel="noopener noreferrer" className="text-xs text-primary hover:underline mt-1 inline-block">
                                  查看专利记录
                                </a>
                              )}
                            </div>
                            <div className="text-right shrink-0">
                              <p className={`text-lg font-bold ${riskScoreTone(match.risk_score)}`}>{match.risk_score}</p>
                              <p className="text-xs text-slate-400">相关度 {Math.round(match.relevance * 100)}%</p>
                            </div>
                          </div>
                          {match.matched_terms && match.matched_terms.length > 0 && (
                            <div className="mt-3 flex flex-wrap gap-1">
                              {match.matched_terms.map((term) => (
                                <span key={term} className="px-1.5 py-0.5 rounded bg-white border border-slate-200 text-[11px] text-slate-500">{term}</span>
                              ))}
                            </div>
                          )}
                          {match.recommendation && <p className="text-xs text-slate-600 mt-3">{match.recommendation}</p>}
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="text-center py-8 text-slate-400">
                      <FileText size={36} className="mx-auto mb-2 text-slate-300" />
                      <p>暂无外观专利候选。若未执行真实检索，不能作为放行依据。</p>
                    </div>
                  )}
                </div>

                <div className="bg-white rounded-xl border border-slate-200 p-6">
                  <h3 className="font-semibold text-slate-900 mb-3">下一步动作</h3>
                  <div className="space-y-2">
                    {(result.design_patent.next_actions || []).map((item, i) => (
                      <div key={i} className="flex items-start gap-2 text-sm text-slate-600">
                        <span className="w-5 h-5 rounded-full bg-primary/10 text-primary flex items-center justify-center text-xs shrink-0 mt-0.5">{i + 1}</span>
                        <span>{item}</span>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            ) : (
              <div className="bg-white rounded-xl border border-slate-200 p-10 text-center text-slate-400">
                <ImageIcon size={40} className="mx-auto mb-3 text-slate-300" />
                <p>本次扫描未启用外观专利粗筛。</p>
              </div>
            )
          )}

          {/* Tab: AI */}
          {activeTab === "ai" && (
            <div className="space-y-4">
              <div className="bg-white rounded-xl border border-slate-200 p-6">
                <div className="flex items-start justify-between gap-3 mb-4">
                  <h3 className="font-semibold text-slate-900 flex items-center gap-2">
                    <Brain size={18} className="text-primary" />AI 风险分析
                  </h3>
                  <Tag color={result.ai_meta?.source === "ai" ? "success" : "warning"} size="sm">
                    置信度 {Math.round((result.ai_meta?.confidence ?? 0) * 100)}%
                  </Tag>
                </div>
                <p className="text-sm text-slate-700 leading-relaxed mb-4">{result.ai_analysis?.headline}</p>
                {result.ai_analysis?.confidence_warning && (
                  <div className="mb-4 p-3 rounded-lg bg-amber-50 border border-amber-200 text-xs text-amber-700">
                    {result.ai_analysis.confidence_warning}
                  </div>
                )}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  {[
                    ["关键风险", result.ai_analysis?.risk_notes],
                    ["合规关注", result.ai_analysis?.compliance_focus],
                    ["平台政策", result.ai_analysis?.platform_notes],
                    ["下一步动作", result.ai_analysis?.next_actions],
                  ].map(([title, items]) => (
                    <div key={title as string} className="p-4 bg-slate-50 rounded-lg">
                      <p className="text-sm font-semibold text-slate-800 mb-2">{title as string}</p>
                      <div className="space-y-1.5">
                        {((items as string[]) || []).map((item, i) => (
                          <div key={i} className="text-xs text-slate-600 flex items-start gap-2">
                            <span className="text-primary mt-0.5">•</span><span>{item}</span>
                          </div>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          {/* Tab: Compliance */}
          {activeTab === "compliance" && (
            <div className="bg-white rounded-xl border border-slate-200 p-6">
              <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2">
                <Scale size={18} className="text-warning" />合规认证清单
              </h3>
              {result.missing_certs.length > 0 ? (
                <div className="space-y-3">
                  {result.missing_certs.map((cert: any, i: number) => (
                    <div key={i} className="flex items-center justify-between p-4 bg-slate-50 rounded-lg">
                      <div className="flex items-center gap-3">
                        <XCircle size={20} className="text-danger" />
                        <div>
                          <p className="font-medium text-slate-800">{cert.name}</p>
                          <p className="text-xs text-slate-500">{cert.authority} · 预估 {cert.days} 天</p>
                        </div>
                      </div>
                      <div className="text-right">
                        <p className="font-bold text-danger">${cert.cost_usd}</p>
                        <p className="text-xs text-slate-400">预估费用</p>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="text-center py-8 text-slate-400">
                  <CheckCircle size={48} className="mx-auto mb-3 text-success" />
                  <p>未检测到缺失认证</p>
                </div>
              )}
            </div>
          )}

          {/* Tab: Tariff */}
          {activeTab === "tariff" && result.tariff_info && (
            <div className="space-y-4">
              <div className="bg-white rounded-xl border border-slate-200 p-6">
                <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2">
                  <Globe size={18} className="text-primary" />关税详情 — {market} 市场
                </h3>
                <div className="grid grid-cols-3 gap-4 text-center">
                  <div className="p-4 bg-slate-50 rounded-xl">
                    <div className="text-3xl font-bold text-slate-900">{(result.tariff_info.base_tariff * 100).toFixed(1)}%</div>
                    <div className="text-xs text-slate-500 mt-1">基础关税</div>
                    <div className="text-xs text-slate-400 mt-0.5">MFN Rate</div>
                  </div>
                  <div className="p-4 bg-warning-50 rounded-xl">
                    <div className="text-3xl font-bold text-warning">{(result.tariff_info.tariff_301 * 100).toFixed(1)}%</div>
                    <div className="text-xs text-slate-500 mt-1">301 附加关税</div>
                    <div className="text-xs text-slate-400 mt-0.5">Section 301</div>
                  </div>
                  <div className="p-4 bg-danger-50 rounded-xl">
                    <div className="text-3xl font-bold text-danger">{(result.tariff_info.total_tariff * 100).toFixed(1)}%</div>
                    <div className="text-xs text-slate-500 mt-1">综合关税</div>
                    <div className="text-xs text-slate-400 mt-0.5">实际税率</div>
                  </div>
                </div>
              </div>

              <div className="bg-white rounded-xl border border-slate-200 p-6">
                <h3 className="font-semibold text-slate-900 mb-3">关税影响分析</h3>
                <div className="text-sm text-slate-600 space-y-2">
                  <p>· 基础关税为 WTO 最惠国税率，适用于大多数商品</p>
                  <p>· 301 条款附加关税当前覆盖约 3000 亿美元中国商品</p>
                  <p>· 实际综合税率 = 基础关税 + 301附加关税</p>
                  <p className="text-warning">· 建议在供应链估价中纳入关税成本，可显著影响利润率</p>
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
