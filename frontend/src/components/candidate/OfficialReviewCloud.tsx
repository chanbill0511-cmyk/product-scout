"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { apiRequest } from "@/lib/api";
import type { CloudInsights } from "./OfficialReviewDetails";

type Preview = { preview_id: string; model: string; enabled: boolean; configured: boolean; context?: string;
  signals: { id: string; dimension: string; cue: string }[] };
const base = "/api/v1/review-analyzer/official/insights";

export default function OfficialReviewCloud({ scope, snapshot, cloud, onResult }: {
  scope: { asin: string; opportunity_id?: string; catalog_job_id?: string; job_id?: string };
  snapshot: string; cloud?: CloudInsights | null; onResult: (value: CloudInsights) => void;
}) {
  const [preview, setPreview] = useState<Preview>();
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const inflight = useRef<AbortController | null>(null);
  useEffect(() => () => inflight.current?.abort(), []);
  const subject = { ...scope, snapshot_id: snapshot };
  const analyzed = cloud?.version === 2;

  async function run(state: string, operation: (signal: AbortSignal) => Promise<void>) {
    if (inflight.current) return;
    const controller = new AbortController();
    inflight.current = controller;
    setBusy(state); setError("");
    try {
      await operation(controller.signal);
    } catch {
      if (!controller.signal.aborted) setError("云端暂未返回可用的深度分析，可重新预览后重试。");
    } finally {
      if (inflight.current === controller) inflight.current = null;
      if (!controller.signal.aborted) setBusy("");
    }
  }

  const load = () => run("正在整理预览…", async signal => {
    const data = await apiRequest<Preview>(base + "/preview", { method: "POST", signal, body: JSON.stringify(subject) });
    if (!signal.aborted) setPreview(data);
  });

  return <details className="min-w-0 rounded-xl border border-teal-200 bg-white px-4 py-3" onToggle={event => {
    if (event.currentTarget.open && !preview && !analyzed) void load();
  }}>
    <summary className="cursor-pointer text-sm font-semibold text-teal-800">{analyzed ? "DeepSeek 深度分析已生成" : "生成 DeepSeek 深度分析"}</summary>
    <p className="mt-2 text-xs leading-relaxed text-slate-600">DeepSeek 结合下列通用体验线索分析设计取舍、可能原因和验样决策。商品 ASIN、官方主题原始名称、数值、原文与证据编号留在本机。</p>
    {analyzed && <p className="mt-2 text-sm">已归档 · {cloud.model} · {cloud.generated_at.slice(0, 10)}，可在「深度洞察」查看。</p>}
    {cloud && !analyzed && <p className="mt-2 text-sm">已有历史云端验样建议，可用同一份证据生成新版深度分析。</p>}
    {busy && <p role="status" className="mt-2 text-sm">{busy}</p>}
    {error && <p role="alert" className="mt-2 text-sm text-amber-800">{error} <button type="button" className="underline" onClick={load}>重新预览</button></p>}
    {preview && !analyzed && <>
      {!preview.enabled ? <p className="mt-2 text-sm">当前环境已关闭云端调用。</p> :
        !preview.configured ? <Link className="mt-2 inline-block text-sm underline" href="/settings">在设置中配置 DeepSeek</Link> :
        !preview.signals.length ? <p className="mt-2 text-sm">当前可用证据不足以提炼云端验样线索。</p> : <>
          <p className="mt-2 text-xs text-slate-600">发送预览 · DeepSeek / {preview.model}</p>
          {preview.context && <p className="mt-2 text-xs">通用使用情境 · {preview.context}</p>}
          <ul className="my-2 flex flex-wrap gap-2 text-xs">{preview.signals.map(item =>
            <li className="rounded bg-slate-50 px-2 py-1" key={item.id}>{item.id} · {item.dimension} · {item.cue}</li>)}</ul>
          <button className="btn-dark" type="button" disabled={!!busy} onClick={() => run("正在分析设计取舍和样品验证路径…", async signal => {
            const data = await apiRequest<CloudInsights>(base, { method: "POST", signal, body: JSON.stringify({
              ...subject, preview_id: preview.preview_id, expected_model: preview.model, confirmed: true,
            }) }, 72_000);
            if (!signal.aborted) onResult(data);
          })}>确认发送以上线索并分析</button>
        </>}
    </>}
  </details>;
}
