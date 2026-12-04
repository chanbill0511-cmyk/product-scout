"use client";

import { useEffect, useRef, useState } from "react";
import { Grid2X2, List, Search, Sparkles } from "lucide-react";
import { useRouter } from "next/navigation";
import { apiRequest } from "@/lib/api";
import ProductImage from "@/components/product/ProductImage";
import CatalogPreview, { catalogQuantity, catalogRanks } from "@/components/candidate/CatalogPreview";
import DiscoverySelection from "@/components/candidate/DiscoverySelection";
import MultiKeywordDiscovery, { type MultiKeywordActions } from "@/components/candidate/MultiKeywordDiscovery";
import KeywordInspiration, { inspirationPanelId } from "@/components/candidate/KeywordInspiration";
import { keywordList } from "@/lib/multiKeywordScreen";
import { CatalogOfficialReview } from "@/components/candidate/OfficialReviewPanel";

import { Catalog, jobPath, opportunityError, ResultRow, useDiscoveryJob } from "@/lib/useDiscoveryJob";
import { useCatalogPreviewMetrics } from "@/lib/catalogPreviewMetrics";
export { opportunityError } from "@/lib/useDiscoveryJob";

type Metric = { metric_id: string; metric: string; value: number; unit: string; period?: string; source_type: string };
type Report = { import_id: string; display_name: string; report_date: string; data_mode: string; available_metrics: Metric[] };
type CatalogBatch = { kind: "catalog"; jobId: string; catalog: Catalog; keyword: string; identifierOnly: boolean };
type ReportBatch = { kind: "report"; keyword: string; reports: Report[] };
type Draft = { kind: "catalog"; batch: CatalogBatch; asins: string[] }
  | { kind: "report"; batch: ReportBatch; importId: string; metricId: string; label: string };
const filterKey = "productscout.discovery.filters.v1";
const jobKey = "productscout.discovery.job.v1";
type Filters = { brand: string; photos: boolean; dimensions: boolean };
function migrateDiscoverySession(input: unknown) {
  const value = input as { keyword?: unknown; asins?: unknown } | null;
  if (!value || typeof value.keyword !== "string" || !Array.isArray(value.asins) || value.asins.some(asin => typeof asin !== "string")) return null;
  return { keyword: value.keyword, asins: value.asins as string[] };
}
const metricNames: Record<string, string> = { SEARCH_VOLUME: "搜索量", UNITS_SOLD: "销量", CONVERSION_RATE: "转化率", SEARCH_FREQUENCY_RANK: "搜索频率排名", TOP_ASIN_CLICK_SHARE: "头部 ASIN 点击占比" };

