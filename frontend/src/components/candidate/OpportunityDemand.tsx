"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import MarketImport, { type MarketMetric, type MarketRecord } from "@/components/market/MarketImport";
import { dataModeLabel, marketMetricLabel } from "@/lib/marketLabels";
import { sameOpportunityScope } from "@/lib/opportunityScope";
import AuthenticatedLink from "@/components/ui/AuthenticatedLink";

const seriesValue = (value: number | null, unit?: string) =>
  value == null ? "缺失" : unit === "ratio" ? `${(value * 100).toLocaleString("zh-CN", {maximumFractionDigits: 2})}%` : value.toLocaleString("zh-CN");

export default function OpportunityDemand({
  keyword,
  records,
  scope,
  series = [],
  references = [],
  busy = false,
  write,
}: {
  keyword: string;
  records: any[];
  references?: { asin: string; title?: string }[];
  busy?: boolean;
  scope?: any;
  series?: { metric: string; import_id: string; unit?: string; scope: unknown; coverage: number;
    source_reference?: string; source_type: string; report_date: string;
    monthly: {period:string; value:number|null; source_row?:number}[]; aggregates: MarketMetric[] }[];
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
  const [bindSeries, setBindSeries] = useState(false);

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
    if (bindSeries) {
      const result = await write("/demand-series", {import_id: record.import_id, metric_id: selectedMetric.metric_id});
      if (result) setMessage("已绑定该文件同口径的需求序列。");
      return Boolean(result);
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
    if (mode === "observed" && (!summary.trim() || !date || !period.trim() || !reference.trim() || Boolean(metric) !== (value !== ""))) {
      setError("请填写观察摘要、日期、周期和来源。填写指标时也需填写数值，两项均可留空以记录定性观察。");
      return;
    }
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

  async function savePurchaseBadge(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const optionalPrice = (name: string) => form.get(name) ? Number(form.get(name)) : null;
    const result = await write("/demand-evidence", {
      source: "amazon_badge", captured_at: new Date(`${form.get("date")}T00:00:00`).toISOString(),
      amazon_badge: { asin: form.get("asin"), label: String(form.get("badge")).trim() || null,
        regular_price_usd: optionalPrice("regular"), member_price_usd: optionalPrice("member"), promo_price_usd: optionalPrice("promo") },
    });
    if (result) setMessage("Amazon 页面观测已保存。");
  }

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
              {record.amazon_badge ? <>
                <a className="text-primary-700 underline" href={record.source_reference} target="_blank" rel="noreferrer">{record.amazon_badge.asin}</a>
                {record.amazon_badge.label && ` · 近月购买 ${record.amazon_badge.label}`}
                {record.amazon_badge.regular_price_usd != null && ` · 普通价 $${record.amazon_badge.regular_price_usd.toFixed(2)}`}
                {record.amazon_badge.member_price_usd != null && ` · 会员价 $${record.amazon_badge.member_price_usd.toFixed(2)}`}
                {record.amazon_badge.promo_price_usd != null && ` · 促销价 $${record.amazon_badge.promo_price_usd.toFixed(2)}`}
                {` · ${new Date(record.captured_at).toLocaleDateString("zh-CN")} · 页面观测`}
              </> : <>{record.summary || marketMetricLabel(record.metric)} · {record.value ?? "定性"} · {dataModeLabel(record.data_mode)}</>}
              {record.review_warning && <strong className="block text-amber-800">待复核 · {record.review_warning}。原记录已保留，不计入定量需求。</strong>}
              {record.period ? ` · 周期 ${record.period}` : " · 周期未知"}
            </p>
          ))}
        </section>
      ) : (
        <p className="rounded-lg border border-dashed border-slate-300 px-3 py-2 text-sm text-slate-500">当前机会尚未绑定需求资料。</p>
      )}
      {records.some((record:any) => scope && !sameOpportunityScope(record.scope, scope)) && <details className="rounded-lg border border-slate-200 px-3 py-2"><summary className="cursor-pointer text-sm text-slate-600">历史范围记录（不属于当前需求范围）</summary><div className="divide-y">{records.filter((record:any) => scope && !sameOpportunityScope(record.scope, scope)).map((record:any)=><p key={record.evidence_id || record.demand_id} className="py-2 text-sm text-slate-500">{record.summary || marketMetricLabel(record.metric)} · {record.value ?? "未知"} · {dataModeLabel(record.data_mode)}{record.period ? ` · 周期 ${record.period}` : " · 周期未知"}</p>)}</div></details>}

      {series.filter(item => sameOpportunityScope(item.scope, scope)).map(item => (
        <details key={item.import_id + item.metric} className="rounded-lg border border-slate-200 px-3 py-2">
          <summary className="cursor-pointer text-sm font-medium">{marketMetricLabel(item.metric)} · {item.monthly.length ? `近 12 个月有 ${item.coverage} 个月数据` : "原报告区间汇总"}</summary>
          <p className="mt-2 text-xs text-slate-600">{item.source_reference || "来源待核对"} · 报告日期 {item.report_date.slice(0, 10)} · {item.source_type === "OBSERVED" ? "实际观察" : item.source_type === "INFERRED" ? "估算" : "来源未知"}</p>
          <AuthenticatedLink className="mt-1 inline-block text-xs text-primary-700 underline" href={`/api/v1/import/market/${encodeURIComponent(item.import_id)}/raw`}>查看原文件</AuthenticatedLink>
          {!!item.monthly.length && <table className="mt-2 w-full text-left text-sm">
            <thead><tr><th scope="col">月份</th><th scope="col">数值 {item.unit}</th><th scope="col">原件行号</th></tr></thead>
            <tbody>{item.monthly.map(point => <tr key={point.period} className="border-b border-slate-100">
              <td>{point.period}</td><td>{seriesValue(point.value, item.unit)}</td><td>{point.source_row ?? "—"}</td>
            </tr>)}</tbody>
          </table>}
          {item.aggregates.map(row => <p key={row.metric_id} className="mt-1 text-sm">{row.period || "周期未知"} · {seriesValue(row.value, item.unit)} · 第 {row.source_row ?? "?"} 行</p>)}
        </details>
      ))}
      <label className="block text-sm">
        资料来源
        <select className="field mt-1" value={source} onChange={(event) => { setSource(event.target.value); setMessage(""); setError(""); }}>
          <option value="manual">手工资料</option>
          <option value="amazon_badge">Amazon 商品页观测</option>
          <option value="market_import">已导入文件</option>
        </select>
      </label>

      {source === "market_import" ? (
        <><label className="flex items-center gap-2 text-sm text-slate-700">
          <input type="checkbox" checked={bindSeries} onChange={event => setBindSeries(event.target.checked)} />绑定同文件的同口径需求序列
        </label><MarketImport
          keyword={keyword}
          requireMetric
          selectionActionLabel={bindSeries ? "绑定需求序列" : "绑定到当前机会"}
          onSelect={(record, selectedMetric) => saveImported(record, selectedMetric)}
        /></>
      ) : source === "amazon_badge" ? <form onSubmit={savePurchaseBadge} className="space-y-3 rounded-xl border border-slate-200 bg-white p-4">
        <p className="text-sm text-slate-600">填写页面看到的价格或购买徽标，例如 500+ 或 1K+。</p>
        {references.length === 0 ? <p className="text-sm text-amber-800">请先在「市场与竞品」添加参考商品。</p> : <>
          <label className="block text-sm">参考商品<select className="field mt-1" name="asin" required>
            {references.map(item => <option key={item.asin} value={item.asin}>{item.asin}{item.title ? ` · ${item.title}` : ""}</option>)}
          </select></label>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="text-sm">近月购买徽标<input className="field mt-1" name="badge" placeholder="例如 500+" maxLength={14} pattern="[1-9][0-9]{0,8}(\.[0-9]{1,2})?[KkMm]?\+" /></label>
            <label className="text-sm">观测日期<input className="field mt-1" name="date" type="date" required /></label>
            <label className="text-sm">普通价 USD（选填）<input className="field mt-1" name="regular" type="number" min="0.01" step="0.01" /></label>
            <label className="text-sm">会员价 USD（选填）<input className="field mt-1" name="member" type="number" min="0.01" step="0.01" /></label>
            <label className="text-sm">促销价 USD（选填）<input className="field mt-1" name="promo" type="number" min="0.01" step="0.01" /></label>
          </div>
          <button className="btn-dark" type="submit" disabled={busy}>保存页面观测</button>
        </>}
      </form> : (
        <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-4">
          <p className="text-sm font-medium">手工记录需求依据</p>
          <p className="text-sm text-slate-600">请按原始报表填写件数或搜索量。看到「1K+ bought in past month」时，请使用<button type="button" onClick={() => setSource("amazon_badge")} className="mx-1 text-primary-700 underline">Amazon 商品页观测</button>。排名和趋势指数只能作参考。</p>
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
          <button className="btn-dark" type="button" disabled={busy} onClick={() => void saveManual()}>保存手工资料</button>
        </div>
      )}
      {repeatBinding && source === "market_import" && <div className="rounded-xl border border-amber-200 bg-amber-50 p-4"><p className="text-sm font-medium text-amber-950">该文件指标已存在于当前机会</p><p className="mt-1 text-xs text-amber-900">{repeatBinding.record.display_name} · {marketMetricLabel(repeatBinding.metric.metric)} · {repeatBinding.metric.value ?? "未知"} · 当前已绑定记录保留不变。</p><button type="button" disabled={appendPending} className="btn-light mt-3 disabled:opacity-50" onClick={() => void appendImported()}>{appendPending ? "追加中…" : "仍然追加另一条记录"}</button><button type="button" disabled={appendPending} className="ml-3 mt-3 text-sm text-slate-600 underline disabled:opacity-50" onClick={() => { setRepeatBinding(null); setMessage(""); }}>取消</button></div>}
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      {message && <p role="status" className="text-sm text-blue-700">{message}</p>}
    </section>
  );
}
