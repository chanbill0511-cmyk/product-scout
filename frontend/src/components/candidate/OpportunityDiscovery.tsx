"use client";

import { useEffect, useRef, useState } from "react";
import { Grid2X2, List, Search } from "lucide-react";
import { useRouter } from "next/navigation";
import { ApiError, apiRequest } from "@/lib/api";
import ProductImage from "@/components/product/ProductImage";

type ResultRow = { asin: string; title?: string; brand?: string; main_image_url?: string; dimensions?: unknown[] };
type Catalog = { result_id: string | null; products: ResultRow[]; observed_at: string; cache_hit: boolean };
type Metric = { metric_id: string; metric: string; value: number; unit: string; period?: string; source_type: string };
type Report = { import_id: string; display_name: string; report_date: string; data_mode: string; available_metrics: Metric[] };
const filterKey = "productscout.discovery.filters.v1";
const jobKey = "productscout.discovery.job.v1";
const jobPath = "/api/v1/opportunities/discover/jobs";
type CatalogJob = {job_id: string; status: string; catalog?: Catalog; error_code?: string};
type DiscoveryRequest = {keyword: string; asins: string[]; request_id: string; job?: string};
const catalogErrors: Record<string, string> = {
  TIMEOUT: "Amazon 目录查询超时，可以重新查询。", HTTP_429: "Amazon 目录达到限流，请稍后重试。",
  HTTP_403: "Amazon 拒绝访问，请核对 Product Listing 角色。", SP_API_UNCONFIGURED: "请先配置 Amazon SP-API。",
  INTEGRATION_BUDGET_EXHAUSTED: "Amazon 当日调用额度已用完。", DISCOVERY_EXPIRED: "目录结果已过期，请重新查询。",
  PROCESS_INTERRUPTED: "任务随服务重启中断，可以重新查询。", CREDENTIAL_SCOPE_CHANGED: "Amazon 授权发生变化，请重新查询。",
  RESEARCH_QUEUE_FULL: "Amazon 查询队列已满，请稍后重试。",
};
function rememberJob(value: DiscoveryRequest | null) {
  try {
    if (value) window.sessionStorage.setItem(jobKey, JSON.stringify(value));
    else window.sessionStorage.removeItem(jobKey);
  } catch { /* Storage can be disabled by the browser. */ }
}
type Filters = { brand: string; photos: boolean; dimensions: boolean };
const metricNames: Record<string, string> = { SEARCH_VOLUME: "搜索量", UNITS_SOLD: "销量", CONVERSION_RATE: "转化率", SEARCH_FREQUENCY_RANK: "搜索频率排名", TOP_ASIN_CLICK_SHARE: "头部 ASIN 点击占比" };

export function opportunityError(error: unknown, fallback: string) {
  if (error instanceof ApiError) {
    const detail = (error.detail as {detail?: {message?: string; code?: string}})?.detail;
    if (typeof detail?.message === "string") return detail.message;
    if (detail?.code && catalogErrors[detail.code]) return catalogErrors[detail.code];
  }
  return fallback;
}

