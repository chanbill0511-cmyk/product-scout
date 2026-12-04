"use client";

import { useEffect, useRef, useState } from "react";
import MarketImport, { type MarketMetric, type MarketRecord } from "@/components/market/MarketImport";
import { dataModeLabel, marketMetricLabel } from "@/lib/marketLabels";
import { sameOpportunityScope } from "@/lib/opportunityScope";

export default function OpportunityDemand({
  keyword,
  records,
  scope,
  write,
}: {
  keyword: string;
  records: any[];
  scope?: any;
  write: (path: string, body: any) => Promise<any>;
}) {
  const keywordRef = useRef(keyword); keywordRef.current = keyword;
  const scopeKey = JSON.stringify(scope ?? null);
  const scopeKeyRef = useRef(scopeKey); scopeKeyRef.current = scopeKey;
  const appendPendingRef = useRef(false);
  const [appendPending, setAppendPending] = useState(false);
  const [source, setSource] = useState("manual");
  const [mode, setMode] = useState("unknown");
  const [summary, setSummary] = useState("");
  const [metric, setMetric] = useState("");
  const [value, setValue] = useState("");
  const [period, setPeriod] = useState("");
  const [reference, setReference] = useState("");
  const [date, setDate] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [repeatBinding, setRepeatBinding] = useState<{record:MarketRecord;metric:MarketMetric}|null>(null);

  const currentRecords = records.filter((record:any) => !scope || sameOpportunityScope(record.scope, scope));
  const isBound = (importId:string, metricId:string) => currentRecords.some((record:any) => record.source === "market_import" && record.import_id === importId && (record.metric_id || record.metric_snapshot?.metric_id) === metricId);
  useEffect(() => { setError(""); setMessage(""); setRepeatBinding(null); }, [keyword, scope?.scope_version]);

  const saveImported = async (record: MarketRecord, selectedMetric: MarketMetric | null) => {
    setError("");
    setMessage("");
    if (!selectedMetric) {
      setError("请选择一个具体指标后再绑定到当前机会。");
      return;
    }
    if (isBound(record.import_id, selectedMetric.metric_id)) {
      setRepeatBinding({record,metric:selectedMetric});
      setMessage("这份文件的该指标已绑定到当前机会；如需保留另一条记录，请单独确认追加。");
      return false;
    }
    const requestKeyword = keyword;
    const requestScope = scopeKey;
    const result = await write("/demand-evidence", {
      source: "market_import",
      import_id: record.import_id,
      metric_id: selectedMetric.metric_id,
    });
    if (keywordRef.current !== requestKeyword || scopeKeyRef.current !== requestScope) return false;
    if (result) setMessage("市场文件指标已绑定到当前机会。");
    else setError("绑定未完成；请核对页面错误后重试。");
    return Boolean(result);
  };

  const appendImported = async () => {
    if (appendPendingRef.current || !repeatBinding) return;
    appendPendingRef.current = true;
    setAppendPending(true);
    const requestKeyword = keyword;
    const requestScope = scopeKey;
    const requestBinding = repeatBinding;
    setError("");setMessage("");
    try {
      const result=await write("/demand-evidence",{source:"market_import",import_id:requestBinding.record.import_id,metric_id:requestBinding.metric.metric_id});
      if(keywordRef.current!==requestKeyword || scopeKeyRef.current!==requestScope)return;
      if(result){setMessage("已明确追加同一文件指标的另一条记录。");setRepeatBinding(null)}
      else setError("追加未完成；请核对页面错误后重试。");
    } catch(e) {
      if(keywordRef.current===requestKeyword && scopeKeyRef.current===requestScope)setError(e instanceof Error?e.message:"追加未完成；请核对页面错误后重试。");
    } finally {appendPendingRef.current=false;setAppendPending(false)}
  };

  const saveManual = async () => {
    setError("");
    setMessage("");
    const requestKeyword = keyword;
    const result = await write("/demand-evidence", {
      source: "manual",
      data_mode: mode,
      summary,
      metric: metric || null,
      value: value === "" ? null : Number(value),
      period,
      source_reference: reference,
      captured_at: date ? new Date(`${date}T00:00:00`).toISOString() : null,
    });
    if (keywordRef.current !== requestKeyword) return false;
    if (result) setMessage("手工需求资料已保存。");
  };

  return (
    <section id="opportunity-demand" tabIndex={-1} className="mt-7 space-y-4">
      <div>
        <h2 className="text-xl font-semibold">需求资料</h2>
        <p className="mt-1 text-sm text-slate-500">
          当前美国站关键词：<strong className="font-medium text-slate-700">{keyword || "未填写"}</strong>。记录来源与周期；估算和未知资料仍可用于研究。
        </p>
      </div>

      {currentRecords.length > 0 ? (
        <section aria-label="已绑定需求资料" className="divide-y border-y border-slate-200">
          <h3 className="py-2 text-sm font-medium">已绑定到当前机会</h3>
          {currentRecords.map((record: any) => (
            <p key={record.evidence_id || record.demand_id} className="py-3 text-sm text-slate-700">
              {record.summary || marketMetricLabel(record.metric)} · {record.value ?? "未知"} · {dataModeLabel(record.data_mode)}
              {record.period ? ` · 周期 ${record.period}` : " · 周期未知"}
            </p>
          ))}
        </section>
      ) : (
        <p className="rounded-lg border border-dashed border-slate-300 px-3 py-2 text-sm text-slate-500">当前机会尚未绑定需求资料。</p>
      )}
      {records.some((record:any) => scope && !sameOpportunityScope(record.scope, scope)) && <details className="rounded-lg border border-slate-200 px-3 py-2"><summary className="cursor-pointer text-sm text-slate-600">历史范围记录（不属于当前需求范围）</summary><div className="divide-y">{records.filter((record:any) => scope && !sameOpportunityScope(record.scope, scope)).map((record:any)=><p key={record.evidence_id || record.demand_id} className="py-2 text-sm text-slate-500">{record.summary || marketMetricLabel(record.metric)} · {record.value ?? "未知"} · {dataModeLabel(record.data_mode)}{record.period ? ` · 周期 ${record.period}` : " · 周期未知"}</p>)}</div></details>}

      <label className="block text-sm">
        资料来源
        <select className="field mt-1" value={source} onChange={(event) => setSource(event.target.value)}>
          <option value="manual">手工资料</option>
          <option value="market_import">已导入文件</option>
        </select>
      </label>

      {source === "market_import" ? (
        <MarketImport
          keyword={keyword}
          requireMetric
          selectionActionLabel="绑定到当前机会"
          onSelect={(record, selectedMetric) => saveImported(record, selectedMetric)}
        />
      ) : (
        <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-4">
          <p className="text-sm font-medium">手工记录需求依据</p>
          <label className="block text-sm">来源方法
            <select className="field mt-1" value={mode} onChange={(event) => setMode(event.target.value)}>
              <option value="unknown">未知</option><option value="estimated">估算</option><option value="observed">实际观察</option>
            </select>
          </label>
          <label className="block text-sm">观察摘要
            <input className="field mt-1" value={summary} onChange={(event) => setSummary(event.target.value)} />
          </label>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="text-sm">指标
              <select className="field mt-1" value={metric} onChange={(event) => setMetric(event.target.value)}>
                <option value="">未提供</option><option value="SEARCH_VOLUME">搜索量</option><option value="UNITS_SOLD">销量</option><option value="CONVERSION_RATE">转化率（0–1）</option><option value="SEARCH_FREQUENCY_RANK">搜索频率排名</option>
              </select>
            </label>
            <label className="text-sm">数值<input type="number" min="0" className="field mt-1" value={value} onChange={(event) => setValue(event.target.value)} /></label>
            <label className="text-sm">周期<input className="field mt-1" value={period} onChange={(event) => setPeriod(event.target.value)} /></label>
            <label className="text-sm">采集日期<input type="date" className="field mt-1" value={date} onChange={(event) => setDate(event.target.value)} /></label>
          </div>
          <label className="block text-sm">来源依据<input className="field mt-1" value={reference} onChange={(event) => setReference(event.target.value)} /></label>
          <button className="btn-dark" type="button" onClick={() => void saveManual()}>保存手工资料</button>
        </div>
      )}
      {repeatBinding && source === "market_import" && <div className="rounded-xl border border-amber-200 bg-amber-50 p-4"><p className="text-sm font-medium text-amber-950">该文件指标已存在于当前机会</p><p className="mt-1 text-xs text-amber-900">{repeatBinding.record.display_name} · {marketMetricLabel(repeatBinding.metric.metric)} · {repeatBinding.metric.value ?? "未知"} · 当前已绑定记录保留不变。</p><button type="button" disabled={appendPending} className="btn-light mt-3 disabled:opacity-50" onClick={() => void appendImported()}>{appendPending ? "追加中…" : "仍然追加另一条记录"}</button><button type="button" disabled={appendPending} className="ml-3 mt-3 text-sm text-slate-600 underline disabled:opacity-50" onClick={() => { setRepeatBinding(null); setMessage(""); }}>取消</button></div>}
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      {message && <p role="status" className="text-sm text-blue-700">{message}</p>}
    </section>
  );
}