export default function OpportunityDiscovery({ initialKeyword = "", onSaved }: { initialKeyword?: string; onSaved?: () => void }) {
  const router = useRouter();
  const [mode, setMode] = useState<"keyword" | "multi" | "asin" | "report">("keyword");
  const multi = useRef<MultiKeywordActions>(null);
  const [multiInput, setMultiInput] = useState(initialKeyword);
  const [inspirationOpen, setInspirationOpen] = useState(false);
  const [inspirationSeed, setInspirationSeed] = useState("");
  const [multiBusy, setMultiBusy] = useState(false);
  const [keyword, setKeyword] = useState(initialKeyword);
  const [asins, setAsins] = useState("");
  const [results, setResults] = useState<CatalogBatch | ReportBatch | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [layout, setLayout] = useState<"table" | "grid">("table");
  const [activeAsin, setActiveAsin] = useState("");
  const [review, setReview] = useState<{ jobId: string; asin: string }>();
  const reviewDialog = useRef<HTMLDialogElement>(null);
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
  const lookup = useDiscoveryJob<{ keyword: string; asins: string[] }>(jobKey, jobPath, migrateDiscoverySession);
  const { restoredBody, completed } = lookup;
  const retry = useRef<{ body: string; request: string } | null>(null);
  const searching = busy === "search" || lookup.busy;

  useEffect(() => {
    if (!restoredBody) return;
    if (initialKeyword && restoredBody.keyword !== initialKeyword) { lookup.clear(); return; }
    setKeyword(restoredBody.keyword);
    setAsins(restoredBody.asins.join(" "));
    if (restoredBody.asins.length) setMode("asin");
  }, [restoredBody, initialKeyword]);

  useEffect(() => {
    if (!completed?.catalog || completed.status !== "succeeded") return;
    setResults({ kind: "catalog", jobId: completed.job_id, catalog: completed.catalog,
      keyword: completed.scope.keyword, identifierOnly: completed.parameters?.identifier_only === true });
    setActiveAsin("");
  }, [completed]);
  useEffect(() => {
    if (review && !reviewDialog.current?.open) reviewDialog.current?.showModal();
  }, [review]);
  const batch = results?.kind === "catalog" ? results : null;
  const catalog = batch?.catalog;
  const reportBatch = results?.kind === "report" ? results : null;
  const selection = draft?.kind === "catalog" && draft.batch === batch ? draft.asins : [];
  const fromOtherBatch = !!draft && draft.batch !== results;

  function removeFromDraft(asin: string) {
    setError("");
    setDraft(previous => {
      if (previous?.kind !== "catalog") return previous;
      const next = previous.asins.filter(item => item !== asin);
      return next.length ? { ...previous, asins: next } : null;
    });
  }

  function canSelect() {
    if (busy === "create") return false;
    if (fromOtherBatch) {
      setError("已有上一批的选中项。请保存或清空已选清单，再选入本批商品或报告。");
      return false;
    }
    setError("");
    return true;
  }

  function toggle(asin: string) {
    if (!batch || !canSelect()) return;
    if (selection.includes(asin)) removeFromDraft(asin);
    else setDraft({ kind: "catalog", batch, asins: [...selection, asin] });
  }

  function toggleInspiration() {
    if (!inspirationOpen) {
      const words = mode === "multi" ? keywordList(multiInput) : keywordList(keyword);
      setInspirationSeed(words.length === 1 ? words[0].slice(0, 200) : "");
    }
    setInspirationOpen(!inspirationOpen);
  }

  function searchInspiredWord(word: string, keepOpen = false) {
    if (busy || lookup.busy || multi.current?.busy()) return;
    setError("");
    setKeyword(word);
    setMode("keyword");
    if (!keepOpen) setInspirationOpen(false);
    void lookup.start({keyword: word, asins: []});
  }

  function searchInspiredGroup(words: string[], append = false) {
    if (busy || lookup.busy || !multi.current || multi.current.busy()) return;
    const single = batch && !batch.identifierOnly && batch.catalog.result_id ? batch : null;
    const includeSingle = append && mode === "keyword" ? single?.keyword || keyword.trim() : "";
    setMode("multi");
    setError("");
    if (multi.current.search(keywordList([includeSingle, ...words].join("\n")), {
      append: append && mode === "multi",
      seed: single ? {keyword: single.keyword, catalogId: single.jobId} : undefined,
    })) setInspirationOpen(false);
  }

  function addInspiredDraft(words: string[]) {
    const previous = mode === "multi" ? multiInput : [multiInput, keyword].join("\n");
    const next = keywordList([previous, ...words].join("\n"));
    if (next.length > 6) {
      setError("待查列表最多 6 个关键词。请先移除部分关键词。");
      return false;
    }
    setError("");
    setMultiInput(next.join("\n"));
    setMode("multi");
    setInspirationOpen(false);
    return true;
  }

  const inspirationButton = <button type="button" className="btn-light" aria-expanded={inspirationOpen}
    aria-controls={inspirationOpen ? inspirationPanelId : undefined} onClick={toggleInspiration}>
    <Sparkles size={16} aria-hidden="true" />灵感
  </button>;
  const inspirationPanel = inspirationOpen && <KeywordInspiration initialSeed={inspirationSeed}
    revision={batch?.jobId || ""} disabled={!!busy || lookup.busy || multiBusy}
    canAppend={mode === "multi" ? !!keywordList(multiInput).length : !!batch && !batch.identifierOnly}
    onSingle={searchInspiredWord} onGroup={searchInspiredGroup} onDraft={addInspiredDraft} />;

  async function search(event: React.FormEvent) {
    event.preventDefault();
    const seed = mode === "asin" ? "" : keyword.trim();
    const identifiers = mode === "asin" ? [...new Set(asins.trim().toUpperCase().split(/[\s,，]+/).filter(Boolean))] : [];
    if ((mode !== "asin" && !seed) || busy || lookup.busy) return;
    if (mode === "asin" && (!identifiers.length || identifiers.length > 20 || identifiers.some(id => !/^[A-Z0-9]{10}$/.test(id)))) {
      setError("输入 1–20 个 10 位 ASIN，以空格或逗号分隔。");
      return;
    }
    setError("");
    if (mode !== "report") {
      await lookup.start({ keyword: seed, asins: identifiers });
      return;
    }
    setBusy("search");
    try {
      const data = await apiRequest<{reports: Report[]}>(`/api/v1/opportunities/discover/reports?${new URLSearchParams({keyword: seed})}`);
      setResults({ kind: "report", keyword: seed, reports: data.reports });
      setActiveAsin("");
    } catch (error) {
      setError(opportunityError(error, "查询未完成，请稍后重试。"));
    } finally { setBusy(""); }
  }

  async function save(name: string, background: string) {
    if (!draft || busy || lookup.busy) return "请在查询结束后保存已选项。";
    const chosen = draft.kind === "catalog"
      ? { kind: "catalog", result_id: draft.batch.catalog.result_id, discovery_job_id: draft.batch.jobId, asins: draft.asins }
      : { kind: "report", import_id: draft.importId, metric_id: draft.metricId };
    const context = draft.kind === "catalog" && draft.batch.identifierOnly
      ? background.trim() || draft.asins[0] : draft.batch.keyword;
    const data = { keyword: context, name_zh: name.trim() || null, selection: chosen };
    const body = JSON.stringify(data);
    if (retry.current?.body !== body) retry.current = { body, request: crypto.randomUUID() };
    setBusy("create");
    setError("");
    try {
      const result = await apiRequest<{opportunity: {opportunity_id: string}}>("/api/v1/opportunities", {
        method: "POST", body: JSON.stringify({ ...data, request_id: retry.current.request }),
      });
      router.push(`/opportunities/${result.opportunity.opportunity_id}?workspace=references`);
      lookup.clear();
    } catch (error) {
      setBusy("");
      return opportunityError(error, "保存未确认，可使用相同选择重试。");
    }
  }

  const rows = (catalog?.products || []).filter(row =>
    (!onlyPhotos || !!row.main_image_url) && (!onlyDimensions || !!row.dimensions?.length)
    && (!brand.trim() || (row.brand || "").toLowerCase().includes(brand.trim().toLowerCase())));
  const activeRow = rows.find(row => row.asin === activeAsin);
  const previewPath = activeRow && batch ? `${jobPath}/${batch.jobId}/asins/${activeRow.asin}` : "";
  const metrics = useCatalogPreviewMetrics(previewPath);
  const preview = activeRow && <CatalogPreview row={activeRow} observedAt={catalog?.observed_at || ""}
    selected={selection.includes(activeRow.asin)} onSelect={() => toggle(activeRow.asin)}
    metrics={previewPath ? metrics : undefined}
    onReviews={batch ? () => setReview({ jobId: batch.jobId, asin: activeRow.asin }) : undefined} />;
  const draftRows = draft?.kind === "catalog" ? draft.asins.flatMap(asin => {
    const row = draft.batch.catalog.products.find(product => product.asin === asin);
    return row ? [row] : [];
  }) : [];
  const hiddenCount = draftRows.filter(row => !rows.some(visible => visible.asin === row.asin)).length;
  const renderProduct = (row: ResultRow, grid = false) => {
    const facts = [catalogQuantity(row), catalogRanks(row)[0]].filter(Boolean).join(" · ");
    return <>
      <ProductImage source="amazon" url={row.main_image_url} title={row.title || row.asin} className={grid ? "mx-auto aspect-square h-40 w-full" : "h-14 w-14"} detail={grid} />
      <span className="min-w-0 flex-1">
        <span className="block break-words text-sm font-medium">{row.title || row.asin}</span>
        <span className="mt-1 block text-xs text-slate-600">{row.asin}{row.brand ? ` · ${row.brand}` : ""}</span>
        {facts && <span className="mt-1 block text-xs text-slate-600">{facts}</span>}
      </span>
    </>;
  };

  return <section aria-label="发现商品" className="mt-5">
      <div className="flex flex-wrap gap-2" aria-label="查询方式">
        {([["keyword", "关键词"], ["multi", "多个关键词"], ["asin", "按 ASIN"], ["report", "已导入报告"]] as const).map(([key, label]) =>
          <button key={key} type="button" disabled={!!busy || lookup.busy} aria-pressed={mode === key} className={mode === key ? "btn-dark" : "btn-light"}
            onClick={() => {
              if (key === "multi" && !multiInput.trim()) setMultiInput(keyword);
              setMode(key); setError("");
            }}>{label}</button>)}
      </div>
    <div className="mt-4" hidden={mode !== "multi"}>
      <MultiKeywordDiscovery ref={multi} initialKeyword={initialKeyword} input={multiInput} onInput={setMultiInput} onBusyChange={setMultiBusy}
        onSaved={onSaved} onReviews={(jobId, asin) => setReview({ jobId, asin })}
        inspirationButton={mode === "multi" ? inspirationButton : undefined}
        inspirationPanel={mode === "multi" ? inspirationPanel : undefined} />
      {mode === "multi" && error && <p role="alert" className="mt-2 text-sm text-red-700">{error}</p>}
    </div>
    <div hidden={mode === "multi"}>
    <form className="border-b border-slate-200 pb-5" onSubmit={search}>
      <div className="mt-4 flex flex-wrap items-end gap-3">
        {mode !== "asin" && <label className={`min-w-48 flex-1 text-sm ${mode === "keyword" ? "basis-full sm:basis-auto" : ""}`}>美国市场关键词
          <input className="field mt-1" value={keyword} required maxLength={200} disabled={!!busy || lookup.busy}
            placeholder="例如 trailer side marker light" onChange={(event) => { setKeyword(event.target.value); setError(""); }} />
        </label>}
        {mode === "asin" && <label className="min-w-48 flex-1 text-sm">商品 ASIN
          <input className="field mt-1" value={asins} required disabled={!!busy || lookup.busy} placeholder="支持批量粘贴"
            onChange={(event) => { setAsins(event.target.value); setError(""); }} />
        </label>}
        <button type="submit" className="btn-dark inline-flex items-center gap-2" disabled={!!busy || lookup.busy}>
          <Search size={16} aria-hidden />{searching ? "查询中…" : mode === "report" ? "查找报告" : "查询目录"}
        </button>
        {mode === "keyword" && inspirationButton}
      </div>
    </form>
    {mode === "keyword" && inspirationPanel}
    {lookup.job && <div role="status" className="mt-3 flex flex-wrap items-center gap-3 text-sm text-slate-700">
      <span>{lookup.pollError ? "任务进度暂不可读" : lookup.status === "queued" ? "等待 Amazon 查询" : "正在读取 Amazon 目录"}</span>
      {lookup.pollError && <button className="btn-light" type="button" onClick={lookup.resume}>继续读取</button>}
      <button className="btn-light" type="button" onClick={lookup.cancel}>取消任务</button>
    </div>}
    {(error || lookup.error) && <p role="alert" className="my-3 text-sm text-red-700">{error || lookup.error}</p>}
    {searching && results && <p className="mt-3 text-xs text-slate-600">查询期间继续显示上一批结果。</p>}

    {catalog && batch && <>
      <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">Amazon 目录结果</h2>
          <p className="break-words text-xs text-slate-600">{batch.identifierOnly ? "按 ASIN 查询" : batch.keyword} · {rows.length}/{catalog.products.length} 件 · 目录观测 {catalog.observed_at?.slice(0, 10) || "日期未提供"}{catalog.cache_hit ? " · 已缓存" : ""} · 目录顺序</p>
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
      {!rows.length && <div className="flex flex-wrap items-center gap-3 border-t border-slate-200 py-6 text-sm text-slate-600">
        <span>{catalog.products.length ? "当前筛选没有商品。" : "Amazon 目录没有返回匹配商品。"}</span>
        {catalog.products.length > 0 && <button className="text-primary-700 underline" type="button"
          onClick={() => { setBrand(""); setOnlyPhotos(false); setOnlyDimensions(false); }}>清除筛选</button>}
      </div>}
      {rows.length > 0 && <div className={`grid items-start gap-4 ${activeRow ? "lg:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]" : ""}`}>
        <ul className={layout === "grid" ? "grid grid-cols-2 gap-3 lg:grid-cols-3" : "min-w-0 divide-y divide-slate-200 rounded-lg border border-slate-200"}>
          {rows.map(row => <li key={row.asin} className={`min-w-0 p-3 ${layout === "grid" ? "rounded-lg border border-slate-200" : ""} ${activeAsin === row.asin ? `bg-teal-50 ${layout === "grid" ? "col-span-2 lg:col-span-1" : ""}` : ""}`}>
            <div className={layout === "grid" ? "space-y-2" : "flex items-center gap-3"}>
              <button type="button" aria-label={`查看商品概况 ${row.title && row.title !== row.asin ? `${row.title} · ` : ""}${row.asin}`} aria-expanded={activeAsin === row.asin}
                className={`min-w-0 flex-1 text-left hover:text-teal-800 ${layout === "grid" ? "flex w-full flex-col gap-2" : "flex items-center gap-3"}`}
                onClick={() => setActiveAsin(current => current === row.asin ? "" : row.asin)}>{renderProduct(row, layout === "grid")}</button>
              <label className="flex shrink-0 items-center gap-2 text-xs text-slate-700">
                <input type="checkbox" aria-label={`选择 ${row.title && row.title !== row.asin ? `${row.title} · ` : ""}${row.asin}`}
                  checked={selection.includes(row.asin)} onChange={() => toggle(row.asin)} />
                <span className={layout === "grid" ? "" : "hidden sm:inline"}>选入</span>
              </label>
            </div>
            {activeAsin === row.asin && <div className="mt-3 lg:hidden">{preview}</div>}
          </li>)}
        </ul>
        {preview && <aside className="sticky top-20 hidden max-h-[calc(100dvh-6rem)] min-w-0 overflow-y-auto lg:block">{preview}</aside>}
      </div>}
    </>}
    {reportBatch && <section className="mt-4 border-b border-slate-200">
      <h2 className="text-lg font-semibold">匹配的市场报告</h2>
      <p className="mb-2 break-words text-xs text-slate-600">{reportBatch.keyword}</p>
      {!reportBatch.reports.length && <p className="my-4 text-sm text-slate-600">暂无此关键词的已导入报告。</p>}
      {reportBatch.reports.map(report => <div key={report.import_id} className="border-t border-slate-200 py-3">
        <p className="font-medium">{report.display_name}</p>
        <p className="text-xs text-slate-600">{report.report_date?.slice(0, 10)} · {report.data_mode === "observed" ? "声明为观察数据" : report.data_mode === "estimated" ? "估算资料" : "来源方法未知"}</p>
        {!report.available_metrics.length && <p className="mt-1 text-xs text-slate-600">此报告没有可绑定的需求指标。</p>}
        {report.available_metrics.map(item => <label key={item.metric_id} className="mt-2 flex items-center gap-2 text-sm">
          <input type="radio" name="report-metric" checked={draft?.kind === "report" && draft.batch === reportBatch
            && draft.importId === report.import_id && draft.metricId === item.metric_id}
            onChange={() => {
              if (canSelect()) setDraft({ kind: "report", batch: reportBatch, importId: report.import_id,
                metricId: item.metric_id, label: `${report.display_name} · ${metricNames[item.metric] || item.metric}` });
            }} />
          {metricNames[item.metric] || item.metric} · {item.unit === "ratio" ? `${(item.value * 100).toFixed(1)}%` : item.value} · {item.period || "周期未提供"}
        </label>)}
      </div>)}
    </section>}

    {draft && <DiscoverySelection rows={draftRows} report={draft.kind === "report" ? draft.label : undefined}
      jobId={draft.kind === "catalog" ? draft.batch.jobId : undefined}
      identifierOnly={draft.kind === "catalog" && draft.batch.identifierOnly}
      source={draft.kind === "catalog" && draft.batch.identifierOnly ? "按 ASIN 查询" : draft.batch.keyword}
      hiddenCount={hiddenCount} fromOtherBatch={fromOtherBatch} busy={!!busy || lookup.busy}
      onRemove={removeFromDraft} onClear={() => { setDraft(null); setError(""); }} onSave={save} />}
    </div>
    {review && <dialog ref={reviewDialog} aria-label="商品评论研究"
      className="max-h-[90dvh] w-[min(95vw,42rem)] overflow-y-auto rounded-xl bg-white p-0 shadow-xl backdrop:bg-slate-950/35"
      onCancel={event => { event.preventDefault(); setReview(undefined); }}>
      <CatalogOfficialReview key={`${review.jobId}:${review.asin}`} catalogJob={review.jobId} asin={review.asin} onClose={() => setReview(undefined)} />
    </dialog>}
  </section>;
}
