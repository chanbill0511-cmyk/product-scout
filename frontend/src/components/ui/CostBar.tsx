"use client";

import React from "react";

interface CostBarProps {
  data: { label: string; value: number; color?: string }[];
  total: number;
  currency?: string;
}

const defaultColors = ["bg-primary", "bg-warning", "bg-danger", "bg-ai", "bg-slate-400", "bg-success", "bg-slate-300", "bg-slate-200"];

export default function CostBar({ data, total, currency = "$" }: CostBarProps) {
  return (
    <div className="space-y-3">
      {data.map((item, i) => {
        const pct = total > 0 ? (item.value / total) * 100 : 0;
        return (
          <div key={i}>
            <div className="flex justify-between text-sm mb-1">
              <span className="text-slate-600">{item.label}</span>
              <span className="font-medium text-slate-800">
                {currency}{item.value.toFixed(2)} <span className="text-slate-400 text-xs">({pct.toFixed(0)}%)</span>
              </span>
            </div>
            <div className="h-2 bg-slate-100 rounded-full overflow-hidden">
              <div
                className={`h-full rounded-full ${item.color || defaultColors[i % defaultColors.length]}`}
                style={{ width: `${pct}%`, minWidth: pct > 0 ? "8px" : "0" }}
              />
            </div>
          </div>
        );
      })}
    </div>
  );
}