"use client";

import React, { useEffect, useState } from "react";
import { apiFetch as fetch } from "@/lib/api";
import {
  CategoryOption,
  FALLBACK_CATEGORY_OPTIONS,
  categoryOptionLabel,
} from "@/lib/amazonCategories";

interface AmazonCategorySelectProps {
  value: string;
  onChange: (value: string) => void;
  includeAll?: boolean;
  allValue?: string;
  allLabel?: string;
  className?: string;
  allowedIds?: string[];
  placeholder?: string;
}

export default function AmazonCategorySelect({
  value,
  onChange,
  includeAll = false,
  allValue = "",
  allLabel = "全部类目 / All Categories",
  className = "w-full px-3 py-2 rounded-lg border border-slate-200 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-primary/20",
  allowedIds,
  placeholder,
}: AmazonCategorySelectProps) {
  const [options, setOptions] = useState<CategoryOption[]>(FALLBACK_CATEGORY_OPTIONS);

  useEffect(() => {
    let cancelled = false;
    fetch("/api/v1/categories/amazon")
      .then(res => res.json())
      .then(data => {
        if (cancelled || !data.success) return;
        const categories = data.data?.categories?.length ? data.data.categories : FALLBACK_CATEGORY_OPTIONS;
        setOptions(categories);
      })
      .catch(() => {
        if (!cancelled) setOptions(FALLBACK_CATEGORY_OPTIONS);
      });
    return () => { cancelled = true; };
  }, []);

  const allowed = allowedIds?.length ? new Set(allowedIds) : null;
  const visibleOptions = allowed ? options.filter(option => allowed.has(option.id)) : options;

  return (
    <select value={value} onChange={e => onChange(e.target.value)} className={className}>
      {placeholder && <option value="">{placeholder}</option>}
      {includeAll && <option value={allValue}>{allLabel}</option>}
      {value && value !== allValue && !visibleOptions.some(option => option.id === value) && <option value={value}>{value === "computer_accessories" ? "电脑配件" : `当前品类（${value}）`}</option>}
      {visibleOptions.map(option => (
        <option key={option.id} value={option.id}>{categoryOptionLabel(option)}</option>
      ))}
    </select>
  );
}
