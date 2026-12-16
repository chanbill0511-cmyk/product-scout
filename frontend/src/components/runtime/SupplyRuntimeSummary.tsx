"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { apiRequest } from "@/lib/api";

type Provider = { provider: string; policy: { enabled: boolean } };
export type ScraperPlans = {
  search_first_page_max: number;
  search_extra_page_max: number;
  detail_max: number;
  store_max: number;
};
type Control = {
  budget: { used: number };
  rate: { limit: number; used: number };
  plans: ScraperPlans;
  state: { blocked_until?: string; last_error?: string };
};

export default function SupplyRuntimeSummary({ onPlans, refreshKey = 0 }: {
  onPlans: (plans: ScraperPlans | null) => void;
  refreshKey?: number;
}) {
  const [enabled, setEnabled] = useState<boolean>();
  const [control, setControl] = useState<Control | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    const options = { signal: controller.signal, cache: "no-store" } as const;
    apiRequest<{ providers: Provider[] }>("/api/v1/settings/runtime", options).then(data => {
      if (!controller.signal.aborted) setEnabled(data.providers.find(p => p.provider === "scraper_1688")?.policy.enabled);
    }).catch(() => { if (!controller.signal.aborted) setEnabled(undefined); });
    apiRequest<Control>("/api/v1/settings/runtime/scraper-control", options).then(data => {
      if (!controller.signal.aborted) {
        setControl(data);
        onPlans(data.plans);
      }
    }).catch(() => {
      if (!controller.signal.aborted) {
        setControl(null);
        onPlans(null);
      }
    });
    return () => controller.abort();
  }, [refreshKey, onPlans]);

  const until = control?.state?.blocked_until;
  return <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-600">
    <span>{enabled == null ? "采集许可待确认" : enabled ? "采集许可已启用" : "采集许可已关闭"}</span>
    {control?.rate && <span>今日已访问 {control.budget.used} 次（UTC） · 每 60 秒最多 {control.rate.limit} 次，超出自动排队</span>}
    {until && Date.parse(until) > Date.now() && <span className="text-amber-900">
      {control?.state.last_error === "COLLECTION_PAUSED" ? "连续异常，暂停至 " : "登录验证冷却至 "}{new Date(until).toLocaleTimeString("zh-CN")}
    </span>}
    <Link href="/settings#scraper-control" className="text-teal-800 underline">采集设置</Link>
  </div>;
}
