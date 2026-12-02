"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { ApiError, apiRequest } from "@/lib/api";

const base = "/api/v1/review-analyzer";
type Options = { model: string; configured: boolean; enabled: boolean };
type Preview = { preview_id: string; question: string; samples: { id: string; text: string }[] };
type Result = { model: string; sample_count: number; dimensions: { id: string; label: string;
  findings: { finding: string; support: string[]; counter: string[] }[] }[] };

export default function CloudReviewAnalysis() {
  const [options, setOptions] = useState<Options>();
  const [text, setText] = useState("");
  const [question, setQuestion] = useState("");
  const [preview, setPreview] = useState<Preview>();
  const [result, setResult] = useState<Result>();
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const flight = useRef<AbortController | null>(null);
  useEffect(() => () => flight.current?.abort(), []);

  async function run(label: string, fn: (signal: AbortSignal) => Promise<void>) {
    if (flight.current) return;
    const controller = new AbortController();
    flight.current = controller;
    setBusy(label);
    setError("");
    try {
      await fn(controller.signal);
    } catch (cause) {
      if (controller.signal.aborted) return;
      if (cause instanceof ApiError && cause.status === 409) {
        setPreview(undefined); setOptions(undefined); setConfirmed(false);
        setError("模型或预览已变化，请重新读取设置并确认将发送的样本。");
      } else {
        setError(cause instanceof ApiError && cause.status === 422 ? "请核对样本数量和长度，并保留可分析的评论正文。" :
          "请求未完成。可以重试，或继续查阅本地报告。");
      }
    } finally {
      if (flight.current === controller) flight.current = null;
      if (!controller.signal.aborted) setBusy("");
    }
  }

  const load = () => run("读取设置中…", async signal => {
    const data = await apiRequest<Options>(base + "/official/cloud-analysis", { signal });
    if (!signal.aborted) setOptions(data);
  });
  function edit() {
    setPreview(undefined); setConfirmed(false); setResult(undefined); setError("");
  }
  const lines = text.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
  const valid = lines.length > 0 && lines.length <= 30 && lines.every(line => line.length <= 800);
  const prepare = () => run("准备预览中…", async signal => {
    const data = await apiRequest<Preview>(base + "/samples/preview", {
      method: "POST", signal, body: JSON.stringify({ samples: lines, question }),
    });
    if (!signal.aborted) { setPreview(data); setConfirmed(false); }
  });
  const send = () => run("DeepSeek 分析中…", async signal => {
    if (!preview || !confirmed || !options) return;
    const data = await apiRequest<Result>(base + "/samples/cloud-analysis", {
      method: "POST", signal, body: JSON.stringify({ samples: lines, question, preview_id: preview.preview_id,
        expected_model: options.model, confirmed }),
    }, 72_000);
    if (!signal.aborted) setResult(data);
  });
  return <details className="min-w-0 rounded-xl border border-teal-200 bg-white px-4 py-3"
    onToggle={event => { if (event.currentTarget.open && !options && !error) void load(); }}>
    <summary className="cursor-pointer text-sm font-semibold text-teal-800">云端深度分析</summary>
    <p className="mt-2 text-xs leading-relaxed text-slate-600">用你有权发送的评论样本分析体验、场景、分歧和验样方向。当前商品的 Amazon 官方记录与 Ollama 报告留在本机。</p>
    {error && <p role="alert" className="mt-2 text-xs text-amber-800">{error}</p>}
    {busy && <p role="status" className="mt-2 text-xs">{busy}</p>}
    {!options && error && <button className="btn-light mt-2" type="button" onClick={load}>重读模型设置</button>}
    {options && (!options.enabled ? <p className="mt-2 text-xs">当前环境已关闭外部调用。</p> :
      !options.configured ? <Link className="mt-2 inline-block text-sm underline" href="/settings">在设置中配置 DeepSeek</Link> :
      <fieldset disabled={!!busy} className="mt-3 space-y-3 text-sm">
        {!preview ? <>
          <label className="block">评论正文 <span className="text-xs text-slate-500">每行一条，最多 30 条，每条限 800 字</span>
            <textarea className="field mt-1 w-full" rows={4} value={text} onChange={e => { setText(e.target.value); edit(); }} /></label>
          <label className="block">想核对的问题（选填）
            <input className="field mt-1 w-full" value={question} maxLength={200}
              placeholder="例如，尺寸分歧发生在哪种使用情境？" onChange={e => { setQuestion(e.target.value); edit(); }} /></label>
          {lines.length > 0 && !valid && <p className="text-xs text-amber-800">请将样本调整至 30 条以内，每条最多 800 字。</p>}
          <button className="btn-light" type="button" disabled={!valid} onClick={prepare}>在本机预览发送内容</button>
        </> : <>
          <h4 className="font-semibold">发送预览 · DeepSeek / {options.model} · {preview.samples.length} 条去重样本</h4>
          <ul className="max-h-48 space-y-1 overflow-auto rounded-lg bg-slate-50 p-3 text-xs">
            {preview.samples.map(s => <li className="break-words" key={s.id}><b>{s.id}</b>　{s.text}</li>)}
          </ul>
          {preview.question && <p className="break-words text-xs">研究问题　{preview.question}</p>}
          {!result && <label className="flex items-start gap-2 text-xs leading-relaxed">
            <input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} />
            我有权向 DeepSeek 发送上述样本，已核对姓名等个人信息，并同意使用已配置账户的额度。
          </label>}
          <div className="flex flex-wrap gap-2">
            <button className="btn-light" type="button" onClick={edit}>修改样本</button>
            {!result && <button className="btn-dark" type="button" disabled={!confirmed} onClick={send}>发送预览内容并分析</button>}
          </div>
        </>}
      </fieldset>)}
    {result && preview && <section className="mt-4 space-y-3 border-t border-teal-100 pt-3">
      <h4 className="font-semibold">授权样本综合分析</h4>
      <p className="text-xs text-slate-600">{result.model} · 本次 {result.sample_count} 条手工样本 · 本次页面内查看</p>
      {[...result.dimensions].sort((a, b) => Number(b.id === "decision") - Number(a.id === "decision")).map(d =>
        <div key={d.id}><h5 className="text-sm font-semibold">{d.label}</h5>
          {d.findings.length === 0 && <p className="text-xs text-slate-500">此批样本缺少直接依据。</p>}
          {d.findings.map((f, index) => <div key={index} className="mt-1 break-words text-sm"><p>{f.finding}</p>
            <details className="py-1 text-xs text-teal-800"><summary className="cursor-pointer">依据 {f.support.join("、")}{f.counter.length > 0 && " · 反例 " + f.counter.join("、")}</summary>
              {[...f.support, ...f.counter].map(id => <p key={id} className="mt-1 text-slate-600">{id}　{preview.samples.find(s => s.id === id)?.text}</p>)}
            </details></div>)}
        </div>)}
    </section>}
  </details>;
}
