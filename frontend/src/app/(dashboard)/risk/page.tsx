"use client";

import React, { useState } from "react";
import { Shield, AlertTriangle, CheckCircle, XCircle, Loader2, FileText, Scale, Globe, Truck, Gavel, Info } from "lucide-react";
import ProgressBar from "@/components/ui/ProgressBar";
import Tag from "@/components/ui/Tag";
import DataSourceBadge from "@/components/ui/DataSourceBadge";

interface RiskResult {
  risk_score: number;
  risk_level: string;
  is_blocked: boolean;
  dimensions: Record<string, { score: number; label: string; detail: string }>;
  warning_flags: string[];
  summary: string;
  patent_matches?: any[];
  missing_certs: any[];
  tariff_info: any;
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
  LOW: "低风险 — 可放心选品",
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
};

const dimDescriptions: Record<string, string> = {
  patent: "专利风险评估 — 扫描USPTO数据库，识别外观、实用新型专利冲突",
  trademark: "商标风险评估 — 检测商标冲突、品牌相似度及侵权可能性",
  compliance: "合规风险评估 — 检查FCC/CE/FDA等强制认证要求",
  platform: "平台风险评估 — 分析亚马逊政策、类目限制、账号安全",
  supply_chain: "供应链风险评估 — 关税、供应商稳定性、物流成本",
};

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
        }),
      });
      const data = await res.json();
      setResult(data.data);
      setDataSource({ source: data.source || "mock", timestamp: data.data_timestamp || null });
    } finally {
      setLoading(false);
    }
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
        {result && <DataSourceBadge source={dataSource.source as "real" | "mock"} timestamp={dataSource.timestamp} />}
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
            <select
              value={category}
              onChange={(e) => setCategory(e.target.value)}
              className="w-full px-4 py-2.5 rounded-lg border border-slate-200 bg-white focus:outline-none focus:ring-2 focus:ring-primary/20"
            >
              {["electronics", "kitchen", "toys", "beauty", "sports", "home", "office", "baby", "pet_supplies", "clothing"].map((c) => (
                <option key={c} value={c}>{c}</option>
              ))}
            </select>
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
            </select>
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

          {/* Tabs */}
          <div className="flex gap-1 bg-white rounded-xl border border-slate-200 p-1">
            {[
              { key: "overview", label: "概览", icon: <Info size={14} /> },
              { key: "dimensions", label: "维度详情", icon: <Shield size={14} /> },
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