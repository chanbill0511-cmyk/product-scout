"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  TrendingUp, Shield, AlertTriangle, Activity, ArrowUp, ArrowDown, Minus,
  Search, Bot, Calculator, Compass, Star, Target, Eye, Zap,
} from "lucide-react";
import Tag from "@/components/ui/Tag";
import LoadingState from "@/components/ui/LoadingState";
import DataSourceBadge from "@/components/ui/DataSourceBadge";

interface DashboardStats {
  total_scans: number;
  total_products_library: number;
  avg_risk_score: number;
  high_risk_count: number;
  trending_categories: { name: string; count: number; trend: string }[];
  recent_activity: { action: string; product: string; time: string; risk?: string; source?: string; model?: string }[];
  risk_distribution: { LOW: number; MEDIUM: number; HIGH: number; BLOCKED: number };
  weekly_trends: { day: string; scans: number; alerts: number }[];
  top_alerts: { keyword: string; growth: number; level: string }[];
}

export default function DashboardPage() {
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [dataSource, setDataSource] = useState<{ source: string; timestamp: string | null }>({ source: "mock", timestamp: null });

  useEffect(() => {
    fetch("/api/v1/dashboard/overview")
      .then(r => r.json())
      .then(d => { if (d.success) { setStats(d.data); setDataSource({ source: d.source || "mock", timestamp: d.data_timestamp || null }); } })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <LoadingState text="加载仪表盘..." />;
  if (!stats) return <div className="text-center py-12 text-slate-400">加载失败</div>;

  const trendIcon = (t: string) =>
    t === "up" ? <ArrowUp size={12} className="text-green-500" /> :
    t === "down" ? <ArrowDown size={12} className="text-red-500" /> :
    <Minus size={12} className="text-amber-500" />;

  const totalRisk = stats.risk_distribution.LOW + stats.risk_distribution.MEDIUM + stats.risk_distribution.HIGH + stats.risk_distribution.BLOCKED;

  return (
    <div className="max-w-6xl mx-auto">
      <div className="flex items-center justify-between mb-3">
        <div>
          <h2 className="text-3xl font-bold text-slate-900">仪表盘</h2>
          <p className="text-slate-500">ProductScout 选品运营全景概览</p>
        </div>
        <DataSourceBadge source={dataSource.source as "real" | "ai" | "mock"} timestamp={dataSource.timestamp} />
      </div>

      {/* Quick Actions */}
      <div className="mb-8">
        <h3 className="text-sm font-semibold text-slate-500 mb-3 flex items-center gap-2"><Zap size={14} />快捷入口</h3>
        <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-7 gap-3">
          {[
            { icon: Search, label: "市场探索", href: "/", color: "bg-primary-50 text-primary" },
            { icon: Bot, label: "AI 顾问", href: "/advisor", color: "bg-ai/10 text-ai" },
            { icon: Calculator, label: "利润计算", href: "/profit-calc", color: "bg-green-50 text-green-600" },
            { icon: Compass, label: "机会发现", href: "/niche-finder", color: "bg-purple-50 text-purple-600" },
            { icon: Target, label: "关键词", href: "/keyword-research", color: "bg-orange-50 text-orange-600" },
            { icon: Eye, label: "关注列表", href: "/watchlist", color: "bg-amber-50 text-amber-600" },
            { icon: Star, label: "选品库", href: "/library", color: "bg-rose-50 text-rose-600" },
          ].map(({ icon: Icon, label, href, color }) => (
            <Link key={href} href={href} className="flex items-center gap-3 p-3.5 bg-white rounded-xl border border-slate-200 hover:shadow-md hover:border-primary/30 transition group">
              <div className={`p-2 rounded-lg ${color} group-hover:scale-110 transition`}><Icon size={18} /></div>
              <span className="text-sm font-medium text-slate-700">{label}</span>
            </Link>
          ))}
        </div>
      </div>

      {/* Stat Cards */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-8">
        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <div className="flex items-center gap-2 mb-2"><Activity size={18} className="text-primary" /><span className="text-xs text-slate-400">总扫描次数</span></div>
          <p className="text-2xl font-bold text-slate-900">{stats.total_scans}</p>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <div className="flex items-center gap-2 mb-2"><Star size={18} className="text-amber-500" /><span className="text-xs text-slate-400">选品库产品</span></div>
          <p className="text-2xl font-bold text-slate-900">{stats.total_products_library}</p>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <div className="flex items-center gap-2 mb-2"><Shield size={18} className="text-green-500" /><span className="text-xs text-slate-400">平均风险</span></div>
          <p className="text-2xl font-bold text-green-600">{stats.avg_risk_score}</p>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <div className="flex items-center gap-2 mb-2"><AlertTriangle size={18} className="text-danger" /><span className="text-xs text-slate-400">高风险</span></div>
          <p className="text-2xl font-bold text-danger">{stats.high_risk_count}</p>
        </div>
      </div>

      {/* Main Content Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 mb-8">
        {/* Weekly Trends */}
        <div className="bg-white rounded-xl border border-slate-200 p-5">
          <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2"><TrendingUp size={18} className="text-primary" />本周趋势</h3>
          <div className="flex items-end gap-2" style={{ height: 160 }}>
            {stats.weekly_trends.map((d, i) => {
              const maxS = Math.max(...stats.weekly_trends.map(x => x.scans), 1);
              const h = (d.scans / maxS) * 140;
              return (
                <div key={i} className="flex flex-col items-center flex-1">
                  <span className="text-xs text-slate-700 font-medium mb-1">{d.scans}</span>
                  <div className="w-full max-w-[28px] rounded-t-md bg-primary/70 transition hover:bg-primary" style={{ height: `${Math.max(h, 4)}px` }} />
                  <span className="text-xs text-slate-400 mt-1">{d.day}</span>
                </div>
              );
            })}
          </div>
        </div>

        {/* Risk Distribution */}
        <div className="bg-white rounded-xl border border-slate-200 p-5">
          <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2"><Shield size={18} className="text-primary" />风险分布</h3>
          <div className="space-y-3">
            {[{ label: "低风险", key: "LOW", color: "bg-success" }, { label: "中风险", key: "MEDIUM", color: "bg-warning" }, { label: "高风险", key: "HIGH", color: "bg-danger" }, { label: "阻断", key: "BLOCKED", color: "bg-slate-800" }].map(({ label, key, color }) => {
              const val = stats.risk_distribution[key as keyof typeof stats.risk_distribution];
              const pct = totalRisk > 0 ? (val / totalRisk * 100) : 0;
              return (
                <div key={key}>
                  <div className="flex justify-between text-sm mb-1"><span className="text-slate-600">{label}</span><span className="font-semibold text-slate-800">{val}</span></div>
                  <div className="h-2 bg-slate-100 rounded-full overflow-hidden"><div className={`h-full rounded-full ${color} transition-all`} style={{ width: `${pct}%` }} /></div>
                </div>
              );
            })}
          </div>
        </div>

        {/* Top Alerts */}
        <div className="bg-white rounded-xl border border-slate-200 p-5">
          <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2"><AlertTriangle size={18} className="text-primary" />趋势预警</h3>
          <div className="space-y-3">
            {stats.top_alerts.map((a, i) => (
              <div key={i} className="flex items-center justify-between p-2.5 bg-slate-50 rounded-lg">
                <span className="text-sm font-medium text-slate-700">{a.keyword}</span>
                <div className="flex items-center gap-2">
                  <span className="text-xs text-slate-500">+{(a.growth * 100).toFixed(0)}%</span>
                  <Tag color={a.level === "RED" ? "danger" : a.level === "ORANGE" ? "warning" : "slate"} size="sm">{a.level}</Tag>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Trending Categories + Recent Activity */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white rounded-xl border border-slate-200 p-5">
          <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2"><TrendingUp size={18} className="text-primary" />热门品类</h3>
          <div className="space-y-3">
            {stats.trending_categories.map((cat, i) => (
              <div key={i} className="flex items-center justify-between p-2.5 bg-slate-50 rounded-lg">
                <div className="flex items-center gap-2">
                  <span className="text-sm font-medium text-slate-700">{cat.name}</span>
                  <span className="text-xs text-slate-400 flex items-center gap-0.5">{trendIcon(cat.trend)}</span>
                </div>
                <span className="text-sm font-semibold text-slate-800">{cat.count}</span>
              </div>
            ))}
          </div>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-5">
          <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2"><Activity size={18} className="text-primary" />最近动态</h3>
          <div className="space-y-3 max-h-[260px] overflow-auto">
            {stats.recent_activity.map((act, i) => (
              <div key={i} className="flex items-center justify-between p-2.5 bg-slate-50 rounded-lg">
                <div className="flex items-center gap-2 min-w-0">
                  <span className="text-xs text-slate-500 shrink-0">{act.action}</span>
                  <span className="text-sm text-slate-700 truncate font-medium">{act.product}</span>
                </div>
                <span className="text-xs text-slate-400 shrink-0 ml-2">{act.time}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}