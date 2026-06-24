"use client";

import React from "react";

interface RiskBadgeProps {
  level: string;
  score?: number;
  size?: "sm" | "md" | "lg";
}

const config: Record<string, { bg: string; text: string; border: string; label: string }> = {
  LOW: { bg: "bg-success-50", text: "text-success", border: "border-success/20", label: "低风险" },
  MEDIUM: { bg: "bg-warning-50", text: "text-warning", border: "border-warning/20", label: "中等风险" },
  HIGH: { bg: "bg-orange-50", text: "text-orange-600", border: "border-orange-200", label: "高风险" },
  BLOCKED: { bg: "bg-danger-50", text: "text-danger", border: "border-danger/20", label: "阻断" },
};

export default function RiskBadge({ level, score, size = "md" }: RiskBadgeProps) {
  const c = config[level] || config.LOW;
  const sizeClass = size === "sm" ? "px-2 py-0.5 text-xs" : size === "lg" ? "px-4 py-1.5 text-base" : "px-3 py-1 text-sm";

  return (
    <span className={`inline-flex items-center gap-1.5 ${sizeClass} rounded-full font-medium border ${c.bg} ${c.text} ${c.border}`}>
      {score !== undefined && <span className="font-bold">{score}</span>}
      {c.label}
    </span>
  );
}