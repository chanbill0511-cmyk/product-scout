"use client";

import React from "react";

interface StatCardProps {
  title: string;
  value: string | number;
  subtitle?: string;
  icon?: React.ReactNode;
  trend?: "up" | "down" | "stable";
  trendValue?: string;
  color?: "primary" | "success" | "warning" | "danger" | "ai";
}

const colorMap = {
  primary: "bg-primary-50 text-primary border-primary/20",
  success: "bg-success-50 text-success border-success/20",
  warning: "bg-warning-50 text-warning border-warning/20",
  danger: "bg-danger-50 text-danger border-danger/20",
  ai: "bg-ai-50 text-ai border-ai/20",
};

export default function StatCard({ title, value, subtitle, icon, trend, trendValue, color = "primary" }: StatCardProps) {
  return (
    <div className="bg-white rounded-xl border border-slate-200 p-5">
      <div className="flex items-center justify-between mb-3">
        <span className="text-sm text-slate-500">{title}</span>
        {icon && <span className={colorMap[color]}>{icon}</span>}
      </div>
      <div className="text-2xl font-bold text-slate-900">{value}</div>
      {(subtitle || trend) && (
        <div className="flex items-center gap-2 mt-1">
          {trend && (
            <span className={`text-xs font-medium ${
              trend === "up" ? "text-success" : trend === "down" ? "text-danger" : "text-slate-400"
            }`}>
              {trend === "up" ? "↑" : trend === "down" ? "↓" : "→"} {trendValue || ""}
            </span>
          )}
          {subtitle && <span className="text-xs text-slate-400">{subtitle}</span>}
        </div>
      )}
    </div>
  );
}