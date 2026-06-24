"use client";

import React, { useState, useEffect } from "react";
import { TrendingUp, TrendingDown, AlertTriangle, Flame, Loader2, Search, BarChart3, Activity, Calendar, Filter } from "lucide-react";
import StatCard from "@/components/ui/StatCard";
import Tag from "@/components/ui/Tag";
import SimpleBarChart from "@/components/charts/SimpleBarChart";
import LoadingState from "@/components/ui/LoadingState";
import DataSourceBadge from "@/components/ui/DataSourceBadge";

interface TrendDataPoint {
  date: string;
  value: number;
}

interface HotKeyword {
  keyword: string;
  current_value: number;
  trend_slope: number;
  trend_direction: string;
  is_seasonal: boolean;
}

interface Alert {
  keyword: string;
  alert_level: string;
  growth_rate: number;
  current_value: number;
  consecutive_days: number;
  is_seasonal: boolean;
}

export default function TrendsPage() {
  const [hotKeywords, setHotKeywords] = useState<HotKeyword[]>([]);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [selectedKeyword, setSelectedKeyword] = useState<string>("");
  const [trendData, setTrendData] = useState<TrendDataPoint[]>([]);
  const [loading, setLoading] = useState(true);
  const [trendLoading, setTrendLoading] = useState(false);
  const [customKeyword, setCustomKeyword] = useState("");
  const [trendDays, setTrendDays] = useState(30);
  const [activeTab, setActiveTab] = useState<"hot" | "alerts" | "search">("hot");
  const [dataSource, setDataSource] = useState<{ source: string; timestamp: string | null }>({ source: "mock", timestamp: null });

  useEffect(() => {
    fetchHotKeywords();
    fetchAlerts();
  }, []);

  const fetchHotKeywords = async () => {
    try {
      const res = await fetch("/api/v1/trends/hot?limit=15");
      const data = await res.json();
      if (data.success) setHotKeywords(data.data);
    } catch {} finally {
      setLoading(false);
    }
  };

  const fetchAlerts = async () => {
    try {
      const res = await fetch("/api/v1/trends/alerts");
      const data = await res.json();
      if (data.success) setAlerts(data.data);
    } catch {}
  };

  const fetchTrendData = async (keyword: string, days: number = 30) => {
    setTrendLoading(true);
    setSelectedKeyword(keyword);
    try {
      const res = await fetch(`/api/v1/trends/data?keyword=${encodeURIComponent(keyword)}&days=${days}`);
      const data = await res.json();
      if (data.success) { setTrendData(data.data); setDataSource({ source: data.source || "mock", timestamp: data.data_timestamp || null }); }
    } catch {} finally {
      setTrendLoading(false);
    }
  };

  const handleCustomSearch = () => {
    if (!customKeyword.trim()) return;
    fetchTrendData(customKeyword, trendDays);
    setActiveTab("search");
  };

  const upKeywords = hotKeywords.filter(k => k.trend_direction === "up");
  const downKeywords = hotKeywords.filter(k => k.trend_direction === "down");
  const seasonalKeywords = hotKeywords.filter(k => k.is_seasonal);

  if (loading) return <LoadingState text="加载趋势数据..." />;

  return (
    <div className="max-w-6xl mx-auto">
      <div className="flex items-center justify-between mb-3">
        <div>
          <h2 className="text-3xl font-bold text-slate-900">趋势预警</h2>
          <p className="text-slate-500">实时追踪关键词热度变化，提前发现上升品类，抢占市场先机</p>
        </div>
        <DataSourceBadge source={dataSource.source as "real" | "ai" | "mock"} timestamp={dataSource.timestamp} />
      </div>

      {/* Stats */}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-4 mb-8">
        <StatCard title="热门关键词" value={hotKeywords.length} subtitle="过去30天" icon={<Flame size={20} />} color="warning" />
        <StatCard title="趋势预警" value={alerts.length} subtitle="需要关注" icon={<AlertTriangle size={20} />} color="danger" />
        <StatCard title="上升趋势" value={upKeywords.length} subtitle="正向增长" icon={<TrendingUp size={20} />} color="success" />
        <StatCard title="下降趋势" value={downKeywords.length} subtitle="需要警惕" icon={<TrendingDown size={20} />} color="danger" />
        <StatCard title="季节性" value={seasonalKeywords.length} subtitle="周期性波动" icon={<Calendar size={20} />} color="ai" />
      </div>

      {/* Custom Search */}
      <div className="bg-white rounded-xl border border-slate-200 p-4 mb-6">
        <div className="flex gap-3">
          <div className="flex-1 relative">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" size={18} />
            <input
              type="text"
              value={customKeyword}
              onChange={e => setCustomKeyword(e.target.value)}
              onKeyDown={e => e.key === "Enter" && handleCustomSearch()}
              placeholder="搜索任意关键词趋势，如 yoga mat、phone case..."
              className="w-full pl-10 pr-4 py-2.5 rounded-lg border border-slate-200 focus:outline-none focus:ring-2 focus:ring-primary/20"
            />
          </div>
          <select
            value={trendDays}
            onChange={e => setTrendDays(+e.target.value)}
            className="px-3 py-2.5 rounded-lg border border-slate-200 bg-white text-sm"
          >
            <option value={7}>7天</option>
            <option value={30}>30天</option>
            <option value={60}>60天</option>
            <option value={90}>90天</option>
          </select>
          <button
            onClick={handleCustomSearch}
            disabled={!customKeyword.trim()}
            className="px-4 py-2.5 bg-primary text-white rounded-lg font-medium hover:bg-primary-700 disabled:opacity-50 transition flex items-center gap-2"
          >
            <Search size={18} />搜索
          </button>
        </div>
      </div>

      {/* Alerts */}
      {alerts.length > 0 && (
        <div className="bg-white rounded-xl border border-slate-200 p-6 mb-8">
          <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2">
            <AlertTriangle size={18} className="text-danger" />
            趋势预警 ({alerts.length})
          </h3>
          <div className="space-y-3">
            {alerts.map((alert, i) => (
              <div key={i} className="flex items-center justify-between p-3 bg-slate-50 rounded-lg hover:bg-slate-100 transition">
                <div className="flex items-center gap-3">
                  <Tag color={alert.alert_level === "RED" ? "danger" : "warning"}>
                    {alert.alert_level === "RED" ? "红色预警" : "橙色预警"}
                  </Tag>
                  <span className="font-medium text-slate-800">{alert.keyword}</span>
                  <span className="text-sm text-slate-500">连续 {alert.consecutive_days} 天上升</span>
                  {alert.is_seasonal && <Tag size="sm" color="warning">季节性</Tag>}
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-sm text-slate-500">当前热度: {alert.current_value}</span>
                  <span className={`text-sm font-semibold ${alert.alert_level === "RED" ? "text-danger" : "text-warning"}`}>
                    +{(alert.growth_rate * 100).toFixed(1)}%
                  </span>
                  <button
                    onClick={() => { fetchTrendData(alert.keyword); setActiveTab("search"); }}
                    className="text-xs text-primary hover:underline"
                  >
                    查看趋势
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Main Content */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Hot Keywords List */}
        <div className="lg:col-span-1">
          <div className="bg-white rounded-xl border border-slate-200 p-6">
            <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2">
              <Flame size={18} className="text-warning" />热门关键词排行
            </h3>
            <div className="space-y-2 max-h-[500px] overflow-auto">
              {hotKeywords.map((kw, i) => (
                <div
                  key={i}
                  className={`flex items-center justify-between p-3 rounded-lg cursor-pointer transition hover:bg-slate-50 ${selectedKeyword === kw.keyword ? "bg-primary-50 border border-primary/20" : ""}`}
                  onClick={() => fetchTrendData(kw.keyword)}
                >
                  <div className="flex items-center gap-3">
                    <span className={`text-lg font-bold w-6 ${i < 3 ? "text-primary" : "text-slate-300"}`}>
                      {i + 1}
                    </span>
                    <div>
                      <span className="font-medium text-slate-800 text-sm">{kw.keyword}</span>
                      <div className="flex items-center gap-2 mt-0.5">
                        <Tag size="sm" color={kw.trend_direction === "up" ? "success" : kw.trend_direction === "down" ? "danger" : "slate"}>
                          {kw.trend_direction === "up" ? "↑" : kw.trend_direction === "down" ? "↓" : "→"}
                        </Tag>
                        {kw.is_seasonal && <Tag size="sm" color="warning">季节性</Tag>}
                      </div>
                    </div>
                  </div>
                  <div className="text-right">
                    <span className="text-sm font-semibold text-slate-700">{kw.current_value.toFixed(0)}</span>
                    <div className="text-xs text-slate-400">
                      {kw.trend_slope > 0 ? "+" : ""}{kw.trend_slope.toFixed(2)}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>

        {/* Trend Chart + Detail */}
        <div className="lg:col-span-2 space-y-6">
          {/* Chart */}
          <div className="bg-white rounded-xl border border-slate-200 p-6">
            <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2">
              <BarChart3 size={18} className="text-primary" />
              {selectedKeyword ? (
                <span>趋势图: <span className="text-primary">{selectedKeyword}</span></span>
              ) : "选择关键词查看趋势"}
            </h3>
            {trendLoading ? (
              <LoadingState text="加载趋势数据..." size={20} />
            ) : trendData.length > 0 ? (
              <div>
                <SimpleBarChart
                  data={trendData.slice(-20).map(d => ({
                    label: d.date.slice(5),
                    value: d.value,
                    color: d.value > 60 ? "#2563EB" : d.value > 40 ? "#7C3AED" : "#94A3B8",
                  }))}
                  height={280}
                />
                {/* Trend stats */}
                {trendData.length >= 7 && (() => {
                  const recent = trendData.slice(-7);
                  const older = trendData.slice(-14, -7);
                  const recentAvg = recent.reduce((s, d) => s + d.value, 0) / recent.length;
                  const olderAvg = older.length > 0 ? older.reduce((s, d) => s + d.value, 0) / older.length : recentAvg;
                  const change = olderAvg > 0 ? ((recentAvg - olderAvg) / olderAvg * 100) : 0;
                  return (
                    <div className="grid grid-cols-3 gap-4 mt-4 pt-4 border-t border-slate-100">
                      <div className="text-center">
                        <div className="text-sm text-slate-500">近7天均值</div>
                        <div className="text-lg font-bold text-slate-900">{recentAvg.toFixed(1)}</div>
                      </div>
                      <div className="text-center">
                        <div className="text-sm text-slate-500">周环比变化</div>
                        <div className={`text-lg font-bold ${change > 0 ? "text-success" : change < 0 ? "text-danger" : "text-slate-500"}`}>
                          {change > 0 ? "+" : ""}{change.toFixed(1)}%
                        </div>
                      </div>
                      <div className="text-center">
                        <div className="text-sm text-slate-500">最高值</div>
                        <div className="text-lg font-bold text-slate-900">
                          {Math.max(...trendData.map(d => d.value)).toFixed(1)}
                        </div>
                      </div>
                    </div>
                  );
                })()}
              </div>
            ) : (
              <div className="flex items-center justify-center h-[280px] text-slate-400">
                <div className="text-center">
                  <Activity size={48} className="mx-auto mb-3 opacity-30" />
                  <p>点击左侧关键词或搜索查看趋势图</p>
                  <p className="text-sm mt-1">数据来源：Google Trends</p>
                </div>
              </div>
            )}
          </div>

          {/* Trend insights */}
          {selectedKeyword && !trendLoading && trendData.length > 0 && (
            <div className="bg-white rounded-xl border border-slate-200 p-6">
              <h3 className="font-semibold text-slate-900 mb-3">趋势分析建议</h3>
              <div className="text-sm text-slate-600 space-y-2">
                {(() => {
                  const recent = trendData.slice(-7);
                  const avgValue = recent.reduce((s, d) => s + d.value, 0) / recent.length;
                  const trend = recent.length >= 2 ? recent[recent.length - 1].value - recent[0].value : 0;
                  
                  const tips = [];
                  if (avgValue > 70) {
                    tips.push("当前热度极高，市场竞争可能激烈，建议关注细分差异化机会");
                  } else if (avgValue > 40) {
                    tips.push("热度处于中上水平，是较好的入场时机，建议尽快推进选品决策");
                  } else {
                    tips.push("热度较低，可能是蓝海市场或小众品类，建议评估市场规模后再决定");
                  }
                  
                  if (trend > 5) {
                    tips.push("近7天趋势显著上升，可能处于爆发期，建议重点关注");
                  } else if (trend > 0) {
                    tips.push("趋势稳步上升，增长态势良好");
                  } else if (trend < -5) {
                    tips.push("趋势明显下降，可能处于衰退期，建议谨慎选品");
                  }

                  const allValues = trendData.map(d => d.value);
                  const maxVal = Math.max(...allValues);
                  const minVal = Math.min(...allValues);
                  if (maxVal - minVal > 40) {
                    tips.push("波动较大，可能存在季节性因素或短期事件驱动，建议拉长观察周期");
                  }
                  
                  return tips.map((tip, i) => (
                    <p key={i} className="flex items-start gap-2">
                      <span className="text-primary mt-0.5">•</span>
                      {tip}
                    </p>
                  ));
                })()}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}