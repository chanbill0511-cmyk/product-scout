"use client";

import { forwardRef, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import Link from "next/link";
import CatalogPreview from "@/components/candidate/CatalogPreview";
import ProductImage from "@/components/product/ProductImage";
import { ApiError, apiRequest } from "@/lib/api";
import { jobPath, opportunityError, type Catalog, type DiscoveryJob } from "@/lib/useDiscoveryJob";
import { useCatalogPreviewMetrics } from "@/lib/catalogPreviewMetrics";
import { currentPrice, matchesPrice, priceBounds } from "@/lib/opportunityPool";
import type { PoolReference, PoolResult } from "@/lib/opportunityPoolTypes";
import { discoveryBatches, keywordList, packageTier, priceScreen } from "@/lib/multiKeywordScreen";

type Batch = {
  keyword: string; catalogId?: string; catalogRequest?: string; result?: PoolResult;
  pricingIds?: string[]; pendingPricing?: string; priceRequest?: string; done?: boolean; error?: string; retryAt?: string;
};
type PageObservation = {
  captured_at: string;
  amazon_badge: {asin: string; label: string | null; regular_price_usd: number | null; member_price_usd: number | null; promo_price_usd: number | null};
};
function coverage(result?: PoolResult) {
  if (!result) return "查询完成";
  const rows = references(result);
  const states = rows.map(row => currentPrice(row.price, Date.now()).state);
  const priced = states.filter(state => state === "observed").length;
  const empty = states.filter(state => state === "no_price").length;
  return `已查 ${rows.length} 件 · 有效报价 ${priced} 件` +
    (empty ? ` · 无新品报价 ${empty} 件` : "") +
    (priced + empty < rows.length ? ` · 待补 ${rows.length - priced - empty} 件` : "");
}
const sessionKey = "productscout.multi-discovery.v1";
const money = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const errors: Record<string, string> = {
  HTTP_429: "报价限流，可重试",
  HTTP_403: "暂无报价权限",
  TIMEOUT: "报价超时，可重试",
  INTEGRATION_BUDGET_EXHAUSTED: "今日额度已用完",
  DISCOVERY_EXPIRED: "目录已过期",
};
const sourceLabels: Record<string, string> = {
  unqueried: "待查报价", historical: "历史报价", no_price: "无可用新品报价", unavailable: "报价暂不可用",
};
const tiers = { unknown: "规格待补", standard_small: "小号标准", standard_large: "大号标准", oversize: "超标准尺寸" };

function pause(signal: AbortSignal) {
  return new Promise<void>(resolve => {
    const finish = () => { clearTimeout(timer); signal.removeEventListener("abort", finish); resolve(); };
    const timer = setTimeout(finish, 1000);
    signal.addEventListener("abort", finish, { once: true });
  });
}

async function waitForJob(id: string, signal: AbortSignal, onRetry?: (at?: string) => void) {
  let retryAt: string | undefined;
  while (!signal.aborted) {
    const task = await apiRequest<DiscoveryJob>(`${jobPath}/${id}`, { signal });
    const next = task.status === "queued" ? task.retry_not_before || undefined : undefined;
    if (next !== retryAt) { retryAt = next; onRetry?.(next); }
    if (task.status !== "queued" && task.status !== "running") return task;
    await pause(signal);
  }
  throw new DOMException("查询已取消", "AbortError");
}

const references = (result: PoolResult) => [...new Map(
  result.groups.flatMap(group => group.references.filter(row => !row.is_parent).map(row => [row.asin, row] as const)),
).values()];

type CatalogSeed = { keyword: string; catalogId: string };

export type MultiKeywordActions = {
  search: (terms: string[], options: { append?: boolean; seed?: CatalogSeed }) => boolean;
  busy: () => boolean;
};

type Props = {
  initialKeyword: string;
  input: string;
  onInput: (value: string) => void;
  onBusyChange: (value: boolean) => void;
  onSaved?: () => void;
  onReviews: (jobId: string, asin: string) => void;
  inspirationButton?: ReactNode;
  inspirationPanel?: ReactNode;
};

const staleCatalog = new Set(["DISCOVERY_EXPIRED", "CREDENTIAL_SCOPE_CHANGED", "RESEARCH_JOB_NOT_FOUND"]);
const MultiKeywordDiscovery = forwardRef<MultiKeywordActions, Props>(function MultiKeywordDiscovery(
  { initialKeyword, input, onInput, onBusyChange, onSaved, onReviews, inspirationButton, inspirationPanel }, ref,
) {
  const [batches, setBatches] = useState<Batch[]>([]);
  const [min, setMin] = useState("19.90");
  const [max, setMax] = useState("30");
  const [standard, setStandard] = useState(true);
  const [pending, setPending] = useState(false);
  const [running, setRunning] = useState("");
  const [saving, setSaving] = useState("");
  const [error, setError] = useState("");
  const [saved, setSaved] = useState<Record<string, string>>({});
  const [observing, setObserving] = useState("");
  const [activeAsin, setActiveAsin] = useState("");
  const [previewCatalog, setPreviewCatalog] = useState<{ jobId: string; catalog?: Catalog; error?: string }>();
  const previewTrigger = useRef<HTMLButtonElement>(null);
  const inlinePreview = useRef<HTMLDivElement>(null);
  const sidePreview = useRef<HTMLElement>(null);
  const controller = useRef<AbortController | null>(null);
  const saveLock = useRef(false);
  const saveBodies = useRef<Record<string, string>>({});

  useEffect(() => {
    try {
      const previous = JSON.parse(sessionStorage.getItem(sessionKey) || "null");
      if (previous && typeof previous.input === "string" && Array.isArray(previous.batches)) {
        if (!initialKeyword) onInput(previous.input);
        setBatches(previous.batches); setSaved(previous.saved || {});
        if (typeof previous.min === "string") setMin(previous.min);
        if (typeof previous.max === "string") setMax(previous.max);
        if (typeof previous.standard === "boolean") setStandard(previous.standard);
        if (typeof previous.pending === "boolean") setPending(previous.pending);
        saveBodies.current = previous.saveBodies || {};
      }
    } catch { /* The workspace can run without session storage. */ }
    return () => controller.current?.abort();
  }, [initialKeyword, onInput]);

  function remember(value: Batch[], termInput = input, results = saved) {
    try { sessionStorage.setItem(sessionKey, JSON.stringify({ input: termInput, batches: value, saved: results, min, max, standard, pending, saveBodies: saveBodies.current })); }
    catch { /* State remains available in this tab. */ }
  }

  function start(keywords: string[], options: { retry?: boolean; reuse?: boolean; seed?: CatalogSeed } = {}) {
    if (controller.current || saveLock.current) return false;
    if (!keywords.length || keywords.length > 6 || keywords.some(word => word.length > 200)) {
      setError("输入 1–6 个关键词，每个最多 200 字。");
      return false;
    }
    if (!priceBounds({min, max, repeat: false}).valid) {
      setError("检查售价上下限。");
      return false;
    }
    setError("");
    const termInput = options.retry ? input : keywords.join("\n");
    if (!options.retry) onInput(termInput);
    const current = options.retry ? [...batches] : discoveryBatches(keywords, options.reuse ? batches : [], options.seed);
    void runBatches(current, termInput, !!options.retry);
    return true;
  }

  useImperativeHandle(ref, () => ({
    search(terms, { append, seed }) {
      const active = append ? [...batches.map(batch => batch.keyword), ...keywordList(input)] : [];
      return start(keywordList([...active, ...terms].join("\n")), {reuse: true, seed});
    },
    busy: () => !!controller.current || saveLock.current,
  }));

  async function runBatches(initial: Batch[], termInput: string, retry: boolean) {
    const abort = new AbortController();
    controller.current = abort;
    onBusyChange(true);
    const signal = abort.signal;
    let current = initial;
    function update(index: number, patch: Partial<Batch>) {
      current = current.map((batch, position) => position === index ? { ...batch, ...patch } : batch);
      if (!signal.aborted) setBatches(current);
      remember(current, termInput);
    }

    async function runBatch(index: number, batch: Batch) {
      let catalogId = batch.catalogId;
      if (!catalogId) {
        const request_id = batch.catalogRequest || crypto.randomUUID();
        update(index, {catalogRequest: request_id});
        const task = await apiRequest<DiscoveryJob>(jobPath, {
          method: "POST", signal, body: JSON.stringify({keyword: batch.keyword, asins: [], request_id}),
        });
        catalogId = task.job_id;
        update(index, {catalogId});
      }
      if (!batch.result) {
        const catalog = await waitForJob(catalogId, signal);
        if (catalog.status !== "succeeded" || !catalog.catalog) {
          // A transferred or restored job may have expired since the last render.
          const code = catalog.error_code || "";
          if (batch.catalogId && staleCatalog.has(code)) return false;
          update(index, {catalogId: undefined, catalogRequest: undefined,
            error: errors[code] || "目录查询未完成，可重试"});
          return true;
        }
      }

      const root = `${jobPath}/${catalogId}`;
      const ids = batch.pricingIds || [];
      const pool = (jobs: string[]) => apiRequest<PoolResult>(
        `${root}/pool?${new URLSearchParams(jobs.map(job => ["pricing_jobs", job]))}`, {signal});
      let result = await pool(ids);
      update(index, {result});
      const products = references(result).filter(row => ["unqueried", "unavailable", "historical"].includes(currentPrice(row.price, Date.now()).state));
      if (!products.length) {
        update(index, {done: true});
        return true;
      }
      let pricingId = batch.pendingPricing;
      if (!pricingId) {
        const request_id = batch.priceRequest || crypto.randomUUID();
        update(index, {priceRequest: request_id});
        const pricing = await apiRequest<DiscoveryJob>(`${root}/pricing`, {
          method: "POST", signal, body: JSON.stringify({asins: products.map(row => row.asin), request_id}),
        });
        pricingId = pricing.job_id;
        update(index, {pendingPricing: pricingId});
      }
      const priced = await waitForJob(pricingId, signal, retryAt => update(index, {retryAt}));
      const usable = ["partial", "succeeded", "failed"].includes(priced.status);
      const pricingIds = usable ? [...new Set([...ids, pricingId])].slice(-6) : ids;
      result = await pool(pricingIds);
      const incomplete = references(result).some(row => ["unavailable", "unqueried"].includes(row.price.state));
      update(index, {result, done: usable && !incomplete, pricingIds, pendingPricing: undefined, priceRequest: undefined,
        error: usable && !incomplete ? undefined : errors[priced.error_code || ""] || "部分或全部报价未取得，可重试"});
      return true;
    }

    setBatches(current);
    remember(current, termInput);
    try {
      for (const [index, planned] of initial.entries()) {
        if (signal.aborted) return;
        if (retry && planned.done) continue;
        setRunning(planned.keyword);
        update(index, {error: undefined, retryAt: undefined});
        for (let attempt = 0; attempt < 2; attempt++) {
          const batch = current[index];
          const reset = {catalogId: undefined, catalogRequest: undefined, result: undefined,
            pricingIds: undefined, pendingPricing: undefined, priceRequest: undefined, done: false};
          try {
            if (await runBatch(index, batch)) break;
          } catch (failure) {
            if (signal.aborted) return;
            const code = failure instanceof ApiError ? (failure.detail as {detail?: {code?: string}})?.detail?.code : undefined;
            if (!batch.catalogId || !code || !staleCatalog.has(code) || attempt > 0) {
              update(index, {error: opportunityError(failure, "本次查询未完成，可重试")});
              break;
            }
          }
          update(index, reset);
        }
      }
    } finally {
      controller.current = null;
      onBusyChange(false);
      setRunning("");
    }
  }

  async function save(row: PoolReference, batch: Batch, observation?: PageObservation) {
    if (!batch.result?.catalog_snapshot.result_id || saveLock.current || controller.current) return;
    const key = `${batch.catalogId}:${row.asin}`;
    saveLock.current = true;
    onBusyChange(true);
    setSaving(key);
    setError("");
    const body = saveBodies.current[key] ?? JSON.stringify({
      keyword: batch.result.query.keyword, request_id: `multi:${key}`,
      selection: {kind: "catalog", result_id: batch.result.catalog_snapshot.result_id, discovery_job_id: batch.catalogId,
        asins: [row.asin], ...(row.price.pricing_job_id ? {pricing_job_id: row.price.pricing_job_id} : {})},
      ...(observation ? {page_observation: observation} : {}),
    });
    saveBodies.current[key] = body;
    remember(batches);
    try {
      const result = await apiRequest<{opportunity: {opportunity_id: string}}>("/api/v1/opportunities", {
        method: "POST", body,
      });
      const next = { ...saved, [row.asin]: result.opportunity.opportunity_id };
      delete saveBodies.current[key];
      setObserving("");
      setSaved(next);
      remember(batches, input, next);
      onSaved?.();
    } catch (failure) {
      setError(opportunityError(failure, "保存未确认，可对同一商品重试。"));
    } finally { saveLock.current = false; onBusyChange(false); setSaving(""); }
  }

  function saveObservation(event: FormEvent<HTMLFormElement>, row: PoolReference, batch: Batch) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const price = (name: string) => form.get(name) ? Number(form.get(name)) : null;
    const badge = { asin: row.asin, label: String(form.get("badge")).trim() || null,
      regular_price_usd: price("regular"), member_price_usd: price("member"), promo_price_usd: price("promo") };
    if (!badge.label && badge.regular_price_usd == null && badge.member_price_usd == null && badge.promo_price_usd == null) {
      setError("填写至少一个商品页价格或购买徽标。");
      return;
    }
    const captured = new Date(`${form.get("date")}T00:00:00`);
    if (!Number.isFinite(captured.getTime()) || captured.getTime() > Date.now()) {
      setError("观测日期须为今天或更早。");
      return;
    }
    void save(row, batch, {captured_at: captured.toISOString(), amazon_badge: badge});
  }

  const bounds = priceBounds({min, max, repeat: false});
  const now = Date.now();
  const unique = new Map<string, {row: PoolReference; batch: Batch; keywords: string[]}>();
  for (const batch of batches) {
    if (!batch.result) continue;
    for (const row of references(batch.result)) {
      const previous = unique.get(row.asin);
      const keywords = previous ? [...previous.keywords, batch.keyword] : [batch.keyword];
      if (!previous || (currentPrice(previous.row.price, now).state !== "observed" && currentPrice(row.price, now).state === "observed")
          || (!previous.row.price.offer_points_usd?.length && row.price.state === "historical" && row.price.offer_points_usd?.length)) {
        unique.set(row.asin, {row, batch, keywords});
      } else {
        previous.keywords = keywords;
      }
    }
  }
  const screened = [...unique.values()].map(entry => {
    const price = currentPrice(entry.row.price, now);
    const matches = (price.offer_points_usd || []).filter(value => matchesPrice([value], bounds));
    return {...entry, price, matches, tier: packageTier(entry.row.spec.package_dimensions_cm),
      outcome: priceScreen(entry.row, bounds, now)};
  });
  const visible = bounds.valid ? screened.filter(({tier, outcome, matches}) => (!standard || tier !== "oversize") &&
    ((outcome === "included" || matches.length > 0) && (!standard || tier !== "unknown") || pending && outcome !== "excluded")) : [];
  const historical = visible.filter(({price}) => price.state === "historical").length;
  const retryable = batches.some(batch => !batch.done);
  const active = visible.find(entry => entry.row.asin === activeAsin);
  const activeJobId = active?.batch.catalogId;
  const previewPath = active && activeJobId ? `${jobPath}/${activeJobId}/asins/${active.row.asin}` : "";
  const metrics = useCatalogPreviewMetrics(previewPath, false);

  useLayoutEffect(() => {
    const trigger = previewTrigger.current;
    previewTrigger.current = null;
    if (trigger && inlinePreview.current?.getClientRects().length) {
      // Removing the previous inline preview can move this row above the viewport.
      trigger.scrollIntoView({ block: "start", inline: "nearest" });
    }
    if (sidePreview.current) sidePreview.current.scrollTop = 0;
  }, [activeAsin]);

  useEffect(() => {
    if (!activeJobId) return;
    const abort = new AbortController();
    apiRequest<DiscoveryJob>(`${jobPath}/${activeJobId}`, { signal: abort.signal })
      .then(job => {
        if (abort.signal.aborted) return;
        setPreviewCatalog(job.catalog ? { jobId: activeJobId, catalog: job.catalog } : {
          jobId: activeJobId,
          error: job.error_code === "DISCOVERY_EXPIRED" ? "原目录已过期，重新查询可查看完整目录资料。" : "完整目录资料暂不可用。",
        });
      })
      .catch(failure => {
        if (!abort.signal.aborted) setPreviewCatalog({ jobId: activeJobId, error: opportunityError(failure, "完整目录资料暂不可用。") });
      });
    return () => abort.abort();
  }, [activeJobId]);

  const loadedCatalog = previewCatalog?.jobId === activeJobId ? previewCatalog : undefined;
  const preview = active && <>
    {loadedCatalog?.error && <p className="mb-2 text-xs text-slate-600" role="status">{loadedCatalog.error}</p>}
    <CatalogPreview row={loadedCatalog?.catalog?.products.find(row => row.asin === active.row.asin) ?? active.row}
      observedAt={active.row.observed_at} batchQuote={active.price} metrics={previewPath ? metrics : undefined}
      onReviews={activeJobId && !loadedCatalog?.error ? () => onReviews(activeJobId, active.row.asin) : undefined} />
  </>;
  return <div className="space-y-4">
    <form className="space-y-3 border-b border-slate-200 pb-4" onSubmit={event => { event.preventDefault(); start(keywordList(input)); }}>
      <label className="block text-sm font-medium">美国市场关键词（每行一个）
        <textarea className="field mt-1" rows={3} value={input} onChange={event => onInput(event.target.value)}
          disabled={!!running} placeholder={"vertical laptop stand\nexpandable tech organizer"} />
      </label>
      <div className="flex flex-wrap items-end gap-3">
        <label className="text-sm">最低套装价 USD<input className="field mt-1 w-32" type="number" min="0" step=".01" value={min} onChange={event => setMin(event.target.value)} /></label>
        <label className="text-sm">最高套装价 USD<input className="field mt-1 w-32" type="number" min="0" step=".01" value={max} onChange={event => setMax(event.target.value)} /></label>
        <button className="btn-dark" type="submit" disabled={!!running || !!saving}>查询并核价</button>
        {inspirationButton}
        {running && <button type="button" className="btn-light" onClick={() => controller.current?.abort()}>停止继续查询</button>}
        {!running && retryable && <button type="button" className="btn-light" onClick={() => start(batches.map(batch => batch.keyword), {retry: true})} disabled={!!saving}>重试未完成关键词</button>}
      </div>
      <div className="flex flex-wrap gap-4 text-sm text-slate-700">
        <label className="inline-flex gap-2"><input type="checkbox" checked={standard} onChange={event => setStandard(event.target.checked)} />仅保留 FBA 标准尺寸</label>
        <label className="inline-flex gap-2"><input type="checkbox" checked={pending} onChange={event => setPending(event.target.checked)} />显示待补报价或包装的商品</label>
      </div>
    </form>
    {inspirationPanel}
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
    {batches.length > 0 && <>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600" role="status">
        {batches.map(batch => <span key={batch.keyword}>{batch.keyword} · {batch.keyword === running ? (batch.retryAt
          ? `等待 Amazon 报价额度，预计 ${new Date(batch.retryAt).toLocaleTimeString("zh-CN")} 后自动继续`
          : batch.pendingPricing ? "后台核价中" : "查询目录中") :
          batch.error || (batch.done ? coverage(batch.result) : "等待查询")}</span>)}
      </div>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-lg font-semibold">跨词筛选结果</h2>
        <p className="text-xs text-slate-600">{visible.length}/{unique.size} 件 · 按 ASIN 去重{historical > 0 && ` · ${historical} 件历史报价待复核`}</p>
      </div>
      {visible.length === 0 && <p className="text-sm text-slate-600">当前没有满足筛选的商品。可显示待补项，查看还缺哪些依据。</p>}
      <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
      <ul className="min-w-0 divide-y divide-slate-200 border-y border-slate-200">
        {visible.map(({row, batch, tier, price, matches, keywords}) => {
          const values = price.offer_points_usd || [];
          const priceText = values.length ? money.format(Math.min(...values)) + (Math.min(...values) === Math.max(...values) ? "" : `–${money.format(Math.max(...values))}`) : "";
          const pack = row.spec.package_dimensions_cm;
          const size = pack?.length && pack.width && pack.height ? `${[pack.length, pack.width, pack.height].map(n => (n / 2.54).toFixed(1)).join(" × ")} in` : "尺寸未记录";
          return <li key={row.asin} className={`min-w-0 py-3 ${activeAsin === row.asin ? "bg-teal-50" : ""}`}>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <button type="button" aria-expanded={activeAsin === row.asin}
              aria-label={`查看商品概况 ${row.title ? `${row.title} · ` : ""}${row.asin}`}
              onClick={event => {
                const nextAsin = activeAsin === row.asin ? "" : row.asin;
                previewTrigger.current = nextAsin ? event.currentTarget : null;
                setActiveAsin(nextAsin);
              }}
              className="flex min-w-0 flex-1 basis-64 scroll-mt-20 flex-wrap items-center gap-x-4 gap-y-2 text-left hover:text-primary-700">
              <span className="flex min-w-0 flex-1 basis-48 items-center gap-4">
                <ProductImage source="amazon" url={row.main_image_url} title={row.title || row.asin} className="h-14 w-14" />
                <span className="min-w-0">
                  <span className="block break-words text-sm font-medium">{row.title || row.asin}</span>
                  <span className="mt-1 block break-words text-xs text-slate-600">{row.asin} · {keywords.join(" · ")}</span>
                </span>
              </span>
              <span className="min-w-28 text-xs">
                <span className="block font-semibold tabular-nums">{price.state === "observed" ? priceText : errors[price.error_code || ""] || sourceLabels[price.state]}{price.state === "historical" && priceText ? ` · ${priceText}` : ""}</span>
                {!!matches.length && bounds.active && <span className="mt-1 block font-medium tabular-nums">{price.state === "historical" ? "历史命中价" : "命中价"} {matches.map(value => money.format(value)).join("、")}</span>}
                {priceText && <span className="mt-1 block text-slate-600">新品报价样本 · 未含运费{price.observed_at && ` · ${new Date(price.observed_at).toLocaleString("zh-CN")}`}</span>}
                <span className="mt-1 block text-slate-600">{size}{pack?.weight_g ? ` · ${(pack.weight_g / 453.59237).toFixed(2)} lb` : ""} · {tiers[tier]}</span>
              </span>
            </button>
            {saved[row.asin] ? <Link className="btn-light" href={`/opportunities/${saved[row.asin]}`}>查看已保存</Link>
              : <div className="flex flex-wrap gap-2">
                <button type="button" className="btn-light" aria-label={`保存到我的机会 · ${row.asin}`} disabled={!!running || !!saving || !batch.result?.catalog_snapshot.result_id} onClick={() => void save(row, batch)}>
                  {saving === `${batch.catalogId}:${row.asin}` ? "保存中…" : "保存到我的机会"}</button>
                <button type="button" className="btn-light" aria-expanded={observing === row.asin}
                  disabled={!!running || !!saving || !batch.result?.catalog_snapshot.result_id || !!saveBodies.current[`${batch.catalogId}:${row.asin}`]}
                  onClick={() => setObserving(observing === row.asin ? "" : row.asin)}>补充原页观测</button>
              </div>}
            </div>
            {activeAsin === row.asin && <div ref={inlinePreview} className="mt-3 xl:hidden">{preview}</div>}
            {observing === row.asin && !saved[row.asin] && <form className="mt-2 w-full rounded-lg bg-slate-50 p-3" onSubmit={event => saveObservation(event, row, batch)}>
              <p className="mb-2 text-sm">填写 Amazon 商品页上实际看到的价格或徽标。</p>
              <fieldset disabled={!!running || !!saving || !!saveBodies.current[`${batch.catalogId}:${row.asin}`]} className="grid items-end gap-2 sm:grid-cols-3 lg:grid-cols-6">
                <label className="text-xs">观测日期<input className="field mt-1" name="date" type="date" required /></label>
                <label className="text-xs">近月购买徽标<input className="field mt-1" name="badge" maxLength={14} pattern="[1-9][0-9]{0,8}(\.[0-9]{1,2})?[KkMm]?\+" placeholder="500+" /></label>
                <label className="text-xs">普通价 USD<input className="field mt-1" name="regular" type="number" min=".01" step=".01" /></label>
                <label className="text-xs">Prime 价 USD<input className="field mt-1" name="member" type="number" min=".01" step=".01" /></label>
                <label className="text-xs">促销价 USD<input className="field mt-1" name="promo" type="number" min=".01" step=".01" /></label>
                <button className="btn-dark" type="submit">连同观测保存</button>
              </fieldset>
            </form>}
          </li>;
        })}
      </ul>
      {visible.length > 0 && <aside ref={sidePreview} className="sticky top-20 hidden max-h-[calc(100dvh-6rem)] min-w-0 overflow-y-auto xl:block">
        {preview || <p className="rounded-xl border border-slate-200 p-4 text-sm text-slate-600">选择商品查看概况</p>}
      </aside>}
      </div>
    </>}
  </div>;
});

export default MultiKeywordDiscovery;
