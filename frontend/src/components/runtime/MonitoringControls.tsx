"use client";

import { useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import { apiRequest } from "@/lib/api";
import { intervalLabel, MONITORING_SETTINGS_CHANGED, type MonitoringSettings } from "./HealthSignal";

type SettingsResponse = { available: false } | (MonitoringSettings & { available: true; invalid?: boolean });
const endpoint = "/api/v1/settings/runtime-monitoring";

export default function MonitoringControls() {
  const [saved, setSaved] = useState<SettingsResponse | null>(null);
  const [enabled, setEnabled] = useState(false);
  const [interval, setInterval] = useState(30);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<{ text: string; error?: boolean } | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    apiRequest<SettingsResponse>(endpoint, { signal: controller.signal, cache: "no-store" }).then(value => {
      if (controller.signal.aborted) return;
      setSaved(value);
      if (value.available) {
        setEnabled(value.enabled);
        setInterval(value.interval_seconds);
      }
    }).catch(() => {
      if (!controller.signal.aborted) setNotice({ text: "暂时无法读取监控设置，请刷新页面重试。", error: true });
    });
    return () => controller.abort();
  }, []);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving) return;
    setSaving(true);
    setNotice(null);
    try {
      const value = await apiRequest<SettingsResponse>(endpoint, {
        method: "PUT",
        body: JSON.stringify({ enabled, interval_seconds: interval }),
      });
      if (!value.available) throw new Error("Monitoring is unavailable");
      setSaved(value);
      setEnabled(value.enabled);
      setInterval(value.interval_seconds);
      setNotice({ text: "已保存，后台采样器会自动读取新设置。" });
      window.dispatchEvent(new Event(MONITORING_SETTINGS_CHANGED));
    } catch {
      setNotice({ text: "未确认保存，请刷新页面检查设置后重试。", error: true });
    } finally {
      setSaving(false);
    }
  }

  const changed = saved?.available && (saved.invalid || enabled !== saved.enabled || interval !== saved.interval_seconds);
  return (
    <section id="runtime-monitoring" className="mb-6 rounded-xl border border-slate-200 bg-white p-4 sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-semibold text-slate-900">运行监控与数据准入</h3>
        <Link href="/operations" className="text-sm text-primary-700 underline">查看运行中心</Link>
      </div>
      {saved?.available ? (
        <form onSubmit={save} className="mt-3 space-y-3">
          {saved.invalid && <p role="alert" className="text-sm text-amber-800">监控配置无法识别，请重新选择并保存。</p>}
          <label className="flex items-center gap-2 text-sm font-medium text-slate-900">
            <input type="checkbox" role="switch" checked={enabled} disabled={saving}
              onChange={event => { setEnabled(event.target.checked); setNotice(null); }} />
            启用自动运行检查
          </label>
          <label className="flex flex-wrap items-center gap-2 text-sm text-slate-700">
            检查频率
            <select className="rounded-md border border-slate-300 bg-white px-2 py-1 disabled:opacity-50"
              value={interval} disabled={saving || !enabled}
              onChange={event => { setInterval(Number(event.target.value)); setNotice(null); }}>
              {saved.interval_options.map(seconds => (
                <option key={seconds} value={seconds}>
                  {intervalLabel(seconds)}{seconds === saved.acceptance_interval_seconds ? "（发布观察及 24／72 小时验收）" : seconds === 180 ? "（日常测试推荐）" : ""}
                </option>
              ))}
            </select>
          </label>
          <p className="text-sm text-slate-600">暂停或改频率会重新计算连续验收进度。数据准入仍可在运行中心手动核对。</p>
          <button type="submit" disabled={saving || !changed}
            className="rounded-lg bg-primary-700 px-3 py-2 text-sm font-medium text-white disabled:opacity-50">
            {saving ? "正在保存…" : "保存监控设置"}
          </button>
        </form>
      ) : saved ? <p className="mt-3 text-sm text-slate-600">当前工作区未接入本机监控。</p>
        : !notice && <p className="mt-3 text-sm text-slate-600">正在读取监控设置…</p>}
      {notice && <p role={notice.error ? "alert" : "status"} className={`mt-3 text-sm ${notice.error ? "text-red-700" : "text-teal-800"}`}>{notice.text}</p>}
    </section>
  );
}
