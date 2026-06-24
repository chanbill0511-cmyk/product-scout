"use client";

import React from "react";

interface ProgressBarProps {
  value: number;
  max?: number;
  label?: string;
  detail?: string;
  color?: string;
  size?: "sm" | "md";
}

export default function ProgressBar({ value, max = 100, label, detail, color, size = "md" }: ProgressBarProps) {
  const pct = Math.min(100, Math.max(0, (value / max) * 100));
  const barColor = color || (pct > 70 ? "bg-danger" : pct > 40 ? "bg-warning" : "bg-success");

  return (
    <div>
      {(label || detail) && (
        <div className="flex justify-between text-sm mb-1">
          <span className="font-medium text-slate-700">{label}</span>
          <span className="text-slate-500">{value}/{max}</span>
        </div>
      )}
      <div className={`${size === "sm" ? "h-1.5" : "h-2.5"} bg-slate-100 rounded-full overflow-hidden`}>
        <div className={`h-full rounded-full transition-all duration-500 ${barColor}`} style={{ width: `${pct}%` }} />
      </div>
      {detail && <p className="text-xs text-slate-400 mt-1">{detail}</p>}
    </div>
  );
}