"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { ApiError, apiRequest } from "@/lib/api";
import type { CloudInsights } from "./OfficialReviewDetails";

type Preview = { preview_id: string; model: string; enabled: boolean; configured: boolean; context?: string;
  signals: { id: string; dimension: string; cue: string; experience_tags?: string[] }[] };
const base = "/api/v1/review-analyzer/official/insights";
const rejectionLabels: Record<string, string> = {
  field_shape: "分析字段缺失或格式错误", missing_reference: "未填写线索编号",
  unknown_reference: "线索编号无效", numeric_claim: "含无依据的数字或统计结论",
  invalid_test_parameter: "数字缺少明确的验样步骤或单位",
  duplicate: "内容重复", tradeoff_dimensions: "设计取舍仅引用单一维度",
  no_usable_analysis: "缺少可用的假设、核验动作或决策条件",
  negative_reference_required: "原因判断缺少负向或分歧依据",
  section_context_incomplete: "缺少该维度所需的分析内容",
};
const rejectionSummary = (counts?: Record<string, number>, unit = "条") => Object.entries(rejectionLabels)
  .filter(([key]) => (counts?.[key] || 0) > 0)
  .map(([key, label]) => `${label} ${counts?.[key]} ${unit}`).join("、");
const cloudErrors: Record<string, string> = {
  CLOUD_MODEL_REQUEST_REJECTED: "DeepSeek 拒绝了请求。请检查设置中的模型名称。",
  CLOUD_KEY_REJECTED: "DeepSeek 拒绝了当前 API 密钥。请在设置中核对密钥。",
  CLOUD_BALANCE_REQUIRED: "DeepSeek 账户余额不足。补充余额后可从当前预览重试。",
  CLOUD_RATE_LIMITED: "DeepSeek 暂时限流。稍后可从当前预览重试。",
  CLOUD_PROVIDER_ERROR: "DeepSeek 服务暂时异常。稍后可从当前预览重试。",
  CLOUD_PROVIDER_TIMEOUT: "DeepSeek 响应超时。稍后可从当前预览重试。",
  CLOUD_PROVIDER_CONNECTION_FAILED: "本机未能连接 DeepSeek。请检查网络后重试。",
  CLOUD_RESPONSE_EMPTY: "DeepSeek 返回了空内容，可以再次确认重试。",
  CLOUD_RESPONSE_UNREADABLE: "DeepSeek 返回的内容无法解析，可以再次确认重试。",
  CLOUD_EVIDENCE_INSUFFICIENT: "这次没有可归档的 DeepSeek 判断。本机分析可继续查看。",
  DEEPSEEK_NOT_CONFIGURED: "请先在设置中配置 DeepSeek 密钥。",
  CLOUD_ANALYSIS_DISABLED: "当前环境已关闭云端调用。",
  CLOUD_MODEL_CHANGED: "云端模型已变化，请重新预览。",
  REVIEW_EVIDENCE_CHANGED: "归档证据或云端配置已变化，请重新预览。",
};

export default function OfficialReviewCloud({ scope, snapshot, cloud, onResult, onLocal }: {
  scope: { asin: string; opportunity_id?: string; catalog_job_id?: string; job_id?: string };
  snapshot: string; cloud?: CloudInsights | null; onResult: (value: CloudInsights) => void;
  onLocal: () => void;
}) {
  const [preview, setPreview] = useState<Preview>();
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const inflight = useRef<AbortController | null>(null);
  useEffect(() => () => inflight.current?.abort(), []);
  const subject = { ...scope, snapshot_id: snapshot };
  const analyzed = cloud?.version === 3;
  const omittedFields = rejectionSummary(cloud?.omissions, "处");
  const rejectedFindings = rejectionSummary(cloud?.rejections);

  async function run(state: string, operation: (signal: AbortSignal) => Promise<void>) {
    if (inflight.current) return;
    const controller = new AbortController();
    inflight.current = controller;
    setBusy(state); setError("");
    try {
      await operation(controller.signal);
    } catch (cause) {
      if (!controller.signal.aborted) {
        const detail = cause instanceof ApiError ? (cause.detail as { detail?: { code?: string; rejections?: Record<string, number> } })?.detail : undefined;
        const code = detail?.code;
        const reasons = rejectionSummary(detail?.rejections);
        if (code === "REVIEW_EVIDENCE_CHANGED" || code === "CLOUD_MODEL_CHANGED") setPreview(undefined);
        setError(((code && cloudErrors[code]) || "云端请求未完成，请检查本地服务状态后重试。") + (reasons ? ` ${reasons}。` : ""));
      }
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
    <summary className="cursor-pointer text-sm font-semibold text-teal-800">{analyzed ? "DeepSeek 多维评论报告已生成" : "生成 DeepSeek 多维评论报告"}</summary>
    <p className="mt-2 text-xs leading-relaxed text-slate-600">DeepSeek 结合下列通用体验线索分别分析差评原因、使用情境和综合取舍。商品 ASIN、官方主题原始名称、数值、原文与证据编号留在本机。</p>
    {analyzed && <p className="mt-2 text-sm">{cloud.partial ? "已归档部分有依据的判断" : "已归档"} · {cloud.model} · {cloud.generated_at.slice(0, 10)}，可在「验证建议与洞察」查看。</p>}
    {analyzed && !preview && <button type="button" className="mt-2 text-sm text-teal-800 underline" onClick={load}>重新预览当前线索</button>}
    {analyzed && !!omittedFields && <p className="mt-2 text-xs text-slate-600">已保留可核对内容 · 省略字段 · {omittedFields}</p>}
    {analyzed && !!rejectedFindings && <p className="mt-2 text-xs text-slate-600">未收录的判断 · {rejectedFindings}</p>}
    {cloud && !analyzed && <p className="mt-2 text-sm">已保留旧版云端报告。可用同一份证据生成多维报告。</p>}
    {busy && <p role="status" className="mt-2 text-sm">{busy}</p>}
    {error && <p role="alert" className="mt-2 text-sm text-amber-800">{error}{" "}
      {!preview && <button type="button" className="underline" onClick={load}>重新预览</button>}{" "}
      <button type="button" className="underline" onClick={onLocal}>查看本机判断</button></p>}
    {preview && <>
      {!preview.enabled ? <p className="mt-2 text-sm">当前环境已关闭云端调用。</p> :
        !preview.configured ? <Link className="mt-2 inline-block text-sm underline" href="/settings">在设置中配置 DeepSeek</Link> :
        !preview.signals.length ? <p className="mt-2 text-sm">当前可用证据不足以提炼云端验样线索。</p> : <>
          <p className="mt-2 text-xs text-slate-600">发送预览 · DeepSeek / {preview.model}</p>
          {preview.context && <p className="mt-2 text-xs">通用使用情境 · {preview.context}</p>}
          <ul className="my-2 flex flex-wrap gap-2 text-xs">{preview.signals.map(item =>
            <li className="rounded bg-slate-50 px-2 py-1" key={item.id}>{[item.id, item.dimension, item.cue, ...(item.experience_tags || [])].join(" · ")}</li>)}</ul>
          <button className="btn-dark" type="button" disabled={!!busy} onClick={() => run("正在生成差评原因、使用情境和综合洞察…", async signal => {
            const data = await apiRequest<CloudInsights>(base, { method: "POST", signal, body: JSON.stringify({
              ...subject, preview_id: preview.preview_id, expected_model: preview.model, confirmed: true,
            }) }, 72_000);
            if (!signal.aborted) onResult(data);
          })}>确认发送以上线索并分析</button>
        </>}
    </>}
  </details>;
}