export default function OpportunityDiscovery() {
  const router = useRouter();
  const [mode, setMode] = useState<"keyword" | "asin" | "report">("keyword");
  const [keyword, setKeyword] = useState("");
  const [asins, setAsins] = useState("");
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [reports, setReports] = useState<Report[] | null>(null);
  const [selection, setSelection] = useState<string[]>([]);
  const [metric, setMetric] = useState<{ import_id: string; metric_id: string } | null>(null);
  const [name, setName] = useState("");
  const [layout, setLayout] = useState<"table" | "grid">("table");
  const [brand, setBrand] = useState("");
  const [onlyPhotos, setOnlyPhotos] = useState(false);
  const [onlyDimensions, setOnlyDimensions] = useState(false);
  const [savedFilters, setSavedFilters] = useState<Filters | null>(null);
  const [filterNotice, setFilterNotice] = useState("");
  useEffect(() => {
    try {
      const value = JSON.parse(window.localStorage.getItem(filterKey) || "null");
      if (value && typeof value.brand === "string" && typeof value.photos === "boolean" && typeof value.dimensions === "boolean") {
        setSavedFilters(value);
      }
    } catch { /* Browser storage may be unavailable. */ }
  }, []);
  function saveFilters() {
    const value = { brand: brand.trim(), photos: onlyPhotos, dimensions: onlyDimensions };
    try {
      window.localStorage.setItem(filterKey, JSON.stringify(value));
      setSavedFilters(value);
      setFilterNotice("筛选条件已保存");
    } catch { setFilterNotice("当前浏览器无法保存筛选条件"); }
  }
  const [busy, setBusy] = useState<"search" | "create" | "">("");
  const [error, setError] = useState("");
  const [job, setJob] = useState("");
  const [jobStatus, setJobStatus] = useState("");
  const [pollRevision, setPollRevision] = useState(0);
  const [pollError, setPollError] = useState(false);
  const pendingLookup = useRef<DiscoveryRequest | null>(null);
  const retry = useRef<{ body: string; request: string } | null>(null);

  useEffect(() => {
    try {
      const value = JSON.parse(window.sessionStorage.getItem(jobKey) || "null") as DiscoveryRequest | null;
      if (!value || typeof value.keyword !== "string" || !Array.isArray(value.asins) || !value.request_id) return;
      pendingLookup.current = value;
      setKeyword(value.keyword);
      setAsins(value.asins.join(" "));
      if (value.asins.length) setMode("asin");
      if (value.job) { setJob(value.job); setBusy("search"); }
    } catch { /* An obsolete session cannot block a new lookup. */ }
  }, []);

  useEffect(() => {
    if (!job) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function read() {
      try {
        const value = await apiRequest<CatalogJob>(`${jobPath}/${encodeURIComponent(job)}`, { signal: controller.signal });
        if (controller.signal.aborted) return;
        setJobStatus(value.status);
        if (value.status === "queued" || value.status === "running") {
          timer = setTimeout(read, 1000);
          return;
        }
        setJob(""); setBusy("");
        if (value.catalog) setCatalog(value.catalog);
        else setError(value.status === "cancelled" ? "查询已取消。" : catalogErrors[value.error_code || ""] || "本次未取得 Amazon 目录结果。");
        if (!value.catalog) rememberJob(null);
        pendingLookup.current = null;
      } catch (error) {
        if (controller.signal.aborted) return;
        setPollError(true);
        setError(opportunityError(error, "暂时无法读取任务进度，可以继续读取。"));
      }
    }
    void read();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [job, pollRevision]);

  const resetResults = () => { setCatalog(null); setReports(null); setSelection([]); setMetric(null); setError(""); };
  const toggle = (asin: string) => setSelection((previous) => previous.includes(asin) ? previous.filter(item => item !== asin) : [...previous, asin]);

  async function search(event: React.FormEvent) {
    event.preventDefault();
    const seed = keyword.trim();
    const identifiers = mode === "asin" ? [...new Set(asins.trim().toUpperCase().split(/[\s,，]+/).filter(Boolean))] : [];
    if (!seed || busy) return;
    if (mode === "asin" && (!identifiers.length || identifiers.length > 20 || identifiers.some(id => !/^[A-Z0-9]{10}$/.test(id)))) {
      setError("输入 1–20 个 10 位 ASIN，以空格或逗号分隔。");
      return;
    }
    setError("");
    setPollError(false);
    setBusy("search");
    let submitted = false;
    try {
      if (mode === "report") {
        const data = await apiRequest<{reports: Report[]}>(`/api/v1/opportunities/discover/reports?${new URLSearchParams({keyword: seed})}`);
        setReports(data.reports);
      } else {
        const prior = pendingLookup.current;
        const body = prior && prior.keyword === seed && prior.asins.join(",") === identifiers.join(",")
          ? prior : { keyword: seed, asins: identifiers, request_id: crypto.randomUUID() };
        const request = {keyword: body.keyword, asins: body.asins, request_id: body.request_id};
        pendingLookup.current = request;
        rememberJob(request);
        const task = await apiRequest<CatalogJob>(jobPath, { method: "POST", body: JSON.stringify(request) });
        rememberJob({...request, job: task.job_id});
        setJob(task.job_id);
        setJobStatus(task.status);
        setSelection([]);
        submitted = true;
      }
    } catch (error) {
      setError(opportunityError(error, "查询未完成，请稍后重试。"));
    } finally { if (!submitted) setBusy(""); }
  }

  async function save() {
    const chosen = catalog?.result_id && selection.length ? { kind: "catalog", result_id: catalog.result_id, asins: selection }
      : metric ? { kind: "report", ...metric } : null;
    if (!chosen || busy) return;
    const data = { keyword: keyword.trim(), name_zh: name.trim() || null, selection: chosen };
    const body = JSON.stringify(data);
    if (retry.current?.body !== body) retry.current = { body, request: crypto.randomUUID() };
    setBusy("create");
    setError("");
    try {
      const result = await apiRequest<{opportunity: {opportunity_id: string}}>("/api/v1/opportunities", {
        method: "POST", body: JSON.stringify({ ...data, request_id: retry.current.request }),
      });
      router.push(`/opportunities/${result.opportunity.opportunity_id}?workspace=references`);
      rememberJob(null);
    } catch (error) {
      setError(opportunityError(error, "保存未确认，可使用相同选择重试。"));
      setBusy("");
    }
  }

  const rows = (catalog?.products || []).filter(row =>
    (!onlyPhotos || !!row.main_image_url) && (!onlyDimensions || !!row.dimensions?.length)
    && (!brand.trim() || (row.brand || "").toLowerCase().includes(brand.trim().toLowerCase())));
  const renderProduct = (row: ResultRow, grid = false) => <>
    <ProductImage source="amazon" url={row.main_image_url} title={row.title || row.asin} className={grid ? "mx-auto aspect-square h-40 w-full" : "h-14 w-14"} detail={grid} />
    <span className="min-w-0 flex-1">
      <span className="block break-words text-sm font-medium">{row.title || row.asin}</span>
      <span className="mt-1 block text-xs text-slate-600">{row.asin}{row.brand ? ` · ${row.brand}` : ""}</span>
    </span>
  </>;

  return <section aria-label="发现商品" className="mt-5">
    <form className="border-b border-slate-200 pb-5" onSubmit={search}>
      <div className="flex flex-wrap gap-2" aria-label="查询方式">
        {([["keyword", "关键词"], ["asin", "按 ASIN"], ["report", "已导入报告"]] as const).map(([key, label]) =>
          <button key={key} type="button" disabled={!!busy} aria-pressed={mode === key} className={mode === key ? "btn-dark" : "btn-light"}
            onClick={() => { setMode(key); resetResults(); rememberJob(null); pendingLookup.current = null; }}>{label}</button>)}
      </div>
      <div className="mt-4 flex flex-wrap items-end gap-3">
        <label className="min-w-48 flex-1 text-sm">美国市场关键词
          <input className="field mt-1" value={keyword} required maxLength={200} disabled={!!busy}
            placeholder="例如 trailer side marker light" onChange={(event) => { setKeyword(event.target.value); resetResults(); }} />
        </label>
        {mode === "asin" && <label className="min-w-48 flex-1 text-sm">商品 ASIN
          <input className="field mt-1" value={asins} required disabled={!!busy} placeholder="支持批量粘贴"
            onChange={(event) => { setAsins(event.target.value); resetResults(); }} />
        </label>}
        <button type="submit" className="btn-dark inline-flex items-center gap-2" disabled={!!busy}>
          <Search size={16} aria-hidden />{busy === "search" ? "查询中…" : mode === "report" ? "查找报告" : "查询目录"}
        </button>
      </div>
    </form>
    {job && <div role="status" className="mt-3 flex flex-wrap items-center gap-3 text-sm text-slate-700">
      <span>{pollError ? "任务进度暂不可读" : jobStatus === "queued" ? "等待 Amazon 查询" : "正在读取 Amazon 目录"}</span>
      {pollError && <button className="btn-light" type="button" onClick={() => {setPollError(false);setError("");setPollRevision(value => value + 1);}}>继续读取</button>}
      <button className="btn-light" type="button" onClick={async () => {
        try { await apiRequest(`${jobPath}/${encodeURIComponent(job)}/cancel`, {method:"POST"});
          setPollError(false); setPollRevision(value => value + 1); }
        catch (error) { setError(opportunityError(error, "取消未确认，可继续查看任务。")); }
      }}>取消任务</button>
    </div>}
    {error && <p role="alert" className="my-3 text-sm text-red-700">{error}</p>}

    {catalog && <>
      <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">Amazon 目录结果</h2>
          <p className="text-xs text-slate-600">{rows.length}/{catalog.products.length} 件 · 目录观测 {catalog.observed_at?.slice(0, 10) || "日期未提供"}{catalog.cache_hit ? " · 已缓存" : ""} · 目录顺序</p>
        </div>
        <div className="flex gap-2">
          <button type="button" className="app-icon-button" aria-label="列表显示" aria-pressed={layout === "table"} onClick={() => setLayout("table")}><List size={17}/></button>
          <button type="button" className="app-icon-button" aria-label="大图显示" aria-pressed={layout === "grid"} onClick={() => setLayout("grid")}><Grid2X2 size={17}/></button>
        </div>
      </div>
      <div className="my-3 flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
        <input type="search" aria-label="筛选品牌" placeholder="筛选品牌" className="field w-44" value={brand} onChange={(event) => setBrand(event.target.value)} />
        <label className="flex items-center gap-2"><input type="checkbox" checked={onlyPhotos} onChange={(event) => setOnlyPhotos(event.target.checked)} />有原图</label>
        <label className="flex items-center gap-2"><input type="checkbox" checked={onlyDimensions} onChange={(event) => setOnlyDimensions(event.target.checked)} />有尺寸记录</label>
        <button type="button" className="text-primary-700 underline" onClick={saveFilters}>保存筛选条件</button>
        {savedFilters && <button type="button" className="text-primary-700 underline" onClick={() => {
          setBrand(savedFilters.brand); setOnlyPhotos(savedFilters.photos); setOnlyDimensions(savedFilters.dimensions);
          setFilterNotice("已应用上次保存的条件");
        }}>使用我的筛选</button>}
        {filterNotice && <span role="status" className="text-xs text-slate-600">{filterNotice}</span>}
      </div>
      {!rows.length && <p className="border-t border-slate-200 py-6 text-sm text-slate-600">{catalog.products.length ? "当前筛选没有商品。" : "Amazon 目录没有返回匹配商品。"}</p>}
      {rows.length > 0 && (layout === "grid" ? <ul className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {rows.map(row => <li key={row.asin} className="rounded-lg border border-slate-200 p-3">
          <label className="flex cursor-pointer flex-col gap-2">
            {renderProduct(row, true)}
            <span className="flex items-center gap-2 text-xs"><input type="checkbox" aria-label={`选择 ${row.asin}`} checked={selection.includes(row.asin)} onChange={() => toggle(row.asin)} />加入机会</span>
          </label>
        </li>)}
      </ul> : <div className="reference-table-scroll">
        <table className="reference-table">
          <thead><tr><th scope="col">商品 / ASIN</th><th scope="col">尺寸资料</th><th scope="col">选入</th></tr></thead>
          <tbody>{rows.map(row => <tr key={row.asin} data-active={selection.includes(row.asin)}>
            <td><div className="flex items-center gap-3">{renderProduct(row)}</div></td>
            <td>{row.dimensions?.length ? "有记录" : "待核对"}</td>
            <td><input type="checkbox" aria-label={`选择 ${row.asin}`} checked={selection.includes(row.asin)} onChange={() => toggle(row.asin)} /></td>
          </tr>)}</tbody>
        </table>
      </div>)}
    </>}

    {reports && <section className="mt-4 border-b border-slate-200">
      <h2 className="text-lg font-semibold">匹配的市场报告</h2>
      {!reports.length && <p className="my-4 text-sm text-slate-600">暂无此关键词的已导入报告。</p>}
      {reports.map(report => <div key={report.import_id} className="border-t border-slate-200 py-3">
        <p className="font-medium">{report.display_name}</p>
        <p className="text-xs text-slate-600">{report.report_date?.slice(0, 10)} · {report.data_mode === "observed" ? "声明为观察数据" : report.data_mode === "estimated" ? "估算资料" : "来源方法未知"}</p>
        {!report.available_metrics.length && <p className="mt-1 text-xs text-slate-600">此报告没有可绑定的需求指标。</p>}
        {report.available_metrics.map(item => <label key={item.metric_id} className="mt-2 flex items-center gap-2 text-sm">
          <input type="radio" name="report-metric" checked={metric?.import_id === report.import_id && metric?.metric_id === item.metric_id}
            onChange={() => setMetric({import_id: report.import_id, metric_id: item.metric_id})} />
          {metricNames[item.metric] || item.metric} · {item.unit === "ratio" ? `${(item.value * 100).toFixed(1)}%` : item.value} · {item.period || "周期未提供"}
        </label>)}
      </div>)}
    </section>}

    {(selection.length > 0 || metric) && <div className="sticky bottom-0 mt-4 flex flex-wrap items-end gap-3 border-y border-slate-200 bg-white py-3">
      <span role="status" className="mr-auto self-center text-sm font-medium">{metric ? "已选 1 项报告指标" : `已选 ${selection.length} 件商品`}</span>
      <label className="w-56 max-w-full text-xs text-slate-600">产品中文名（选填）
        <input className="field mt-1" value={name} onChange={(event) => setName(event.target.value)} maxLength={200} />
      </label>
      <button type="button" className="btn-dark" disabled={!!busy} onClick={save}>{busy === "create" ? "保存中…" : "保存为机会"}</button>
    </div>}
  </section>;
}
