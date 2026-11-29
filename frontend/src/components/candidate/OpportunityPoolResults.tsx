"use client";

import { useEffect, useState } from "react";
import OpportunityPoolComparison, { describeSpec } from "@/components/candidate/OpportunityPoolComparison";
import OpportunityPoolSave from "@/components/candidate/OpportunityPoolSave";
import ProductImage from "@/components/product/ProductImage";
import MarketImport from "@/components/market/MarketImport";
import OpportunityPoolResearch, { PoolJobProgress } from "@/components/candidate/OpportunityPoolResearch";
import { screenPool } from "@/lib/opportunityPoolScreening";
import { useOpportunityPoolResearch } from "@/lib/useOpportunityPoolResearch";
import { currentPrice, matchesPrice, priceBounds, representativeReferences, PoolFilters, PoolPrice } from "@/lib/opportunityPool";
import type { PoolDemand, PoolGroup, PoolReference, PoolResult } from "@/lib/opportunityPoolTypes";

const quoteError: Record<string, string> = {
  HTTP_403: "Amazon 拒绝该报价查询",
  HTTP_429: "Amazon 报价查询限流",
  HTTP_404: "Amazon 未找到该报价对象",
  TIMEOUT: "报价查询超时",
  INTEGRATION_BUDGET_EXHAUSTED: "Amazon 调用额度已用完",
};
const demandMetric: Record<string, string> = { SEARCH_VOLUME: "搜索量", UNITS_SOLD: "销量", CONVERSION_RATE: "转化率" };
const priceText: Record<PoolPrice["state"], string> = {
  unqueried: "价格待核验 · 尚未查询",
  observed: "当前观察报价",
  historical: "价格待核验 · 历史报价",
  no_price: "价格待核验 · Amazon 本次未返回可比较报价",
  unavailable: "价格待核验 · 查询失败",
};
const usd = (value: number) => `$${value.toFixed(2)}`;

function QuoteEvidence({ price, bounds, units = 1 }: { price: PoolPrice; bounds: ReturnType<typeof priceBounds>; units?: number }) {
  const offers = price.offer_points_usd || [];
  return <div className="mt-2 text-xs text-slate-700">
    <p>{priceText[price.state]}{price.error_code && quoteError[price.error_code] ? ` · ${quoteError[price.error_code]}` : ""}
      {offers.length ? ` · ${offers.map(usd).join("、")}` : ""}
      {bounds.active && price.state === "observed" && units > 0 && matchesPrice(offers.map(value => value / units), bounds) ? " · 命中价格范围" : ""}</p>
    {price.observed_at && <p>报价时间 <time dateTime={price.observed_at}>{price.observed_at.slice(0, 16).replace("T", " ")} UTC</time></p>}
    {price.source_evidence_id && <p className="break-all">报价证据 {price.source_evidence_id}</p>}
  </div>;
}

