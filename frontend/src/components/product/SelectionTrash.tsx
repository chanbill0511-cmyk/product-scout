"use client";

import { useState } from "react";
import { Trash2 } from "lucide-react";
import { ApiError, apiRequest } from "@/lib/api";

const base = "/api/v1/settings/recycle-bin";
type Kind = "opportunities" | "candidates";
type Entry = { kind: Kind; id: string; name: string; revision: number; deleted_at: string };
type RecycleBinData = { records: Entry[]; token: string };

function message(error: unknown) {
  if (error instanceof ApiError) {
    const body = error.detail as { detail?: { message?: string } } | undefined;
    if (body?.detail?.message) return body.detail.message;
  }
  return "操作未完成，请重试。";
}

export function MoveToTrashButton({ kind, id, revision, name, onMoved }: {
  kind: Kind; id: string; revision: number; name: string; onMoved: () => void;
}) {
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function move() {
    setBusy(true);
    setError("");
    try {
      await apiRequest(`${base}/${kind}/${encodeURIComponent(id)}/move`, {
        method: "POST", body: JSON.stringify({ revision }),
      });
      onMoved();
    } catch (error) {
      setError(message(error));
    } finally {
      setBusy(false);
    }
  }
  return <div className="text-sm">
    {confirm ? <div className="flex flex-wrap items-center justify-end gap-2">
      <span className="text-xs text-slate-600">可在设置中恢复</span>
      <button type="button" className="text-red-700 underline disabled:opacity-50" onClick={move} disabled={busy}>移入回收站</button>
      <button type="button" className="text-slate-700 underline" onClick={() => { setConfirm(false); setError(""); }} disabled={busy}>取消</button>
    </div> : <button type="button" onClick={() => setConfirm(true)} aria-label={`删除 ${name}`} className="inline-flex items-center gap-1 rounded px-2 py-1 text-slate-600 hover:bg-red-50 hover:text-red-700">
      <Trash2 size={14} aria-hidden="true" />删除
    </button>}
    {error && <p role="alert" className="mt-1 text-xs text-red-700">{error}</p>}
  </div>;
}

export default function SelectionRecycleBin() {
  const [data, setData] = useState<RecycleBinData | null>(null);
  const [loading, setLoading] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");

  async function run(action?: () => Promise<unknown>, success?: string) {
    setLoading(true);
    setConfirm(false);
    setError("");
    setStatus("");
    try {
      if (action) await action();
      setData(await apiRequest<RecycleBinData>(base));
      if (success) setStatus(success);
    } catch (error) {
      setError(message(error));
    } finally {
      setLoading(false);
    }
  }

  return <details id="recycle-bin" className="mb-6 rounded-lg border border-slate-200 bg-white p-4" onToggle={(event) => {
    if (event.currentTarget.open && !loading) void run();
  }}>
    <summary className="cursor-pointer font-semibold">回收站</summary>
    <p className="mt-2 text-sm text-slate-600">恢复已删除的市场机会和候选，或清空回收站。</p>
    {error && <p role="alert" className="mt-3 text-sm text-red-700">{error} <button type="button" onClick={() => void run()} className="underline" disabled={loading}>刷新回收站</button></p>}
    {status && <p role="status" className="mt-3 text-sm text-primary-700">{status}</p>}
    {loading && <p className="mt-3 text-sm text-slate-600">处理中…</p>}
    {data && !data.records.length && <p className="mt-3 text-sm text-slate-600">回收站为空。</p>}
    {!!data?.records.length && <>
      <ul className="mt-3 divide-y divide-slate-200 border-y border-slate-200">
        {data.records.map(record => <li key={`${record.kind}/${record.id}`} className="flex items-center justify-between gap-4 py-3">
          <div className="min-w-0 break-words"><p className="font-medium">{record.name}</p>
            <p className="text-xs text-slate-600">{record.kind === "opportunities" ? "市场机会" : "候选产品"} · {new Date(record.deleted_at).toLocaleString("zh-CN")}</p>
          </div>
          <button type="button" className="btn-light shrink-0" disabled={loading || confirm} aria-label={`恢复 ${record.name}`}
            onClick={() => void run(() => apiRequest(`${base}/${record.kind}/${encodeURIComponent(record.id)}/restore`, {
              method: "POST", body: JSON.stringify({ revision: record.revision }),
            }), "已恢复到原列表")}>恢复</button>
        </li>)}
      </ul>
      {confirm ? <div className="mt-3 flex flex-wrap items-center gap-3" role="group" aria-label="确认清空回收站">
        <p className="text-sm text-red-700">将永久删除当前显示的 {data.records.length} 条记录，操作无法撤销。</p>
        <button type="button" className="rounded bg-red-700 px-3 py-2 text-sm text-white" onClick={() => void run(() => apiRequest(`${base}/empty`, {
          method: "POST", body: JSON.stringify({ token: data.token }),
        }), "回收站已清空")}>确认清空</button>
        <button type="button" className="btn-light" onClick={() => setConfirm(false)}>取消</button>
      </div> : <button type="button" className="mt-3 rounded px-2 py-1 text-sm text-red-700 hover:bg-red-50" onClick={() => setConfirm(true)} disabled={loading}>清空回收站</button>}
    </>}
  </details>;
}
