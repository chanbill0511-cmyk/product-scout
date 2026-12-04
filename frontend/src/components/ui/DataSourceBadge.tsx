"use client";

import React from "react";
import { Database, FlaskConical, Brain, Clock, Calculator, CircleHelp } from "lucide-react";

interface DataSourceBadgeProps {
  source: "real" | "ai" | "mock" | "mixed" | "OBSERVED" | "DERIVED" | "INFERRED" | "SIMULATED" | "UNKNOWN";
  timestamp?: string | null;
  className?: string;
}

function formatTimestamp(iso: string): string {
  try {
    const d = new Date(iso);
    const now = new Date();
    const diffMs = now.getTime() - d.getTime();
    const diffMin = Math.floor(diffMs / 60000);
    const diffHr = Math.floor(diffMs / 3600000);

    if (diffMin < 1) return "刚刚";
    if (diffMin < 60) return `${diffMin} 分钟前`;
    if (diffHr < 24) return `${diffHr} 小时前`;

    const month = d.getMonth() + 1;
    const day = d.getDate();
    const hour = d.getHours().toString().padStart(2, "0");
    const minute = d.getMinutes().toString().padStart(2, "0");
    return `${month}月${day}日 ${hour}:${minute}`;
  } catch {
    return "";
  }
}

export default function DataSourceBadge({ source, timestamp, className = "" }: DataSourceBadgeProps) {
  const isReal = source === "real" || source === "OBSERVED";
  const isDerived = source === "DERIVED";
  const isAI = source === "ai" || source === "INFERRED";
  const isMixed = source === "mixed";
  const isUnknown = source === "UNKNOWN";

  return (
    <div className={`inline-flex items-center gap-1.5 ${className}`}>
      {isReal ? (
        <span className="inline-flex items-center gap-1 px-2.5 py-1 bg-emerald-50 text-emerald-600 border border-emerald/20 rounded-full text-xs font-medium">
          <Database size={12} />
          <span>真实数据</span>
        </span>
      ) : isDerived ? (
        <span className="inline-flex items-center gap-1 px-2.5 py-1 bg-blue-50 text-blue-600 border border-blue/20 rounded-full text-xs font-medium">
          <Calculator size={12} />
          <span>公式派生</span>
        </span>
      ) : isAI ? (
        <span className="inline-flex items-center gap-1 px-2.5 py-1 bg-purple-50 text-purple-600 border border-purple/20 rounded-full text-xs font-medium">
          <Brain size={12} />
          <span>推断数据</span>
        </span>
      ) : isMixed ? (
        <span className="inline-flex items-center gap-1 px-2.5 py-1 bg-blue-50 text-blue-600 border border-blue/20 rounded-full text-xs font-medium">
          <Database size={12} />
          <span>部分真实</span>
        </span>
      ) : isUnknown ? (
        <span className="inline-flex items-center gap-1 px-2.5 py-1 bg-slate-50 text-slate-500 border border-slate-200 rounded-full text-xs font-medium">
          <CircleHelp size={12} />
          <span>待补充</span>
        </span>
      ) : (
        <span className="inline-flex items-center gap-1 px-2.5 py-1 bg-amber-50 text-amber-600 border border-amber/20 rounded-full text-xs font-medium">
          <FlaskConical size={12} />
          <span>模拟数据 · 不评分</span>
        </span>
      )}
      {timestamp && (
        <span className="inline-flex items-center gap-1 text-xs text-slate-400">
          <Clock size={11} />
          <span>{formatTimestamp(timestamp)}</span>
        </span>
      )}
    </div>
  );
}