export default function OpportunityPoolResults({ initial, filters, opportunityId, lookingUp, expand }: {
  initial: PoolResult; filters: PoolFilters; opportunityId: string; lookingUp: boolean; expand: () => void;
}) {
  const [selected, setSelected] = useState<string[]>([]);
  const [compared, setCompared] = useState<string[]>([]);
  const [importOpen, setImportOpen] = useState(false);
  const [clock, setClock] = useState(Date.now);
  const research = useOpportunityPoolResearch(initial, opportunityId);
  const { result, quotes } = research;
  const keyword = initial.query.keyword;

  const nextExpiry = Math.min(...result.groups.flatMap(group => group.references
    .flatMap(item => [item.price.expires_at, item.fee?.expires_at, item.restriction?.expires_at]
      .map(value => Date.parse(value || "")))
    .filter(at => at > Math.max(clock, research.readAt))));
  useEffect(() => {
    if (!Number.isFinite(nextExpiry)) return;
    const timer = window.setTimeout(() => setClock(Date.now()), Math.max(0, nextExpiry - Date.now()));
    return () => window.clearTimeout(timer);
  }, [nextExpiry]);

  const time = Math.max(clock, Date.now());
  const { groups, summary } = screenPool(result.groups, filters, time, result.demand);
  const bounds = priceBounds(filters);
  const visible = new Set(groups.flatMap(group => group.references.map(item => item.asin)));
  const selection = selected.filter(asin => visible.has(asin));
  const comparedGroups = groups.filter(group => compared.includes(group.id));
  const reps = initial.groups.flatMap(group => representativeReferences(group, 2).map(item => item.asin));
  const priceStates = new Map(result.groups.flatMap(group => group.references.map(item => [item.asin, item.price] as const)));
  const pendingReps = reps.filter(asin => {
    const price = priceStates.get(asin);
    return !price || currentPrice(price, time).state !== "observed";
  });
  const quoteTargets = [...new Set([...selection, ...(pendingReps.length ? pendingReps : reps)])].slice(0, 20);
  const shortlist = [...new Set([
    ...selection, ...comparedGroups.flatMap(group => representativeReferences(group, 2).map(item => item.asin)),
    ...(groups.length ? groups : result.groups).flatMap(group => representativeReferences(group, 1).map(item => item.asin)),
  ])].slice(0, 3);
  const quotedSelection = groups.flatMap(group => group.references).filter(item =>
    selection.includes(item.asin) && !!item.price.offer_points_usd?.length);
  const savedPricingJobs = [...new Set(quotedSelection.map(item => item.price.pricing_job_id).filter(Boolean))] as string[];
  const quoteBusy = quotes.busy || research.reading;

  function selectReference(asin: string) {
    setSelected(values => values.includes(asin) ? values.filter(value => value !== asin)
      : values.length < 20 ? [...values, asin] : values);
  }

  return <section aria-label="目录结果" className="space-y-4">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div>
        <h2 className="break-words text-xl font-semibold text-slate-900">{keyword}</h2>
        <p className="mt-1 text-sm text-slate-600">Amazon 美国站目录 · {result.catalog_snapshot.pages || 1} 页，{result.catalog_snapshot.sample_count} 个去重 ASIN
          {result.catalog_snapshot.has_next_page ? " · 目录还有后续页" : ""}
          {result.catalog_snapshot.cache_hit ? " · 使用已有目录观测" : ""}
          {lookingUp ? " · 正在查询下一轮，以下为已取得的结果" : ""}
        </p>
      </div>
      <div className="flex flex-wrap gap-2">
      {result.catalog_snapshot.has_next_page && <button type="button" className="btn-light" disabled={lookingUp || quoteBusy}
        onClick={expand}>追加一页目录</button>}
      {quoteTargets.length > 0 && <button type="button" className="btn-light" disabled={quoteBusy || lookingUp}
        onClick={() => void quotes.start({ asins: quoteTargets })}>核对官方报价</button>}
      </div>
    </div>
    {result.catalog_snapshot.page_observations?.length > 0 && <details className="text-sm text-slate-600">
      <summary className="cursor-pointer">目录采样出处</summary>
      <ul className="mt-2 space-y-1">{result.catalog_snapshot.page_observations.map(page => <li key={page.page} className="break-all">
        第 {page.page} 页 · 原始返回 {page.raw_count} 项 · <time dateTime={page.observed_at}>{page.observed_at.slice(0,16).replace("T", " ")} UTC</time>
        {page.cache_hit ? " · 命中缓存" : ""} · {page.evidence_id}
      </li>)}</ul>
    </details>}
    {result.catalog_snapshot.sample_count > 0 && <div className="space-y-2 text-sm text-slate-700">
      <p>价格口径为美国站新品消费者商品报价（USD）。每批最多核对 20 个 ASIN，优先勾选项及未取得当前报价的去重代表。运费另核。</p>
      {bounds.active && <p role="status">{filters.priceUnit === "each" ? "当前每件价格范围" : "当前价格范围"} {bounds.min === null ? "不限下限" : usd(bounds.min)} – {bounds.max === null ? "不限上限" : usd(bounds.max)}
        {filters.repeat ? " · 复购偏好（待验证）" : ""} · 参考 ASIN 命中 {summary.matching} · 价格待核验 {summary.pending} · 按已知报价排除 {summary.excluded}</p>}
      {!bounds.active && filters.repeat && <p>复购偏好已记录，商品真实复购仍待验证。</p>}
      <PoolJobProgress task={quotes} name="报价" />
      {research.reading && <p role="status">正在整理官方证据…</p>}
      {research.readError && <div role="alert" className="flex flex-wrap items-center gap-2 text-red-700">
        {research.readError}<button type="button" className="btn-light" onClick={research.refresh}>重读证据</button>
      </div>}
      {quotes.completed?.status === "partial" && <p role="status">部分 ASIN 的报价查询失败，已展示可用的观察。</p>}
    </div>}
    {result.catalog_snapshot.sample_count > 0 &&
      <OpportunityPoolResearch research={research} asins={shortlist} disabled={lookingUp} />}
    {result.search_state === "catalog_empty" && <p role="status" className="rounded-xl border border-slate-200 bg-white p-4 text-sm">
      Amazon 目录已完成查询，本批未返回匹配商品。可调整关键词后重试。
    </p>}
    {result.search_state === "candidates" && <section aria-labelledby="pool-demand" className="rounded-xl border border-slate-200 bg-white p-4">
      <div className="flex flex-wrap justify-between gap-2">
        <h3 id="pool-demand" className="font-semibold">整词需求观察</h3>
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <button className="btn-light" type="button" aria-expanded={importOpen} onClick={() => setImportOpen(value => !value)}>导入需求报告</button>
          <button className="btn-light" type="button" disabled={research.reading} onClick={research.refresh}>刷新需求资料</button>
        </div>
      </div>
      {importOpen && <div className="mt-3 space-y-2">
        <p className="text-sm text-slate-600">可导入 POE 或其他具名观察文件。整词指标按报告原口径映射。只有来源明确注明 ASIN 维度时，才使用 ASIN 指标映射并填写 ASIN 与统计周期。</p>
        <MarketImport keyword={keyword} onImported={research.refresh} />
      </div>}
      {result.demand.length === 0 ? <p className="mt-1 text-sm text-slate-600">暂无同词、同站点且可追溯的需求观察。</p> :
        <ul className="mt-2 space-y-2 text-sm text-slate-700">
          {result.demand.map(item => <li key={item.evidence_id} className="break-words">
            <p>{demandMetric[item.metric]} {item.metric === "CONVERSION_RATE" ? `${(item.value * 100).toFixed(1)}%` : item.value.toLocaleString()}
              {" · "}{item.state === "historical" ? "历史观察" : item.state === "zero" ? "该观测未见需求" : "近期观察到需求"}</p>
            <p className="text-xs">周期 {item.period} · 连续 {item.consecutive_periods} 期 · 数据截止 {item.data_cutoff.slice(0, 10)} · {item.source_reference}（用户声明）</p>
            <p className="break-all text-xs">需求证据 {item.evidence_id}</p>
          </li>)}
        </ul>}
    </section>}
    {!bounds.active && result.search_state === "candidates" &&
      <p className="text-sm text-slate-600" role="status">筛选匹配 {summary.matching} · 待核验 {summary.pending} · 排除 {summary.excluded}</p>}
    {result.search_state === "candidates" && !groups.length && <p role="status" className="rounded-xl border border-slate-200 bg-white p-4 text-sm">
      本批目录有参考，当前筛选下暂无可见方向。可调整筛选或保留待核验参考。
    </p>}
    <OpportunityPoolComparison groups={comparedGroups} time={time} onClear={() => setCompared([])} />
    <div className="grid gap-4 lg:grid-cols-2">
      {groups.map(group => <article key={group.id} className="min-w-0 space-y-3 rounded-xl border border-slate-200 bg-white p-4">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <h3 className="min-w-0 break-words font-semibold text-slate-900">{group.kind === "form" || group.references.some(item => item.asin === group.lead_asin) ? group.title : group.references[0].title || group.references[0].asin}</h3>
          <button type="button" className="btn-light" aria-pressed={compared.includes(group.id)}
            disabled={!compared.includes(group.id) && comparedGroups.length >= 3} onClick={() => {
              const active = comparedGroups.map(item => item.id);
              setCompared(active.includes(group.id) ? active.filter(id => id !== group.id) : [...active, group.id]);
            }}>{compared.includes(group.id) ? "移出对比" : "加入对比"}</button>
        </div>
        <p className="text-xs text-slate-600">{group.independent_samples} 个目录样本（已合并明确变体）</p>
        <p className="text-sm text-slate-700">{group.reason}</p>
        <ul className="divide-y divide-slate-100">
          {group.references.map(item => <li key={item.asin} className="flex items-start gap-3 py-2">
            <input className="mt-1.5 size-4 shrink-0" type="checkbox" aria-label={`选择参考 ${item.asin}`}
              checked={selected.includes(item.asin)} disabled={lookingUp || (!selected.includes(item.asin) && selected.length >= 20)}
              onChange={() => selectReference(item.asin)} />
            <ProductImage source="amazon" url={item.main_image_url} title={item.title || item.asin} className="h-12 w-12 shrink-0" />
            <div className="min-w-0 text-sm">
              <a className="break-words font-medium text-blue-700 underline" href={`https://www.amazon.com/dp/${item.asin}`}
                target="_blank" rel="noopener noreferrer">{item.asin}</a>
              <p className="break-words text-slate-700">{item.title}</p>
              <p className="mt-1 text-xs text-slate-600">观察时间 <time dateTime={item.observed_at}>{item.observed_at.slice(0, 16).replace("T", " ")} UTC</time></p>
              <p className="break-all text-xs text-slate-600">目录证据 {item.source_evidence_id}</p>
              <p className="mt-1 text-xs text-slate-600">{describeSpec(item.spec)}</p>
              <QuoteEvidence price={currentPrice(item.price, time)} bounds={bounds}
                units={filters.priceUnit === "each" ? item.confirmed_sales_unit?.count || 0 : 1} />
              {filters.priceUnit === "each" && <p className="text-xs text-slate-600">{item.confirmed_sales_unit ? (
                <>已确认每销售单位 {item.confirmed_sales_unit.count} 件
                  {!!item.price.offer_points_usd?.length
                    && ` · 折算每件 ${item.price.offer_points_usd.map(point => usd(point / item.confirmed_sales_unit!.count)).join("、")}`}</>
              ) : "销售件数待核验"}</p>}
              {item.screening_pending && <p className="mt-1 text-xs text-amber-800">部分筛选条件待核验</p>}
              <ShortlistEvidence reference={item} />
            </div>
          </li>)}
        </ul>
        <DirectionEvidence group={group} />
        <p className="text-xs text-slate-600">待验证 · {group.missing.filter(item => item !== "方向需求" || !group.demand.some(d => d.state !== "historical")).join("、")}</p>
      </article>)}
    </div>
    <OpportunityPoolSave result={initial} opportunityId={opportunityId} asins={selection}
      pricingJobs={savedPricingJobs} quotedCount={quotedSelection.length}
      hiddenCount={selected.length - selection.length} disabled={lookingUp || quoteBusy} />
  </section>;
}

