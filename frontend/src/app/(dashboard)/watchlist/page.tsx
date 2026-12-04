"use client";

import React, { useState, useEffect, useCallback } from "react";
import { Star, Eye, Trash2, Plus, Filter, Tag as TagIcon, Pause, Play, Archive, ExternalLink, Loader2, Activity, TrendingUp, TrendingDown, Minus } from "lucide-react";
import Tag from "@/components/ui/Tag";
import LoadingState, { EmptyState } from "@/components/ui/LoadingState";
import DataSourceBadge from "@/components/ui/DataSourceBadge";
import AmazonCategorySelect from "@/components/ui/AmazonCategorySelect";
import { apiFetch } from "@/lib/api";

interface WatchlistItem {
  id: string;
  asin: string;
  title: string;
  brand: string;
  category: string;
  price: number;
  rating: number;
  review_count: number;
  bsr_rank: number;
  tags: string[];
  notes: string;
  status: "tracking" | "paused" | "archived";
  created_at?: string;
  updated_at?: string | null;
  monitoring?: WatchlistMonitoring;
}

interface WatchlistMonitoring {
  status: "missing" | "present";
  summary: string;
  alert_level: "NONE" | "MEDIUM" | "HIGH";
  alert_reasons?: string[];
  opportunity_signal?: {
    direction: "UNKNOWN" | "BASELINE" | "IMPROVING" | "WORSENING" | "STABLE";
    score_delta?: number;
    summary: string;
    reason_codes: string[];
    next_actions: string[];
  };
  created_at?: string;
  metrics?: Record<string, number>;
  changes?: Record<string, { delta: number | null; delta_pct: number | null; delta_label: string }>;
}

interface MonitorSummary {
  tracking_total: number;
  snapshotted: number;
  alerts: number;
  high_alerts: number;
}

interface MonitorRunResult {
  processed: number;
  alerts: number;
  high_alerts: number;
  improving: number;
  worsening: number;
}

type StatusFilter = "all" | "tracking" | "paused" | "archived";

const statusLabels: Record<StatusFilter, string> = {
  all: "全部",
  tracking: "追踪中",
  paused: "已暂停",
  archived: "已归档",
};

const statusColors: Record<string, "success" | "warning" | "slate"> = {
  tracking: "success",
  paused: "warning",
  archived: "slate",
};

const statusText: Record<string, string> = {
  tracking: "追踪中",
  paused: "已暂停",
  archived: "已归档",
};

function TrendingSignalIcon({ direction }: { direction?: string }) {
  if (direction === "IMPROVING") return <TrendingUp size={14} className="text-success" />;
  if (direction === "WORSENING") return <TrendingDown size={14} className="text-danger" />;
  return <Minus size={14} className="text-slate-400" />;
}

