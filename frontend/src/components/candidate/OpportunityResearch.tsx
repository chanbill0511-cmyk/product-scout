"use client";
import { useEffect, useRef, useState } from "react";
import { apiRequest } from "@/lib/api";
import { formatOfficialTopicMetrics } from "@/lib/officialTopicMetrics";
import { groupOfficialTopics, officialEntityLabel, resolveOfficialTopicObservedAt } from "@/lib/officialTopicGroups";
import { sameOpportunityScope } from "@/lib/opportunityScope";
import { formatOfficialPricingSummary } from "@/lib/officialPricingSummary";
import ProductImage from "@/components/product/ProductImage";
import OfficialResearchDigest from "@/components/candidate/OfficialResearchDigest";
import { researchEvidenceAsinExcerpt } from "@/lib/officialResearchDigest";
const id = () => crypto.randomUUID();
const input = "field";
export default function Research({
  base,
  keyword,
  references,
  archived,
  researchScope,
  busy,
  write,
  onReload,
  topicSelections = [],
  selectedReferenceIds = [],
  onTopicSelect = () => {},
  entry,
}: {
  base: string;
  keyword: string;
  references: any[];
  archived: any[];
  researchScope?: any;
  busy: boolean;
  onReload: () => Promise<void>;
  write: (path: string, body: any, method?: string) => Promise<any>;
  topicSelections?: any[];
  selectedReferenceIds?: string[];
  onTopicSelect?: (selection: any) => void;
  entry?: { value: string } | null;
}) {
  const [jobs, setJobs] = useState<any[]>([]),
    [caps, setCaps] = useState<any[]>([]),
    [operation, setOperation] = useState("catalog_search"),
    [catalogAsin, setCatalogAsin] = useState(""),
    [selectedAsins, setSelectedAsins] = useState<string[]>([]),
    [result, setResult] = useState<any>(null),
    [resultJob, setResultJob] = useState(""),
    [requested, setRequested] = useState<Record<string, unknown>>(),
    [autoJob, setAutoJob] = useState(""),
    [evidenceFocus, setEvidenceFocus] = useState<{ snapshot: string; key: string; asin?: string }>(),
    [feePrice, setFeePrice] = useState(""),
    [feeShipping, setFeeShipping] = useState(""),
    [feeFulfillment, setFeeFulfillment] = useState("FBA"),
    [error, setError] = useState("");
  const feeQuoteId = useRef(id());
  const handledEntry = useRef<typeof entry>(null);
  const resultRequest = useRef(0);
  const resultPanel = useRef<HTMLDivElement>(null);
  const rawPanel = useRef<HTMLDetailsElement>(null);
  const [resultJump, setResultJump] = useState(0);

  function showArchived(record: any, reveal = false) {
    resultRequest.current++;
    setAutoJob("");
    setResultJob("");
    setRequested(undefined);
    setResult(record);
    setError("");
    if (reveal) setResultJump(previous => previous + 1);
  }
  useEffect(() => {
    if (!entry || handledEntry.current === entry) return;
    handledEntry.current = entry;
    setOperation("pricing");
    setError("");
    setResultJob("");
    setRequested(undefined);
    if (entry.value.startsWith("cover:")) {
      setOperation("catalog_search");
      setCatalogAsin(entry.value.slice(6));
      setResult(null);
    } else if (entry.value === "pricing") {
      setSelectedAsins(references.filter((item) => item.role === "direct" && sameOpportunityScope(item.scope, researchScope)).slice(0, 20).map((item) => item.asin));
      setResult(null);
    } else {
      const record = archived.find((item) => item.snapshot_id === entry.value && researchOperations.has(item.operation));
      if (record) setOperation(record.operation);
      showArchived(record || null);
    }
  }, [entry, references, archived, researchScope]);
  useEffect(() => {
    if (resultJump) resultPanel.current?.scrollIntoView({ block: "start" });
  }, [resultJump]);
  const load = async () => {
    try {
      const [j, c] = await Promise.all([
        apiRequest<{ jobs: any[] }>(base + "/research-jobs"),
        apiRequest<{ operations: any[] }>(base + "/research-capabilities"),
      ]);
      setJobs(j.jobs);
      setCaps(c.operations);
    } catch {
      setError("研究状态读取失败");
    }
  };
  useEffect(() => {
    void load();
  }, [base]);
  const active = jobs.some((j) => ["queued", "running"].includes(j.status));
  useEffect(() => {
    if (!active) return;
    let alive = true;
    const started = Date.now();
    const timer = window.setInterval(async () => {
      if (Date.now() - started >= 180000) {
        window.clearInterval(timer);
        if (alive) setError("任务仍在后台运行，可手动刷新状态。");
        return;
      }
      try {
        const x = await apiRequest<{ jobs: any[] }>(base + "/research-jobs");
        if (!alive) return;
        setJobs(x.jobs);
        if (!x.jobs.some((j) => ["queued", "running"].includes(j.status))) {
          window.clearInterval(timer);
          await onReload();
        }
      } catch {
        if (alive) setError("任务状态读取失败，可手动刷新。");
      }
    }, 3000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [base, active]);
  const read = async (job: any, reveal = true) => {
    if (reveal) setAutoJob("");
    const requestId = ++resultRequest.current;
    setError("");
    try {
      const x = await apiRequest<{ result: any }>(
        `${base}/research-jobs/${job.job_id}/result`,
      );
      if (requestId !== resultRequest.current) return;
      if (!x.result) {
        setError("尚无可读取结果");
        return;
      }
      setResult(x.result);
      setResultJob(job.job_id);
      setRequested(job.parameters ?? job.request?.parameters);
      if (reveal) setResultJump(previous => previous + 1);
    } catch {
      if (requestId === resultRequest.current) setError("尚无可读取结果");
    }
  };
  useEffect(() => {
    if (!autoJob) return;
    const job = jobs.find(item => item.job_id === autoJob);
    if (!job || ["queued", "running"].includes(job.status)) return;
    setAutoJob("");
    if (job.result_available || ["succeeded", "partial", "conflict"].includes(job.status)) void read(job, false);
    else if (job.status === "failed") setError("本次未取得可读的研究结果，可查看任务状态后重试。");
  }, [autoJob, jobs]);
  async function submit(parameters: unknown, selectedOperation = operation) {
    const x = await write("/research-jobs", { operation: selectedOperation, parameters });
    if (!x?.job?.job_id) return;
    resultRequest.current++;
    setAutoJob(x.job.job_id);
    setJobs(previous => [x.job, ...previous.filter(item => item.job_id !== x.job.job_id)]);
    await load();
  }
  function showEvidence(key: string, asin?: string) {
    const panel = rawPanel.current;
    const component = panel?.querySelector<HTMLDetailsElement>(`details[data-research-key="${CSS.escape(key)}"]`);
    if (!panel) return;
    setEvidenceFocus({ snapshot: result.snapshot_id, key, asin });
    panel.open = true;
    if (component) component.open = true;
    const target = (component || panel).querySelector("summary");
    target?.focus({ preventScroll: true });
    target?.scrollIntoView({ block: "start" });
  }
  const titles = new Map<string, string>(references
    .filter(item => item.title && sameOpportunityScope(item.scope, result?.scope))
    .map(item => [item.asin, item.title]));
  const historical = archived.filter(item => researchOperations.has(item.operation)).slice().reverse();
  return (
    <details id="opportunity-research" tabIndex={-1} className="scroll-mt-5 border-t pt-4">
      <summary className="cursor-pointer text-sm font-medium">官方研究</summary>
      <p className="mt-2 text-xs text-slate-500">
        官方资料不等于需求实测；部分结果仍可单独核对。
      </p>
      <label className="mt-3 block text-sm">
        研究操作
        <select
          className={input}
          value={operation}
          onChange={(e) => { setOperation(e.target.value); setError(""); }}
        >
          <option value="catalog_search">目录搜索</option>
          <option value="reference_enrichment">参考商品详情</option>
          <option value="pricing">价格信息</option>
          <option value="fees">费用估算</option>
          <option value="restrictions">上架限制</option>
        </select>
      </label>
      <p className="mt-1 text-xs text-slate-500">
        能力：
        {(
          {
            available: "接口可用",
            unconfigured: "未配置",
            unverified: "尚未验证",
            "object-restricted": "对象受限",
            error: "请求未完成",
            blocked: "已阻止",
          } as Record<string, string>
        )[caps.find((x) => x.operation === operation)?.status] || "未知"}
      </p>
      {operation === "catalog_search" && <label className="mt-3 block text-sm">
        商品 ASIN（选填）
        <input className="field" value={catalogAsin} maxLength={10} placeholder="留空时按机会关键词查询"
          onChange={(event) => { setCatalogAsin(event.target.value.toUpperCase()); setError(""); }} />
      </label>}
      {operation !== "catalog_search" && (
        <fieldset className="mt-3 rounded-lg border border-slate-200 p-3">
          <legend className="px-1 text-sm font-medium">本次研究对象</legend>
          <p className="mb-2 text-xs text-slate-500">仅勾选的参考商品会用于这次请求；方案引用选择保持独立。费用估算只支持一个 ASIN。</p>
          {references.filter((reference) => typeof reference.asin === "string" && reference.asin.trim()).length ? references.filter((reference) => typeof reference.asin === "string" && reference.asin.trim()).map((reference) => {
            const asin = String(reference.asin).trim().toUpperCase();
            const checked = selectedAsins.includes(asin);
            const refId = String(reference.reference_id || reference.id || "");
            return <label key={asin} className="flex items-center gap-2 py-1 text-sm"><input type="checkbox" checked={checked} onChange={(event) => { const selected=event.target.checked; setSelectedAsins((current) => selected ? [...new Set([...current, asin])] : current.filter((item) => item !== asin)); setError(""); }} />{asin}<span className="text-xs text-slate-500">{selectedReferenceIds.includes(refId) ? "用于方案" : "仅可研究"}</span></label>;
          }) : <p className="text-xs text-slate-600">当前没有可选的已保存参考 ASIN，请先添加参考商品。</p>}
          <p className="mt-2 text-xs text-slate-600">本次已选 {selectedAsins.length} 个 ASIN</p>
        </fieldset>
      )}
      {operation === "fees" && (
        <div className="mt-3 grid gap-2 sm:grid-cols-3">
          <label className="text-sm">
            售价 USD
            <input
              type="number"
              min="0"
              className={input}
              value={feePrice}
              onChange={(e) => { setFeePrice(e.target.value); setError(""); }}
            />
          </label>
          <label className="text-sm">
            运费 USD
            <input
              type="number"
              min="0"
              className={input}
              value={feeShipping}
              onChange={(e) => { setFeeShipping(e.target.value); setError(""); }}
            />
          </label>
          <label className="text-sm">
            配送方式
            <select
              className={input}
              value={feeFulfillment}
              onChange={(e) => { setFeeFulfillment(e.target.value); setError(""); }}
            >
              <option>FBA</option>
              <option>FBM</option>
            </select>
          </label>
        </div>
      )}
      {error && (
        <p role="alert" className="mt-2 text-sm text-red-700">
          {error}
        </p>
      )}
      <div className="mt-3 flex gap-2">
        <button
          className="btn-dark"
          disabled={busy}
          onClick={async () => {
            const catalogId = catalogAsin.trim().toUpperCase();
            if (operation === "catalog_search" && catalogId && !/^[A-Z0-9]{10}$/.test(catalogId)) {
              setError("请输入 10 位商品 ASIN。");
              return;
            }
            const ids = operation === "catalog_search" ? [] : selectedAsins;
            if (operation !== "catalog_search" && ids.length === 0) { setError("请选择至少一个已有 ASIN 作为本次研究对象。"); return; }
            if (operation !== "catalog_search" && ids.length > 1 && operation === "fees") { setError("费用估算一次只能选择一个 ASIN。"); return; }
            if (
              operation === "fees" &&
              (ids.length !== 1 ||
                feePrice === "" ||
                Number(feePrice) <= 0 ||
                feeShipping === "" ||
                Number(feeShipping) < 0)
            ) {
              setError(
                "费用估算请只填一个 ASIN，并填写正数售价和明确运费（可为0）",
              );
              return;
            }
            const parameters =
              operation === "catalog_search"
                ? catalogId ? { asins: [catalogId] } : { keyword, page_size: 20 }
                : operation === "fees"
                  ? {
                      quotes: [
                        {
                          quote_id: feeQuoteId.current,
                          asin: ids[0],
                          currency: "USD",
                          selling_price: Number(feePrice),
                          shipping_price: Number(feeShipping),
                          fulfillment: feeFulfillment,
                        },
                      ],
                    }
                  : { asins: ids };
            await submit(parameters);
          }}
        >
          {busy ? "处理中…" : "开始研究"}
        </button>
        <button className="btn-light" onClick={() => void load()}>
          刷新状态
        </button>
      </div>
      {autoJob && <p role="status" className="mt-2 text-xs text-slate-600">正在研究，取得结果后会在这里显示速读。</p>}
      {result && (
        <div ref={resultPanel} className="mt-4 min-w-0 scroll-mt-24 rounded-lg bg-slate-50 p-3 sm:p-4">
          <p className="text-sm">
            研究结果 · {operationLabel(result.operation)} · {stateLabel(result.status)}
            {!sameOpportunityScope(result.scope, researchScope) ? " · 历史研究范围" : ""}
            {!result.observed_at
              ? " · 本次未取得可归档结果，可明确重试"
              : result.operation === "catalog_search" && !archived.some((x) => x.snapshot_id === result.snapshot_id)
                ? " · 请先归档再选择参考商品"
                : ""}
          </p>
          <OfficialResearchDigest result={result} requested={requested} titles={titles} onEvidence={showEvidence} />
          {result.pagination?.nextToken && !result.components?.catalog_search?.inputs?.asins && (
            <button
              disabled={busy}
              className="btn-light mt-2"
              onClick={async () => {
                await submit({
                  keyword, page_size: 20, page_token: result.pagination.nextToken,
                }, "catalog_search");
              }}
            >
              查询下一页
            </button>
          )}
          <details ref={rawPanel} key={result.snapshot_id} className="mt-3 min-w-0 rounded-md border border-slate-200 bg-white p-3">
            <summary className="cursor-pointer text-sm font-medium text-primary-700">展开原始结果和操作</summary>
            {(result.references || []).map((r: any) => (
              <div
                key={r.reference_id || r.asin}
                className="flex justify-between gap-2 border-b py-2 text-sm"
              >
                <div className="flex min-w-0 items-center gap-3">
                  <ProductImage source="amazon" url={r.source_type === "OBSERVED" ? r.main_image_url : undefined} title={r.title || r.asin} className="h-12 w-12" />
                  <span className="min-w-0 break-words">{r.title || "名称未知"}<span className="block text-xs text-slate-600">{r.asin}</span></span>
                </div>
                <button
                  disabled={
                    busy ||
                    !archived.some((x) => x.snapshot_id === result.snapshot_id)
                  }
                  className="text-blue-700 disabled:text-slate-400"
                  onClick={async () => {
                    await write("/references", {
                      asin: r.asin,
                      role: "direct",
                      research_result_id: result.snapshot_id,
                      note: "",
                    });
                  }}
                >
                  选择为参考
                </button>
              </div>
            ))}
            {Object.entries(result.components || {}).map(([key, value]) => {
              const component = value as any;
              const original = component.last_success?.payload ?? component.checkpoint ?? component.last_response?.payload;
              const focusedAsin = evidenceFocus?.snapshot === result.snapshot_id && evidenceFocus?.key === key ? evidenceFocus.asin : undefined;
              const excerpts = researchEvidenceAsinExcerpt(key, original, focusedAsin);
              return (
                <div key={`summary-${key}`} className="mt-3 border-t pt-3">
                  <ResearchSummary
                    name={key}
                    component={component}
                    snapshotId={result.snapshot_id}
                    canSelectTopics={archived.some((item) => item.snapshot_id === result.snapshot_id && item.operation === "reference_enrichment" && sameOpportunityScope(item.scope, researchScope))}
                    topicSelections={topicSelections}
                    selectedReferenceIds={selectedReferenceIds}
                    references={references}
                    researchResults={archived}
                    onTopicSelect={onTopicSelect}
                  />
                  <details key={key} data-research-key={key} className="mt-2 border-t pt-2 text-xs">
                    <summary className="cursor-pointer scroll-mt-24">
                      {key} · {stateLabel(component.status)}
                    </summary>
                    <p className="mt-1">
                      观察时间：{component.last_success?.observed_at || "未知"} ·
                      错误：{component.last_attempt?.error_code || "无"}
                    </p>
                    {excerpts.length > 0 && <div className="mt-2">
                      <p className="font-medium">ASIN {focusedAsin} 的原始响应</p>
                      <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap">{JSON.stringify(excerpts, null, 2)}</pre>
                      <details className="mt-2">
                        <summary className="cursor-pointer text-primary-700">查看完整批次响应</summary>
                        <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap">{JSON.stringify(original, null, 2)}</pre>
                      </details>
                    </div>}
                    {original && excerpts.length === 0 && (
                      <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap">
                        {JSON.stringify(original, null, 2)}
                      </pre>
                    )}
                  </details>
                </div>
              );
            })}
            {(result.limitations || []).map((x: string) => (
              <p key={x} className="mt-1 text-xs text-slate-500">
                {x}
              </p>
            ))}
          </details>
        </div>
      )}
      <div className="mt-3 divide-y">
        {jobs.map((j) => (
          <div key={j.job_id} className="py-2 text-sm">
            <span>
              {operationLabel(j.operation || j.request?.operation)} ·{" "}
              {stateLabel(j.status)}
            </span>
            <button className="ml-3 text-blue-700" onClick={() => void read(j)}>
              查看结果
            </button>
            {(["succeeded", "partial", "conflict"].includes(j.status) ||
              (["cancelled", "interrupted"].includes(j.status) &&
                resultJob === j.job_id &&
                Boolean(result?.observed_at))) && (
              <button
                disabled={busy}
                className="ml-3 text-blue-700 disabled:opacity-50"
                onClick={async () => {
                  const x = await write(`/research-jobs/${j.job_id}/bind`, {});
                  if (x) await load();
                }}
              >
                核对后归档
              </button>
            )}
            {["queued", "running"].includes(j.status) && (
              <button
                className="ml-3 text-blue-700"
                onClick={async () => {
                  try {
                    await apiRequest(
                      `${base}/research-jobs/${j.job_id}/cancel`,
                      { method: "POST" },
                    );
                    await load();
                  } catch {
                    setError("取消未确认，请刷新任务状态。");
                  }
                }}
              >
                取消
              </button>
            )}
          </div>
        ))}
      </div>
      {historical.length > 0 && <details className="mt-3 border-t border-slate-200 pt-2 text-sm">
        <summary className="cursor-pointer font-medium">已归档研究 · {historical.length} 项</summary>
        <ul className="mt-1 divide-y divide-slate-100">
          {historical.map(record => <li key={record.snapshot_id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
            <span className="text-slate-600">{operationLabel(record.operation)} · {stateLabel(record.status)}
              {record.observed_at && <> · <time dateTime={record.observed_at}>{record.observed_at.slice(0, 16).replace("T", " ")} UTC</time></>}
              {!sameOpportunityScope(record.scope, researchScope) && " · 历史研究范围"}
            </span>
            <button type="button" className="text-primary-700 underline" onClick={() => showArchived(record, true)}>查看速读</button>
          </li>)}
        </ul>
      </details>}
    </details>
  );
}

const researchOperations = new Set(["catalog_search", "reference_enrichment", "pricing", "fees", "restrictions"]);

const operationLabel = (value: string) =>
  (
    ({
      catalog_search: "目录搜索",
      reference_enrichment: "参考商品详情",
      pricing: "价格信息",
      fees: "费用估算",
      restrictions: "上架限制",
    }) as Record<string, string>
  )[value] || "研究任务";

const stateLabel = (value: string) =>
  (
    ({
      available: "已取得",
      complete: "已完成",
      unavailable: "未取得",
      empty: "响应为空",
      partial: "部分取得",
      failed: "请求失败",
      forbidden: "访问受限",
      rate_limited: "请求受限",
      unsupported: "不支持",
      blocked: "已阻止",
      not_attempted: "尚未尝试",
      running: "进行中",
      queued: "排队中",
      succeeded: "已完成",
      conflict: "待核对",
      cancelled: "已取消",
      interrupted: "已中断",
    }) as Record<string, string>
  )[value] || "未知";

export function ResearchSummary({
  name,
  component,
  snapshotId,
  canSelectTopics = false,
  topicSelections = [],
  selectedReferenceIds = [],
  references = [],
  researchResults = [],
  onTopicSelect,
}: {
  name: string;
  component: any;
  snapshotId?: string;
  canSelectTopics?: boolean;
  topicSelections: any[];
  selectedReferenceIds?: string[];
  references?: any[];
  researchResults?: any[];
  onTopicSelect?: (selection: any) => void;
}) {
  const payload = component.last_success?.payload || component.checkpoint;
  const rows: string[] = [];
  const money = (v: any) => {
    if (!v || typeof v !== "object") return null;
    const amount = v.Amount ?? v.amount;
    const currency = v.CurrencyCode ?? v.currencyCode ?? v.currency;
    if (typeof amount !== "number" || !Number.isFinite(amount)) return null;
    return `${currency || "币种未知"} ${amount}`;
  };
  if (name === "catalog_search" && Array.isArray(payload?.items)) {
    rows.push(`已取得 ${payload.items.length} 个目录商品`);
  } else if (name === "product_fees") {
    for (const item of Array.isArray(payload) ? payload : []) {
      const estimate = item.FeesEstimate;
      const total = money(estimate?.TotalFeesEstimate);
      const asin = item.FeesEstimateIdentifier?.IdValue || "商品未知";
      if (total) rows.push(`${asin} · 预计总费用 ${total}`);
      for (const fee of estimate?.FeeDetailList || []) {
        const amount = money(fee.FinalFee || fee.FeeAmount);
        if (amount)
          rows.push(
            `${({ ReferralFee: "销售佣金", FBAFees: "FBA费用", FBAFee: "FBA费用" } as Record<string, string>)[fee.FeeType] || fee.FeeType || "费用明细"} · ${amount}`,
          );
      }
    }
  } else if (name === "competitive_summary") {
    const summary = formatOfficialPricingSummary(payload);
    rows.push(...summary.lines, ...summary.warnings);
    if (summary.unidentified > 0) rows.push(`${summary.unidentified} 条价格响应未标明 ASIN，未推断适用对象。`);
  } else if (name.startsWith("restrictions_")) {
    for (const restriction of payload?.restrictions || []) {
      for (const reason of restriction.reasons || []) {
        const code = reason.reasonCode || reason.code;
        rows.push(
          `${code === "APPROVAL_REQUIRED" ? "需要审批" : code || "限制"}${reason.message ? ` · ${reason.message}` : ""}`,
        );
      }
    }
    if (
      Array.isArray(payload?.restrictions) &&
      payload.restrictions.length === 0
    )
      rows.push("该对象的本次响应未列出限制；仍需核对其他合规要求。");
  }
  const topicGroups = groupOfficialTopics(payload);
  const hasAnyTopics = topicGroups.some((group) => group.items.length > 0);
  const renderTopic = (topic: any, index: number, collection: string) => {
    const originalItems = Array.isArray(payload?.[collection]) ? payload[collection] : [];
    const originalIndex = originalItems.indexOf(topic);
    const selection = { snapshot_id: snapshotId || "", component_key: name, collection, index: originalIndex, ...(topic.topic_id ? { topic_id: topic.topic_id } : {}) };
    const selected = topicSelections.some((item) => sameTopicSelection(item, selection));
    const topicAsin = name.startsWith("reference_") ? name.slice("reference_".length) : "";
    const referenceSelected = references.some((item: any) => item.asin === topicAsin && item.role !== "excluded" && selectedReferenceIds.includes(item.reference_id));
    const sourceComponent = payload?.components?.[topic.endpoint];
    const verifiedTopic = originalIndex >= 0 && Boolean(sourceComponent) && sourceComponent.status === "available" &&
      sourceComponent.entity_id === topic.entity_id && sourceComponent.entity_type === topic.entity_type &&
      sourceComponent.last_success?.source_evidence_id === topic.source_evidence_id &&
      ((collection === "review_topics" && topic.kind === "review" && ["positive", "negative"].includes(topic.sentiment)) || (collection === "return_topics" && topic.kind === "return"));
    return <div key={`${topic.topic_id || topic.source_evidence_id || "topic"}-${index}`}>
      <OfficialTopic topic={topic} observedAt={resolveOfficialTopicObservedAt({selection,topic},researchResults)} />
      {originalIndex >= 0 && <div className="mt-1 text-right">
        {selected ? <span className="text-xs text-emerald-700">已加入当前方案草稿</span> : <button type="button" disabled={!canSelectTopics || !verifiedTopic || !referenceSelected} title={!canSelectTopics ? "请先归档当前范围的参考商品研究" : !verifiedTopic ? "仅可选择有成功原始来源的正向、负向或退货主题" : !referenceSelected ? "请先在参考商品中勾选此 ASIN 为方案参考" : undefined} className="text-xs text-blue-700 underline disabled:text-slate-400" onClick={() => onTopicSelect?.(selection)}>加入当前方案草稿</button>}
      </div>}
    </div>;
  };
  return (
    <div>
      <p className="text-sm font-medium">
        {name.startsWith("reference_")
          ? "参考商品洞察"
          : name === "competitive_summary"
            ? "价格与报价"
            : name === "product_fees"
              ? "费用估算（非已确认费用）"
              : name.startsWith("restrictions_")
                ? "上架限制"
                : operationLabel(name)}{" "}
        · {stateLabel(component.status)}
      </p>
      {name === "product_fees" &&
        component.inputs?.quotes?.map((q: any) => (
          <p key={q.quote_id} className="mt-1 text-xs text-slate-600">
            {q.asin} · 售价 {q.selling_price} USD · 运费 {q.shipping_price} USD
            · {q.fulfillment}
          </p>
        ))}
      {name.startsWith("restrictions_") && (
        <p className="mt-1 text-xs text-slate-500">
          限制仅适用于该账号、站点与参考商品，不代表新产品已通过合规核验。
        </p>
      )}
      {name.startsWith("reference_") && <div className="mt-3 space-y-3">
        {topicGroups.map((group) => <div key={group.title} className="border-l-2 border-slate-200 pl-3">
          <p className="text-xs font-medium text-slate-700">{group.title} · {group.present ? `${group.items.length} 条` : "本次结果未提供"}</p>
          {!group.present && <p className="mt-1 text-xs text-slate-500">未取得该组字段，不能按零条或无风险理解。</p>}
          {group.present && group.items.length === 0 && <p className="mt-1 text-xs text-slate-500">本次未列出主题；仍须结合组件状态和来源范围核对。</p>}
          {group.items.slice(0, 3).map((topic: any, index: number) => renderTopic(topic, index, group.title === "退货主题" ? "return_topics" : "review_topics"))}
          {group.items.length > 3 && <details className="mt-2 text-xs"><summary className="cursor-pointer text-blue-700">展开其余 {group.items.length - 3} 条{group.title}</summary>
            {group.items.slice(3).map((topic: any, index: number) => renderTopic(topic, index + 3, group.title === "退货主题" ? "return_topics" : "review_topics"))}
          </details>}
        </div>)}
        {(component.status === "partial" || payload?.status === "partial") && <p className="text-xs text-amber-800">部分组件未取得结果；各组计数仅代表本次已返回的主题。</p>}
      </div>}
      {rows.map((row, i) => (
        <p key={i} className="mt-1 break-words text-xs text-slate-600">
          {row}
        </p>
      ))}
      {!rows.length && !hasAnyTopics && !name.startsWith("reference_") && (
        <p className="mt-1 text-xs text-slate-500">
          {component.last_attempt?.error_code || "暂无可显示的结果"}
        </p>
      )}
    </div>
  );
}

function OfficialTopic({ topic, observedAt }: { topic: any; observedAt?: string | null }) {
  const periods = Array.isArray(topic.report_period) ? topic.report_period : [];
  const metrics = Object.entries(topic.metrics || {}).flatMap(([entity, value]) => formatOfficialTopicMetrics(entity, value));
  const entityLabel = officialEntityLabel(topic.entity_type);
  return <div className="mt-2 min-w-0 border-t border-slate-100 pt-2 text-xs text-slate-600">
    <p className="break-words font-medium text-slate-800">{topic.topic || "主题原文未提供"}</p>
    <p className="mt-1 break-words">{entityLabel} · {topic.entity_id || "ID 未提供"}</p>
    <p className="mt-1 break-words">原观察时间：{observedAt || "未能从当前归档组件核实"}</p>
    {periods.length === 0 && <p className="mt-1">周期未提供</p>}
    {periods.map((period: any, index: number) => <p key={index} className="mt-1 break-words">周期：{period.label || [period.start_date, period.end_date].filter(Boolean).join(" 至 ") || "未提供"}</p>)}
    <details className="mt-1 min-w-0"><summary className="cursor-pointer text-blue-700">来源与指标</summary>
      <p className="mt-1 break-words">端点：{topic.endpoint || "未提供"} · 倾向：{topic.sentiment || "未知"}</p>
      <p className="mt-1 break-words">证据 ID：{topic.source_evidence_id || "未提供"} · 版本：{topic.evidence_version || "未提供"}</p>
      {periods.map((period: any, index: number) => period.endpoint ? <p key={index} className="mt-1 break-words">周期来源端点：{period.endpoint}</p> : null)}
      {metrics.length === 0 && <p className="mt-1">未提供详细指标</p>}
      {metrics.map((line, index) => <p key={index} className="mt-1 break-words">{line}</p>)}
    </details>
  </div>;
}

function sameTopicSelection(left: any, right: any) {
  return left?.snapshot_id === right.snapshot_id && left?.component_key === right.component_key &&
    left?.collection === right.collection && left?.index === right.index;
}