function ShortlistEvidence({ reference }: { reference: PoolReference }) {
  const fee = reference.fee;
  const limit = reference.restriction;
  return <div className="mt-1 space-y-1 text-xs text-slate-600">
    {fee?.state === "observed" || fee?.state === "historical" ? <p className="break-words">
      {fee.state === "historical" || Date.parse(fee.expires_at || "") <= Date.now() ? "历史平台费用估算" : "平台费用估算"}
      {" · "}{usd(fee.amount_usd!)} · 售价 {usd(fee.selling_price_usd!)} · 买家运费 {usd(fee.customer_shipping_usd!)} · {fee.fulfillment}
      {fee.source_evidence_id && <span className="block break-all">费用证据 {fee.source_evidence_id}</span>}
    </p> : fee?.state === "unavailable" && <p>平台费用待核验</p>}
    {limit?.state && limit.state !== "unqueried" && <p>
      当前卖家美国站新品上架限制 · {limit.expires_at && Date.parse(limit.expires_at) <= Date.now() ? "历史观察" : ({
        restricted: "返回限制", no_reported_restriction: "未返回限制", historical: "历史观察", unavailable: "待核验",
      })[limit.state]}
      {limit.evidence_id && <span className="block break-all">限制证据 {limit.evidence_id}</span>}
    </p>}
  </div>;
}

