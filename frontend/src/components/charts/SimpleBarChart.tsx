"use client";

import React from "react";

interface SimpleBarChartProps {
  data: { label: string; value: number; color?: string }[];
  height?: number;
  showValues?: boolean;
}

const defaultColors = ["#2563EB", "#7C3AED", "#059669", "#D97706", "#DC2626", "#64748B"];

export default function SimpleBarChart({ data, height = 200, showValues = true }: SimpleBarChartProps) {
  const maxVal = Math.max(...data.map(d => d.value), 1);
  const barWidth = Math.max(20, Math.min(60, (800 / data.length) - 10));

  return (
    <div className="flex items-end gap-2" style={{ height }}>
      {data.map((item, i) => {
        const h = (item.value / maxVal) * height;
        return (
          <div key={i} className="flex flex-col items-center flex-1 min-w-0">
            {showValues && (
              <span className="text-xs font-medium text-slate-700 mb-1">{item.value}</span>
            )}
            <div
              className="w-full rounded-t-md transition-all duration-500"
              style={{
                height: `${Math.max(h, 4)}px`,
                backgroundColor: item.color || defaultColors[i % defaultColors.length],
                maxWidth: barWidth,
              }}
            />
            <span className="text-xs text-slate-500 mt-1 truncate w-full text-center">{item.label}</span>
          </div>
        );
      })}
    </div>
  );
}