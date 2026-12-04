"use client";

import React from "react";
import {
  ThumbsUp,
  TrendingUp,
  Eye,
  XCircle,
  Target,
  ShieldCheck,
  AlertTriangle,
  ChevronRight,
} from "lucide-react";

interface FinalOpportunity {
  decision: string;
  opportunity_score: number;
  confidence: number;
  summary: string;
  reason_codes: string[];
  score_breakdown: {
    demand: number;
    competition: number;
    profit: number;
    supply_chain: number;
  };
  blocking_risks: string[];
}

interface RecommendationBadgeProps {
  final_opportunity: FinalOpportunity | null | undefined;
}

const decisionConfig: Record<string, { label: string; bg: string; text: string; border: string; icon: React.ReactNode }> = {
  STRONG_BUY: {
    label: "强烈推荐",
    bg: "bg-success-50",
    text: "text-success",
    border: "border-success/20",
    icon: <ThumbsUp size={14} />,
  },
  BUY: {
    label: "推荐",
    bg: "bg-primary-50",
    text: "text-primary",
    border: "border-primary/20",
    icon: <TrendingUp size={14} />,
  },
  WATCH: {
    label: "观望",
    bg: "bg-warning-50",
    text: "text-warning",
    border: "border-warning/20",
    icon: <Eye size={14} />,
  },
  REJECT: {
    label: "不推荐",
    bg: "bg-danger-50",
    text: "text-danger",
    border: "border-danger/20",
    icon: <XCircle size={14} />,
  },
};

export default function RecommendationBadge({ final_opportunity }: RecommendationBadgeProps) {
  if (!final_opportunity) return null;

  const { decision, opportunity_score, confidence, summary, reason_codes, blocking_risks } = final_opportunity;
  const config = decisionConfig[decision] || decisionConfig.WATCH;

  return (
    <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
      {/* Top row: decision badge + score + confidence */}
      <div className="flex items-center justify-between px-5 py-4 border-b border-slate-100">
        <span
          className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-sm font-semibold border ${config.bg} ${config.text} ${config.border}`}
        >
          {config.icon}
          {config.label}
        </span>
        <div className="flex items-center gap-4 text-sm">
          <div className="flex items-center gap-1.5">
            <Target size={14} className="text-slate-400" />
            <span className="text-slate-500">机会分</span>
            <span className="font-semibold text-slate-900">{opportunity_score}</span>
            <span className="text-slate-400">/100</span>
          </div>
          <div className="flex items-center gap-1.5">
            <ShieldCheck size={14} className="text-slate-400" />
            <span className="text-slate-500">置信度</span>
            <span className="font-semibold text-slate-900">{Math.round(confidence * 100)}%</span>
          </div>
        </div>
      </div>

      {/* Middle: summary */}
      <div className="px-5 py-3">
        <p className="text-sm text-slate-600 leading-relaxed">{summary}</p>
      </div>

      {/* Bottom: reason codes + blocking risks */}
      {(reason_codes.length > 0 || blocking_risks.length > 0) && (
        <div className="px-5 py-3 bg-slate-50 border-t border-slate-100 space-y-2">
          {reason_codes.length > 0 && (
            <div>
              <span className="text-xs font-medium text-slate-500">分析依据</span>
              <ul className="mt-1.5 space-y-1">
                {reason_codes.map((reason, i) => (
                  <li key={i} className="flex items-start gap-1.5 text-xs text-slate-600">
                    <ChevronRight size={12} className="text-slate-400 mt-0.5 shrink-0" />
                    <span>{reason}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {blocking_risks.length > 0 && (
            <div>
              <span className="inline-flex items-center gap-1 text-xs font-medium text-danger">
                <AlertTriangle size={12} />
                风险提示
              </span>
              <ul className="mt-1.5 space-y-1">
                {blocking_risks.map((risk, i) => (
                  <li key={i} className="flex items-start gap-1.5 text-xs text-danger">
                    <AlertTriangle size={12} className="mt-0.5 shrink-0" />
                    <span>{risk}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </div>
  );
}