"use client";

import React, { useState, useEffect } from "react";
import { Download, FileSpreadsheet, FileJson, Loader2, CheckCircle, Filter, ChevronDown } from "lucide-react";
import Tag from "@/components/ui/Tag";
import LoadingState from "@/components/ui/LoadingState";
import DataSourceBadge from "@/components/ui/DataSourceBadge";

interface ExportProduct {
  asin: string;
  title: string;
  brand: string;
  category: string;
  price: number;
  rating: number;
  review_count: number;
  bsr_rank: number;
  score: {
    composite_score: number;
    market_score: number;
    competition_score: number;
    profit_score: number;
    trend_score: number;
    barrier_score: number;
    grade: string;
  };
  risk: {
    risk_score: number;
    risk_level: string;
  };
  supply: {
    profit_margin: number;
    net_profit: number;
  };
}

const CATEGORIES = [
  "all", "kitchen", "home", "electronics", "sports", "pet_supplies", "baby", "office",
];

const CATEGORY_LABELS: Record<string, string> = {
  all: "全部品类",
  kitchen: "厨房用品",
  home: "家居装饰",
  electronics: "电子产品",
  sports: "运动户外",
  pet_supplies: "宠物用品",
  baby: "母婴用品",
  office: "办公用品",
};

export default function ExportPage() {
  const [category, setCategory] = useState("all");
  const [products, setProducts] = useState<ExportProduct[]>([]);
  const [loading, setLoading] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [exportFormat, setExportFormat] = useState<"csv" | "excel" | "json">("csv");
  const [showFormatPicker, setShowFormatPicker] = useState(false);
  const [exportDone, setExportDone] = useState(false);
  const [dataSource, setDataSource] = useState<{ source: string; timestamp: string | null }>({ source: "mock", timestamp: null });

  useEffect(() => {
    loadData();
  }, [category]);

  const loadData = async () => {
    setLoading(true);
    try {
      const res = await fetch(`/api/v1/export/json?category=${category}`);
      const data = await res.json();
      if (data.success && data.data.products) {
        setProducts(data.data.products);
        setDataSource({ source: data.source || "mock", timestamp: data.data_timestamp || null });
      }
    } catch {} finally {
      setLoading(false);
    }
  };

  const toggleSelect = (asin: string) => {
    const next = new Set(selectedIds);
    if (next.has(asin)) next.delete(asin);
    else next.add(asin);
    setSelectedIds(next);
  };

  const toggleSelectAll = () => {
    if (selectedIds.size === products.length) {
      setSelectedIds(new Set());
    } else {
      setSelectedIds(new Set(products.map(p => p.asin)));
    }
  };

  const handleExport = async () => {
    const exportItems = selectedIds.size > 0
      ? products.filter(p => selectedIds.has(p.asin))
      : products;

    if (exportItems.length === 0) return;

    setExporting(true);
    setExportDone(false);

    if (exportFormat === "csv") {
      exportCSV(exportItems);
    } else if (exportFormat === "excel") {
      exportCSV(exportItems, true);
    } else {
      exportJSON(exportItems);
    }

    setTimeout(() => {
      setExporting(false);
      setExportDone(true);
      setTimeout(() => setExportDone(false), 3000);
    }, 500);
  };

  const exportCSV = (items: ExportProduct[], asExcel = false) => {
    const headers = [
      "ASIN", "产品名称", "品牌", "品类", "售价(USD)", "评分", "评价数", "BSR",
      "综合评分", "市场机会", "竞争格局", "利润空间", "趋势增长", "进入壁垒",
      "风险评分", "风险等级", "利润率", "净利润",
    ];

    const rows = items.map(p => [
      p.asin, `"${p.title}"`, p.brand, p.category, p.price,
      p.rating, p.review_count, p.bsr_rank,
      p.score.composite_score, p.score.market_score,
      p.score.competition_score, p.score.profit_score,
      p.score.trend_score, p.score.barrier_score,
      p.risk.risk_score, p.risk.risk_level,
      `${(p.supply.profit_margin * 100).toFixed(1)}%`,
      p.supply.net_profit,
    ]);

    const bom = "\uFEFF";
    const csv = bom + headers.join(",") + "\n" + rows.map(r => r.join(",")).join("\n");
    const ext = asExcel ? ".csv" : ".csv";
    const mime = asExcel
      ? "application/vnd.ms-excel"
      : "text/csv;charset=utf-8";

    downloadBlob(csv, mime, `productscout_export_${category}${ext}`);
  };

  const exportJSON = (items: ExportProduct[]) => {
    const json = JSON.stringify({
      export_date: new Date().toISOString(),
      category,
      total: items.length,
      products: items,
    }, null, 2);

    downloadBlob(json, "application/json", `productscout_export_${category}.json`);
  };

  const downloadBlob = (content: string, mime: string, filename: string) => {
    const blob = new Blob([content], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  const riskLevelLabels: Record<string, string> = {
    LOW: "低", MEDIUM: "中", HIGH: "高", BLOCKED: "阻断",
  };
  const riskLevelColors: Record<string, string> = {
    LOW: "success", MEDIUM: "warning", HIGH: "orange", BLOCKED: "danger",
  };

  const gradeColors: Record<string, string> = {
    A: "bg-success-50 text-success",
    B: "bg-primary-50 text-primary",
    C: "bg-warning-50 text-warning",
    D: "bg-danger-50 text-danger",
  };

  const formatLabels: Record<string, string> = {
    csv: "CSV 文件",
    excel: "Excel 兼容 CSV",
    json: "JSON 文件",
  };

  return (
    <div className="max-w-6xl mx-auto">
      <div className="flex items-center justify-between mb-6">
        <div>
          <h2 className="text-3xl font-bold text-slate-900 mb-3">数据导出</h2>
          <p className="text-slate-500">批量导出产品数据，支持 CSV、Excel、JSON 格式</p>
        </div>
        <DataSourceBadge source={dataSource.source as "real" | "mock"} timestamp={dataSource.timestamp} />
      </div>

      {/* Controls */}
      <div className="bg-white rounded-xl border border-slate-200 p-4 mb-6">
        <div className="flex flex-wrap items-center gap-4">
          {/* Category filter */}
          <div className="flex items-center gap-2">
            <Filter size={16} className="text-slate-400" />
            <span className="text-sm text-slate-500">品类:</span>
            <div className="flex flex-wrap gap-1">
              {CATEGORIES.map(cat => (
                <button
                  key={cat}
                  onClick={() => { setCategory(cat); setSelectedIds(new Set()); }}
                  className={`px-3 py-1 text-xs rounded-full transition ${
                    category === cat
                      ? "bg-primary text-white"
                      : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                  }`}
                >
                  {CATEGORY_LABELS[cat] || cat}
                </button>
              ))}
            </div>
          </div>

          <div className="flex-1" />

          {/* Format picker */}
          <div className="relative">
            <button
              onClick={() => setShowFormatPicker(!showFormatPicker)}
              className="flex items-center gap-2 px-4 py-2 bg-white rounded-xl border border-slate-200 hover:border-primary/30 transition text-sm"
            >
              <FileSpreadsheet size={16} className="text-primary" />
              <span className="font-medium text-slate-700">{formatLabels[exportFormat]}</span>
              <ChevronDown size={14} className="text-slate-400" />
            </button>
            {showFormatPicker && (
              <div className="absolute right-0 top-full mt-2 w-48 bg-white rounded-xl border border-slate-200 shadow-lg z-50 overflow-hidden">
                {(["csv", "excel", "json"] as const).map(fmt => (
                  <button
                    key={fmt}
                    onClick={() => { setExportFormat(fmt); setShowFormatPicker(false); }}
                    className={`w-full px-4 py-2.5 text-left text-sm hover:bg-slate-50 transition ${
                      exportFormat === fmt ? "bg-primary-50 text-primary font-medium" : "text-slate-700"
                    }`}
                  >
                    {formatLabels[fmt]}
                  </button>
                ))}
              </div>
            )}
          </div>

          {/* Export button */}
          <button
            onClick={handleExport}
            disabled={exporting || products.length === 0}
            className="px-5 py-2 bg-primary text-white rounded-xl font-medium hover:bg-primary-700 disabled:opacity-50 transition flex items-center gap-2"
          >
            {exporting ? (
              <Loader2 size={18} className="animate-spin" />
            ) : exportDone ? (
              <CheckCircle size={18} />
            ) : (
              <Download size={18} />
            )}
            {exportDone ? "已导出" : `导出 (${selectedIds.size > 0 ? selectedIds.size : products.length})`}
          </button>
        </div>
      </div>

      {/* Export Done Toast */}
      {exportDone && (
        <div className="mb-4 p-3 bg-success-50 text-success rounded-lg text-sm flex items-center gap-2 border border-success/20">
          <CheckCircle size={16} />
          数据已导出成功！请检查浏览器下载。
        </div>
      )}

      {/* Stats */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-6">
        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <p className="text-xs text-slate-400">总产品数</p>
          <p className="text-2xl font-bold text-slate-900">{products.length}</p>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <p className="text-xs text-slate-400">已选择</p>
          <p className="text-2xl font-bold text-primary">{selectedIds.size}</p>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <p className="text-xs text-slate-400">平均评分</p>
          <p className="text-2xl font-bold text-slate-900">
            {products.length > 0
              ? Math.round(products.reduce((s, p) => s + p.score.composite_score, 0) / products.length)
              : 0}
          </p>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <p className="text-xs text-slate-400">高风险产品</p>
          <p className="text-2xl font-bold text-danger">
            {products.filter(p => p.risk.risk_level === "HIGH" || p.risk.risk_level === "BLOCKED").length}
          </p>
        </div>
      </div>

      {/* Product Table */}
      {loading ? (
        <LoadingState text="加载数据..." />
      ) : products.length === 0 ? (
        <div className="text-center py-12 text-slate-400">
          <FileSpreadsheet size={48} className="mx-auto mb-4 opacity-30" />
          <p>该品类暂无数据</p>
        </div>
      ) : (
        <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead className="bg-slate-50 border-b border-slate-200">
                <tr>
                  <th className="px-4 py-3 text-left">
                    <input
                      type="checkbox"
                      checked={selectedIds.size === products.length}
                      onChange={toggleSelectAll}
                      className="w-4 h-4 rounded border-slate-300 text-primary focus:ring-primary"
                    />
                  </th>
                  <th className="text-left px-4 py-3 text-sm font-medium text-slate-500">产品</th>
                  <th className="text-left px-4 py-3 text-sm font-medium text-slate-500">品类</th>
                  <th className="text-right px-4 py-3 text-sm font-medium text-slate-500">售价</th>
                  <th className="text-center px-4 py-3 text-sm font-medium text-slate-500">综合评分</th>
                  <th className="text-center px-4 py-3 text-sm font-medium text-slate-500">等级</th>
                  <th className="text-center px-4 py-3 text-sm font-medium text-slate-500">风险</th>
                  <th className="text-right px-4 py-3 text-sm font-medium text-slate-500">利润率</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {products.map((product) => (
                  <tr
                    key={product.asin}
                    className={`hover:bg-slate-50 transition ${
                      selectedIds.has(product.asin) ? "bg-primary-50/50" : ""
                    }`}
                  >
                    <td className="px-4 py-3">
                      <input
                        type="checkbox"
                        checked={selectedIds.has(product.asin)}
                        onChange={() => toggleSelect(product.asin)}
                        className="w-4 h-4 rounded border-slate-300 text-primary focus:ring-primary"
                      />
                    </td>
                    <td className="px-4 py-3">
                      <div>
                        <span className="font-medium text-slate-800 text-sm line-clamp-1">{product.title}</span>
                        <span className="text-xs text-slate-400 block">{product.brand}</span>
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <Tag size="sm">{product.category}</Tag>
                    </td>
                    <td className="px-4 py-3 text-right font-semibold text-sm">${product.price}</td>
                    <td className="px-4 py-3 text-center">
                      <span className="text-sm font-bold text-slate-900">{product.score.composite_score}</span>
                    </td>
                    <td className="px-4 py-3 text-center">
                      <span className={`inline-flex items-center justify-center w-8 h-8 rounded-full text-xs font-bold ${gradeColors[product.score.grade] || "bg-slate-100 text-slate-600"}`}>
                        {product.score.grade}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-center">
                      <Tag color={riskLevelColors[product.risk.risk_level] as any} size="sm">
                        {riskLevelLabels[product.risk.risk_level] || product.risk.risk_level}
                      </Tag>
                    </td>
                    <td className="px-4 py-3 text-right text-sm font-medium text-success">
                      {(product.supply.profit_margin * 100).toFixed(1)}%
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}