function DirectionEvidence({ group }: { group: PoolGroup }) {
  const format = (item: PoolDemand) => item.metric === "CONVERSION_RATE" ? `${(item.value * 100).toFixed(1)}%` : item.value.toLocaleString();
  const { feedback, demand } = group;
  return <div className="space-y-1 text-xs text-slate-700">
    {demand.map(item => <p key={item.evidence_id} className="break-words">
      ASIN {item.asin} · {demandMetric[item.metric]} {format(item)} · {item.period} · 连续 {item.consecutive_periods} 期
      {item.state === "historical" ? " · 历史观察" : ""} · {item.source_reference}
      <span className="block break-all">需求证据 {item.evidence_id}</span>
    </p>)}
    {feedback.review_topics.map(item => <p key={`${item.sentiment}:${item.topic}`} className="break-words">
      {item.sentiment === "positive" ? "正面评价主题" : "负面评价主题"} · {item.topic} · {item.family_count} 个已证家族
      <span className="block break-all">{item.samples.map(sample => `${sample.asin} / ${sample.evidence_id}`).join("、")}</span>
    </p>)}
    {feedback.return_topics.map(item => <p key={`${item.browse_node_id}:${item.topic}`} className="break-words">
      Browse Node {item.browse_node_id} 退货主题 · {item.topic}
      <span className="block break-all">退货证据 {item.evidence_id}</span>
    </p>)}
    {feedback.attempted_asins.length > feedback.verified_asins.length && <p>部分评价观察待核验。</p>}
  </div>;
}
