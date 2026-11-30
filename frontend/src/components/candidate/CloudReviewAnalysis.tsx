"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { ApiError, apiRequest } from "@/lib/api";

const path = "/api/v1/review-analyzer/official/cloud-analysis";
type Choice = { id: string; label: string };
type Options = { model: string; configured: boolean; enabled: boolean; scenarios: Choice[]; dimensions: Choice[] };
type Plan = {
  provider: string; model: string; scenario: string;
  items: { dimension: string; label: string; hypothesis: string; test_method: string; pass_signal: string }[];
};

export default function CloudReviewAnalysis() {
  const [options, setOptions] = useState<Options>();
  const [scenario, setScenario] = useState("");
  const [dimensions, setDimensions] = useState<string[]>([]);
  const [plan, setPlan] = useState<Plan>();
  const [reading, setReading] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), []);

  async function load() {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setReading(true);
    setError("");
    try {
      const data = await apiRequest<Options>(path, { signal: controller.signal });
      if (!controller.signal.aborted) setOptions(data);
    } catch {
      if (!controller.signal.aborted) setError("暂时无法读取云端模型设置。");
    } finally {
      if (request.current === controller) request.current = null;
      if (!controller.signal.aborted) setReading(false);
    }
  }

  async function analyze(event: React.FormEvent) {
    event.preventDefault();
    if (request.current || !options?.configured || !options.enabled || !scenario || !dimensions.length) return;
    const controller = new AbortController();
    request.current = controller;
    setSending(true);
    setError("");
    try {
      const data = await apiRequest<Plan>(path, {
        method: "POST", signal: controller.signal,
        body: JSON.stringify({ scenario, dimensions, confirmed: true, expected_model: options.model }),
      }, 68_000);
      if (!controller.signal.aborted) setPlan(data);
    } catch (cause) {
      if (controller.signal.aborted) return;
      if (cause instanceof ApiError && cause.status === 409) {
        setOptions(undefined);
        setError("模型设置已变化。请重新读取后核对并提交。");
      } else {
        setError("DeepSeek 暂未生成可用方案。你可以保留本地报告，稍后重试。");
      }
    } finally {
      if (request.current === controller) request.current = null;
      if (!controller.signal.aborted) setSending(false);
    }
  }

  return <details className="rounded-xl border border-slate-200 bg-white px-4 py-3"
    onToggle={event => { if (event.currentTarget.open && !options && !error) void load(); }}>
    <summary className="cursor-pointer text-sm font-semibold text-slate-900">云端强化分析</summary>
    <p className="mt-2 text-xs leading-relaxed text-slate-600">选择一个通用场景和最多三个维度，让 DeepSeek 设计样品核验方案。发送内容包含你选择的场景和维度，Amazon 评论、ASIN 和本地报告留在本机。调用使用已配置的账号额度。</p>
    {error && <p role="alert" className="mt-2 text-xs text-amber-800">{error}</p>}
    {reading && <p role="status" className="mt-2 text-xs text-slate-600">正在读取模型设置…</p>}
    {!options && error && <button type="button" className="btn-light mt-2" onClick={() => void load()}>重读模型设置</button>}
    {options && <>
      <p className="mt-2 break-words text-xs text-slate-600">接收方与模型 · DeepSeek / {options.model}</p>
      {!options.enabled ? <p className="mt-2 text-xs text-amber-800">当前环境已关闭外部调用。</p> :
        !options.configured ? <Link className="mt-2 inline-block text-xs text-primary-700 underline" href="/settings">在设置中配置 DeepSeek</Link> :
          <form className="mt-3 space-y-3" onSubmit={analyze}>
            <label className="block text-xs font-medium text-slate-700">验证场景
              <select className="field mt-1 w-full" value={scenario} disabled={sending} onChange={event => setScenario(event.target.value)}>
                <option value="">请选择场景</option>
                {options.scenarios.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
              </select>
            </label>
            <fieldset className="text-xs text-slate-700" disabled={sending}>
              <legend className="mb-2 font-medium">验证维度 · {dimensions.length}/3</legend>
              <div className="flex flex-wrap gap-x-4 gap-y-2">
                {options.dimensions.map(item => <label key={item.id} className="inline-flex items-center gap-1.5">
                  <input type="checkbox" checked={dimensions.includes(item.id)}
                    disabled={!dimensions.includes(item.id) && dimensions.length >= 3}
                    onChange={event => setDimensions(value => event.target.checked ? [...value, item.id] : value.filter(id => id !== item.id))} />{item.label}
                </label>)}
              </div>
            </fieldset>
            <button type="submit" className="btn-dark" disabled={sending || !scenario || !dimensions.length}>
              {sending ? "DeepSeek 正在生成…" : "发送给 DeepSeek 并分析"}
            </button>
          </form>}
    </>}
    {plan && <section className="mt-4 rounded-lg border border-teal-100 bg-teal-50/50 p-3">
      <h4 className="text-sm font-semibold text-teal-900">样品验证方案 · 待验证</h4>
      <p className="mt-1 break-words text-xs text-slate-600">{plan.scenario} · {plan.provider} / {plan.model}</p>
      <ul className="mt-2 divide-y divide-teal-100">
        {plan.items.map(item => <li key={item.dimension} className="space-y-1 break-words py-2 text-xs leading-relaxed text-slate-700">
          <p className="font-semibold text-slate-900">{item.label}</p>
          <p><b>假设</b>　{item.hypothesis}</p>
          <p><b>怎么测</b>　{item.test_method}</p>
          <p><b>合格表现</b>　{item.pass_signal}</p>
        </li>)}
      </ul>
    </section>}
  </details>;
}