export default function WatchlistPage() {
  const [items, setItems] = useState<WatchlistItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [showModal, setShowModal] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [snapshotLoadingId, setSnapshotLoadingId] = useState<string | null>(null);
  const [monitorRunning, setMonitorRunning] = useState(false);
  const [monitorRunResult, setMonitorRunResult] = useState<MonitorRunResult | null>(null);
  const [monitorSummary, setMonitorSummary] = useState<MonitorSummary | null>(null);
  const [dataSource, setDataSource] = useState<{ source: string; timestamp: string | null }>({ source: "real", timestamp: null });

  // Form state
  const [form, setForm] = useState({
    asin: "",
    title: "",
    brand: "",
    category: "",
    price: "",
    rating: "",
    review_count: "",
    bsr_rank: "",
    notes: "",
    tags: "",
  });

  const fetchWatchlist = useCallback(async () => {
    try {
      const [listRes, summaryRes] = await Promise.all([
        apiFetch("/api/v1/watchlist"),
        apiFetch("/api/v1/watchlist/monitor/summary"),
      ]);
      const data = await listRes.json();
      if (data.success) {
        setItems(data.data.items || []);
        setDataSource({ source: data.source || "real", timestamp: data.data_timestamp || null });
      }
      const summaryData = await summaryRes.json();
      if (summaryData.success) {
        setMonitorSummary(summaryData.data);
      }
    } catch (err) {
      console.error("Failed to fetch watchlist:", err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchWatchlist();
  }, [fetchWatchlist]);

  const filteredItems = statusFilter === "all"
    ? items
    : items.filter((item) => item.status === statusFilter);

  const handleDelete = async (itemId: string) => {
    try {
      const res = await apiFetch(`/api/v1/watchlist/${itemId}`, { method: "DELETE" });
      const data = await res.json();
      if (data.success) {
        setItems((prev) => prev.filter((item) => item.id !== itemId));
      }
    } catch (err) {
      console.error("Failed to delete watchlist item:", err);
    }
  };

  const handleToggleStatus = async (itemId: string, newStatus: string) => {
    try {
      await apiFetch(`/api/v1/watchlist/${itemId}/status`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: newStatus }),
      });
      setItems((prev) => prev.map((item) => item.id === itemId ? { ...item, status: newStatus as WatchlistItem["status"] } : item));
    } catch {}
  };

  const handleSnapshot = async (itemId: string) => {
    setSnapshotLoadingId(itemId);
    try {
      const res = await apiFetch(`/api/v1/watchlist/${itemId}/snapshot`, { method: "POST" });
      const data = await res.json();
      if (data.success) {
        await fetchWatchlist();
      }
    } catch (err) {
      console.error("Failed to create watchlist snapshot:", err);
    } finally {
      setSnapshotLoadingId(null);
    }
  };

  const handleRunMonitor = async () => {
    setMonitorRunning(true);
    setMonitorRunResult(null);
    try {
      const res = await apiFetch("/api/v1/watchlist/monitor/run", { method: "POST" });
      const data = await res.json();
      if (data.success) {
        setMonitorRunResult(data.data);
        await fetchWatchlist();
      }
    } catch (err) {
      console.error("Failed to run watchlist monitor:", err);
    } finally {
      setMonitorRunning(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      const res = await apiFetch("/api/v1/watchlist/add", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          asin: form.asin.trim(),
          title: form.title.trim(),
          brand: form.brand.trim(),
          category: form.category.trim(),
          price: form.price ? parseFloat(form.price) : undefined,
          rating: form.rating ? parseFloat(form.rating) : undefined,
          review_count: form.review_count ? parseInt(form.review_count) : undefined,
          bsr_rank: form.bsr_rank ? parseInt(form.bsr_rank) : undefined,
          notes: form.notes.trim(),
          tags: form.tags
            ? form.tags.split(",").map((t) => t.trim()).filter(Boolean)
            : [],
        }),
      });
      const data = await res.json();
      if (data.success) {
        setShowModal(false);
        setForm({ asin: "", title: "", brand: "", category: "", price: "", rating: "", review_count: "", bsr_rank: "", notes: "", tags: "" });
        fetchWatchlist();
      }
    } catch (err) {
      console.error("Failed to add watchlist item:", err);
    } finally {
      setSubmitting(false);
    }
  };

  const counts = {
    all: items.length,
    tracking: items.filter((i) => i.status === "tracking").length,
    paused: items.filter((i) => i.status === "paused").length,
    archived: items.filter((i) => i.status === "archived").length,
  };

  const alertTagColor = (level?: string): "success" | "warning" | "danger" | "slate" => {
    if (level === "HIGH") return "danger";
    if (level === "MEDIUM") return "warning";
    if (level === "NONE") return "success";
    return "slate";
  };

  const opportunityTone = (direction?: string): "success" | "warning" | "danger" | "slate" => {
    if (direction === "IMPROVING") return "success";
    if (direction === "WORSENING") return "danger";
    if (direction === "BASELINE" || direction === "STABLE") return "warning";
    return "slate";
  };

  const opportunityLabel = (direction?: string) => {
    if (direction === "IMPROVING") return "机会变好";
    if (direction === "WORSENING") return "机会变差";
    if (direction === "BASELINE") return "已建基线";
    if (direction === "STABLE") return "继续观察";
    return "待记录";
  };

  if (loading) {
    return (
      <div className="max-w-6xl mx-auto">
        <h2 className="text-3xl font-bold text-slate-900 mb-3">关注列表</h2>
        <LoadingState text="加载关注列表..." />
      </div>
    );
  }

  return (
    <div className="max-w-6xl mx-auto">
      {/* Header */}
      <div className="flex items-center justify-between mb-8">
        <div>
          <h2 className="text-3xl font-bold text-slate-900">关注列表</h2>
          <p className="text-slate-500 text-sm">管理您关注的产品，追踪竞品动态</p>
        </div>
        <div className="flex items-center gap-3">
          <DataSourceBadge source={dataSource.source as "real" | "ai" | "mock"} timestamp={dataSource.timestamp} />
          <button
            onClick={handleRunMonitor}
            disabled={monitorRunning || counts.tracking === 0}
            className="flex items-center gap-2 px-4 py-2.5 border border-slate-200 text-slate-700 rounded-lg hover:border-primary/40 hover:text-primary transition font-medium text-sm disabled:opacity-50"
          >
            {monitorRunning ? <Loader2 size={18} className="animate-spin" /> : <Activity size={18} />}
            监控全部
          </button>
          <button
            onClick={() => setShowModal(true)}
            className="flex items-center gap-2 px-4 py-2.5 bg-primary text-white rounded-lg hover:bg-primary-600 transition font-medium text-sm"
          >
            <Plus size={18} />
            添加产品
          </button>
        </div>
      </div>

      {/* Status Filter Tabs */}
      <div className="flex items-center gap-1 mb-8">
        <Filter size={16} className="text-slate-400 mr-1" />
        {(["all", "tracking", "paused", "archived"] as StatusFilter[]).map((key) => (
          <button
            key={key}
            onClick={() => setStatusFilter(key)}
            className={`px-3 py-1.5 text-sm rounded-lg transition font-medium ${
              statusFilter === key
                ? "bg-primary text-white"
                : "text-slate-500 hover:bg-slate-100"
            }`}
          >
            {statusLabels[key]}
            <span className={`ml-1.5 text-xs ${
              statusFilter === key ? "text-white/70" : "text-slate-400"
            }`}>
              {counts[key]}
            </span>
          </button>
        ))}
      </div>

      {monitorSummary && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-8">
          <div className="bg-white rounded-xl border border-slate-200 p-4">
            <p className="text-xs text-slate-500 mb-1">追踪产品</p>
            <p className="text-xl font-bold text-slate-900">{monitorSummary.tracking_total}</p>
          </div>
          <div className="bg-white rounded-xl border border-slate-200 p-4">
            <p className="text-xs text-slate-500 mb-1">已记录快照</p>
            <p className="text-xl font-bold text-slate-900">{monitorSummary.snapshotted}</p>
          </div>
          <div className="bg-white rounded-xl border border-slate-200 p-4">
            <p className="text-xs text-slate-500 mb-1">变化提醒</p>
            <p className="text-xl font-bold text-amber-600">{monitorSummary.alerts}</p>
          </div>
          <div className="bg-white rounded-xl border border-slate-200 p-4">
            <p className="text-xs text-slate-500 mb-1">高优先级</p>
            <p className="text-xl font-bold text-red-600">{monitorSummary.high_alerts}</p>
          </div>
        </div>
      )}

      {monitorRunResult && (
        <div className="mb-6 rounded-xl border border-primary/20 bg-primary-50 p-4">
          <div className="flex items-center gap-2 text-sm font-medium text-primary mb-2">
            <Activity size={16} />
            本次监控完成
          </div>
          <div className="grid grid-cols-2 md:grid-cols-5 gap-2 text-xs">
            <span className="rounded bg-white/80 px-3 py-2">处理 {monitorRunResult.processed}</span>
            <span className="rounded bg-white/80 px-3 py-2">提醒 {monitorRunResult.alerts}</span>
            <span className="rounded bg-white/80 px-3 py-2">高优先 {monitorRunResult.high_alerts}</span>
            <span className="rounded bg-white/80 px-3 py-2">变好 {monitorRunResult.improving}</span>
            <span className="rounded bg-white/80 px-3 py-2">变差 {monitorRunResult.worsening}</span>
          </div>
        </div>
      )}

      {/* Empty State */}
      {filteredItems.length === 0 ? (
        <EmptyState
          icon={Eye}
          text={items.length === 0 ? "暂无关注产品，点击上方按钮添加第一个产品" : "当前筛选条件下没有产品"}
        />
      ) : (
        /* Product Cards Grid */
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {filteredItems.map((item) => (
            <div
              key={item.id}
              className="bg-white rounded-xl border border-slate-200 p-5 hover:shadow-md hover:border-primary/30 transition-all group"
            >
              {/* Header: ASIN + Status */}
              <div className="flex items-center justify-between mb-3">
                <a href={`https://www.amazon.com/dp/${item.asin}`} target="_blank" rel="noopener noreferrer" className="text-xs text-primary font-mono hover:underline flex items-center gap-1">
                  {item.asin} <ExternalLink size={10} />
                </a>
                <Tag color={statusColors[item.status]} size="sm">
                  {statusText[item.status]}
                </Tag>
              </div>

              {/* Title */}
              <h3 className="font-semibold text-slate-900 mb-2 line-clamp-2 group-hover:text-primary transition-colors">
                {item.title}
              </h3>

              {/* Brand + Category */}
              <div className="flex items-center gap-2 text-sm text-slate-500 mb-3">
                <span className="px-2 py-0.5 bg-slate-100 rounded text-xs">{item.category}</span>
                <span>{item.brand}</span>
              </div>

              {/* Price + Rating */}
              <div className="flex items-center justify-between mb-3">
                <span className="text-xl font-bold text-primary">
                  {item.price != null ? `$${item.price}` : "-"}
                </span>
                <div className="flex items-center gap-1 text-amber-500">
                  <Star size={16} fill="currentColor" />
                  <span className="text-sm font-medium">{item.rating ?? "-"}</span>
                  <span className="text-xs text-slate-400">
                    ({item.review_count ?? 0})
                  </span>
                </div>
              </div>

              {/* BSR */}
              <div className="mb-3">
                <span className="text-xs text-slate-400">
                  BSR #{item.bsr_rank != null ? item.bsr_rank.toLocaleString() : "-"}
                </span>
              </div>

              <div className="mb-3 p-3 bg-slate-50 rounded-lg">
                <div className="flex items-center justify-between gap-2 mb-2">
                  <div className="flex items-center gap-1.5 text-xs font-medium text-slate-600">
                    <Activity size={14} />
                    监控快照
                  </div>
                  <Tag color={alertTagColor(item.monitoring?.alert_level)} size="sm">
                    {item.monitoring?.status === "present" ? item.monitoring.alert_level : "未记录"}
                  </Tag>
                </div>
                <p className="text-xs text-slate-500 leading-relaxed">
                  {item.monitoring?.summary || "尚未记录监控快照"}
                </p>
                {item.monitoring?.alert_reasons && item.monitoring.alert_reasons.length > 0 && (
                  <div className="flex flex-wrap gap-1 mt-2">
                    {item.monitoring.alert_reasons.map((reason) => (
                      <span key={reason} className="text-[11px] px-1.5 py-0.5 rounded bg-white text-slate-500 border border-slate-200">
                        {reason}
                      </span>
                    ))}
                  </div>
                )}
              </div>

              <div className="mb-3 p-3 rounded-lg border border-slate-200 bg-white">
                <div className="flex items-center justify-between gap-2 mb-2">
                  <div className="flex items-center gap-1.5 text-xs font-medium text-slate-600">
                    <TrendingSignalIcon direction={item.monitoring?.opportunity_signal?.direction} />
                    机会变化
                  </div>
                  <Tag color={opportunityTone(item.monitoring?.opportunity_signal?.direction)} size="sm">
                    {opportunityLabel(item.monitoring?.opportunity_signal?.direction)}
                  </Tag>
                </div>
                <p className="text-xs text-slate-500 leading-relaxed">
                  {item.monitoring?.opportunity_signal?.summary || "记录至少两次快照后判断机会变化"}
                </p>
                {item.monitoring?.opportunity_signal?.next_actions?.[0] && (
                  <p className="text-[11px] text-primary mt-2">
                    下一步：{item.monitoring.opportunity_signal.next_actions[0]}
                  </p>
                )}
              </div>

              {/* Notes */}
              {item.notes && (
                <div className="mb-3 p-2 bg-slate-50 rounded-lg text-xs text-slate-500 line-clamp-2">
                  {item.notes}
                </div>
              )}

              {/* Tags */}
              <div className="mb-3 flex items-center gap-1.5 flex-wrap">
                {item.tags && item.tags.length > 0 ? (
                  item.tags.map((tag, idx) => (
                    <Tag key={idx} size="sm">{tag}</Tag>
                  ))
                ) : (
                  <span className="text-xs text-slate-300">-</span>
                )}
              </div>

              {/* Actions */}
              <div className="flex items-center gap-1 pt-2 border-t border-slate-100">
                <a href={`https://www.amazon.com/dp/${item.asin}`} target="_blank" rel="noopener noreferrer"
                  className="p-1.5 text-slate-400 hover:text-primary rounded-lg hover:bg-primary-50 transition" title="查看 Amazon 页面">
                  <ExternalLink size={14} />
                </a>
                {item.status === "tracking" && (
                  <button onClick={() => handleToggleStatus(item.id, "paused")}
                    className="p-1.5 text-slate-400 hover:text-amber-500 rounded-lg hover:bg-amber-50 transition" title="暂停追踪">
                    <Pause size={14} />
                  </button>
                )}
                {item.status === "paused" && (
                  <button onClick={() => handleToggleStatus(item.id, "tracking")}
                    className="p-1.5 text-slate-400 hover:text-green-500 rounded-lg hover:bg-green-50 transition" title="恢复追踪">
                    <Play size={14} />
                  </button>
                )}
                {item.status === "tracking" && (
                  <button onClick={() => handleToggleStatus(item.id, "archived")}
                    className="p-1.5 text-slate-400 hover:text-slate-600 rounded-lg hover:bg-slate-100 transition" title="归档">
                    <Archive size={14} />
                  </button>
                )}
                <button
                  onClick={() => handleSnapshot(item.id)}
                  disabled={snapshotLoadingId === item.id}
                  className="p-1.5 text-slate-400 hover:text-primary rounded-lg hover:bg-primary-50 transition disabled:opacity-50"
                  title="记录监控快照"
                >
                  {snapshotLoadingId === item.id ? <Loader2 size={14} className="animate-spin" /> : <Activity size={14} />}
                </button>
                {item.status === "archived" && (
                  <button onClick={() => handleToggleStatus(item.id, "tracking")}
                    className="p-1.5 text-slate-400 hover:text-green-500 rounded-lg hover:bg-green-50 transition" title="恢复追踪">
                    <Play size={14} />
                  </button>
                )}
                <div className="flex-1" />
                <button onClick={() => handleDelete(item.id)}
                  className="p-1.5 text-slate-400 hover:text-danger rounded-lg hover:bg-danger-50 transition opacity-0 group-hover:opacity-100" title="删除">
                  <Trash2 size={14} />
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Add Modal */}
      {showModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center">
          <div className="absolute inset-0 bg-black/40" onClick={() => setShowModal(false)} />
          <div className="relative bg-white rounded-xl border border-slate-200 w-full max-w-lg mx-4 max-h-[90vh] overflow-y-auto shadow-xl">
            <div className="p-6">
              <h3 className="text-lg font-semibold text-slate-900 mb-4">添加关注产品</h3>
              <form onSubmit={handleSubmit} className="space-y-4">
                <div className="grid grid-cols-2 gap-4">
                  <div>
                    <label className="block text-sm font-medium text-slate-700 mb-1">ASIN *</label>
                    <input
                      required
                      value={form.asin}
                      onChange={(e) => setForm({ ...form, asin: e.target.value })}
                      className="w-full px-3 py-2 border border-slate-200 rounded-lg text-sm focus:outline-none focus:border-primary focus:ring-1 focus:ring-primary"
                      placeholder="B0XXXXXXX"
                    />
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-slate-700 mb-1">品牌</label>
                    <input
                      value={form.brand}
                      onChange={(e) => setForm({ ...form, brand: e.target.value })}
                      className="w-full px-3 py-2 border border-slate-200 rounded-lg text-sm focus:outline-none focus:border-primary focus:ring-1 focus:ring-primary"
                      placeholder="品牌名称"
                    />
                  </div>
                </div>

                <div>
                  <label className="block text-sm font-medium text-slate-700 mb-1">标题</label>
                  <input
                    value={form.title}
                    onChange={(e) => setForm({ ...form, title: e.target.value })}
                    className="w-full px-3 py-2 border border-slate-200 rounded-lg text-sm focus:outline-none focus:border-primary focus:ring-1 focus:ring-primary"
                    placeholder="产品标题"
                  />
                </div>

                <div className="grid grid-cols-2 gap-4">
                  <div>
                    <label className="block text-sm font-medium text-slate-700 mb-1">品类</label>
                    <AmazonCategorySelect
                      value={form.category}
                      onChange={(value) => setForm({ ...form, category: value })}
                      includeAll
                      allValue=""
                      allLabel="未分类 / Select Category"
                      className="w-full px-3 py-2 border border-slate-200 rounded-lg text-sm focus:outline-none focus:border-primary focus:ring-1 focus:ring-primary"
                    />
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-slate-700 mb-1">售价 ($)</label>
                    <input
                      type="number"
                      step="0.01"
                      value={form.price}
                      onChange={(e) => setForm({ ...form, price: e.target.value })}
                      className="w-full px-3 py-2 border border-slate-200 rounded-lg text-sm focus:outline-none focus:border-primary focus:ring-1 focus:ring-primary"
                      placeholder="19.99"
                    />
                  </div>
                </div>

                <div className="grid grid-cols-3 gap-4">
                  <div>
                    <label className="block text-sm font-medium text-slate-700 mb-1">评分</label>
                    <input
                      type="number"
                      step="0.1"
                      min="0"
                      max="5"
                      value={form.rating}
                      onChange={(e) => setForm({ ...form, rating: e.target.value })}
                      className="w-full px-3 py-2 border border-slate-200 rounded-lg text-sm focus:outline-none focus:border-primary focus:ring-1 focus:ring-primary"
                      placeholder="4.5"
                    />
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-slate-700 mb-1">评论数</label>
                    <input
                      type="number"
                      value={form.review_count}
                      onChange={(e) => setForm({ ...form, review_count: e.target.value })}
                      className="w-full px-3 py-2 border border-slate-200 rounded-lg text-sm focus:outline-none focus:border-primary focus:ring-1 focus:ring-primary"
                      placeholder="1000"
                    />
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-slate-700 mb-1">BSR</label>
                    <input
                      type="number"
                      value={form.bsr_rank}
                      onChange={(e) => setForm({ ...form, bsr_rank: e.target.value })}
                      className="w-full px-3 py-2 border border-slate-200 rounded-lg text-sm focus:outline-none focus:border-primary focus:ring-1 focus:ring-primary"
                      placeholder="500"
                    />
                  </div>
                </div>

                <div>
                  <label className="block text-sm font-medium text-slate-700 mb-1">
                    <TagIcon size={14} className="inline mr-1" />
                    标签
                  </label>
                  <input
                    value={form.tags}
                    onChange={(e) => setForm({ ...form, tags: e.target.value })}
                    className="w-full px-3 py-2 border border-slate-200 rounded-lg text-sm focus:outline-none focus:border-primary focus:ring-1 focus:ring-primary"
                    placeholder="多个标签用逗号分隔，例如: 高利润, 蓝海"
                  />
                </div>

                <div>
                  <label className="block text-sm font-medium text-slate-700 mb-1">备注</label>
                  <textarea
                    value={form.notes}
                    onChange={(e) => setForm({ ...form, notes: e.target.value })}
                    rows={3}
                    className="w-full px-3 py-2 border border-slate-200 rounded-lg text-sm focus:outline-none focus:border-primary focus:ring-1 focus:ring-primary resize-none"
                    placeholder="添加备注信息..."
                  />
                </div>

                <div className="flex items-center gap-3 pt-2">
                  <button
                    type="button"
                    onClick={() => setShowModal(false)}
                    className="flex-1 px-4 py-2.5 border border-slate-200 text-slate-600 rounded-lg hover:bg-slate-50 transition text-sm font-medium"
                  >
                    取消
                  </button>
                  <button
                    type="submit"
                    disabled={submitting || !form.asin.trim()}
                    className="flex-1 px-4 py-2.5 bg-primary text-white rounded-lg hover:bg-primary-600 transition text-sm font-medium disabled:opacity-50 disabled:cursor-not-allowed flex items-center justify-center gap-2"
                  >
                    {submitting ? (
                      <>
                        <div className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                        提交中...
                      </>
                    ) : (
                      "确认添加"
                    )}
                  </button>
                </div>
              </form>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
