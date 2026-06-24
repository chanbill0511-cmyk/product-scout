"use client";

import React from "react";

interface TagProps {
  children: React.ReactNode;
  color?: "primary" | "success" | "warning" | "danger" | "slate";
  size?: "sm" | "md";
}

const colorMap = {
  primary: "bg-primary-50 text-primary border-primary/20",
  success: "bg-success-50 text-success border-success/20",
  warning: "bg-warning-50 text-warning border-warning/20",
  danger: "bg-danger-50 text-danger border-danger/20",
  slate: "bg-slate-100 text-slate-600 border-slate-200",
};

export default function Tag({ children, color = "slate", size = "sm" }: TagProps) {
  return (
    <span className={`inline-flex items-center ${size === "sm" ? "px-2 py-0.5 text-xs" : "px-3 py-1 text-sm"} rounded-full font-medium border ${colorMap[color]}`}>
      {children}
    </span>
  );
}