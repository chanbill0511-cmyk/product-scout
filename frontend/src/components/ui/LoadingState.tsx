"use client";

import React from "react";
import { Loader2, LucideIcon } from "lucide-react";

interface LoadingStateProps {
  text?: string;
  size?: number;
}

export default function LoadingState({ text = "加载中...", size = 24 }: LoadingStateProps) {
  return (
    <div className="flex flex-col items-center justify-center py-12 text-slate-400">
      <Loader2 size={size} className="animate-spin mb-3" />
      <p className="text-sm">{text}</p>
    </div>
  );
}

interface EmptyStateProps {
  icon?: LucideIcon;
  text?: string;
}

export function EmptyState({ icon: Icon, text = "暂无数据" }: EmptyStateProps) {
  return (
    <div className="flex flex-col items-center justify-center py-16 text-slate-400">
      {Icon && <Icon size={48} className="mb-4 opacity-30" />}
      <p className="text-sm">{text}</p>
    </div>
  );
}