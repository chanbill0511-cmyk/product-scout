"use client";

import { useRef, useState } from "react";
import Link from "next/link";
import { ArrowLeft, ArrowUpRight, Search } from "lucide-react";
import ProductImage from "@/components/product/ProductImage";
import { productImageUrl } from "@/lib/productImageUrl";
import { sameOpportunityScope } from "@/lib/opportunityScope";
import { priceText, priceLabels, type Decision } from "@/components/candidate/OpportunityDecision";

const roles = { direct: "直接竞品", substitute: "替代品", benchmark: "对标品", excluded: "排除" };
type Role = keyof typeof roles;
type Reference = {
  reference_id: string; asin: string; title?: string | null; brand?: string | null; role: Role;
  scope: unknown; main_image_url?: string | null; research_result_id?: string | null; source_type?: string;
};
type ArchivedImage = { url: string; snapshot_id?: string; search_snapshot_id?: string };
type ReferenceOverview = {
  catalog?: { brand?: string; class_name?: string; parents: string[]; children: string[]; observed_at: string; snapshot_id: string };
  feedback?: { positive: string[]; negative: string[]; snippet_count: number; observed_at: string; historical: boolean; snapshot_id: string;
    trend?: { topic: string; point: { start: string; end: string; value: number } } | null };
};
type SupplyMatch = { match_id: string; offer_id: string; offer_url: string; supplier_name?: string; match_status: string;
  source_evidence?: { title?: string; image_url?: string; captured_at?: string } | null;
  sales_unit?: { label: string; units_per_sale: number };
};

type Props = {
  references: Reference[]; images: Record<string, ArchivedImage>; scope: unknown; competitors: Decision["competitors"];
  selectedIds: string[]; comparableIds: string[]; salesUnit?: { label: string; units_per_sale: number };
  matches: SupplyMatch[]; feedback: { topic: string; family_count: number; asins: string[] }[];
  overviews?: Record<string, ReferenceOverview>; pricingDetails?: (asin: string, snapshot: string) => string[];
  supplierHref: (asin: string) => string;
  sourcingPlans: { selectedId: string; options: { id: string; label: string }[]; onSelect: (id: string) => void };
  busy: boolean; onRole: (id: string, role: Role) => void; onUse: (id: string, selected: boolean) => void;
  onResearch: (snapshotId: string) => void; onFindImage: (asin: string) => void; onSourcing: () => void;
  reviewAsin: string; standaloneReviewHref: (asin?: string) => string;
  onShowReviews: (asin: string, kickoff?: boolean) => void; renderReviews: (asin: string, productImage?: string | null) => React.ReactNode;
};

export default function OpportunityReferenceWorkspace({ references, images, scope, competitors, selectedIds, comparableIds, salesUnit, matches, feedback, overviews, pricingDetails, supplierHref, sourcingPlans, busy, onRole, onUse, onResearch, onFindImage, onSourcing, reviewAsin, standaloneReviewHref, onShowReviews, renderReviews }: Props) {
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState("current");
  const [activeId, setActiveId] = useState("");
  const inspectorRef = useRef<HTMLElement>(null);
  const listScroll = useRef<HTMLDivElement>(null);
  const reviewTrigger = useRef<HTMLButtonElement>(null);
  const readerHeading = useRef<HTMLHeadingElement>(null);
  const returnPosition = useRef<{ page: number; list: number } | null>(null);
  const offers = new Map(competitors.map((row) => [row.asin, row]));
  const allRows = references.map((row) => {
    const current = sameOpportunityScope(row.scope, scope);
    const archived = current ? images[row.asin] : undefined;
    const rawImage = row.source_type === "OBSERVED" && productImageUrl(row.main_image_url, "amazon") ? row.main_image_url : archived?.url;
    const imageSource = row.source_type === "OBSERVED" && rawImage === row.main_image_url
      ? row.research_result_id : archived?.snapshot_id;
    return { ...row, current, rawImage, imageSource, offer: current ? offers.get(row.asin) : undefined };
  });
  const query = search.trim().toLowerCase();
  const rows = allRows.filter(row => {
    const matchesRole = filter === "history" ? !row.current : row.current && (filter === "current" || row.role === filter);
    return matchesRole && `${row.asin} ${row.title || ""} ${row.brand || ""}`.toLowerCase().includes(query);
  });
  const reviewRows = allRows.filter(row => row.current && row.role !== "excluded");
  const current = reviewRows.find(row => row.asin === reviewAsin) ?? rows.find((row) => row.reference_id === activeId) ?? rows[0];
  const price = current?.offer?.price;
  const overview = current?.current ? overviews?.[current.asin] : undefined;
  const quoteDetails = current && price?.snapshot_id ? pricingDetails?.(current.asin, price.snapshot_id) || [] : [];
  const history = current?.offer?.price_history || [];
  const cues = current?.current ? feedback.filter((item) => item.asins.includes(current.asin)).slice(0, 2) : [];
  const link = current ? productImageUrl(current.rawImage, "amazon") : null;
  const used = current ? selectedIds.includes(current.reference_id) : false;
  const canSource = current?.current && current.role !== "excluded";
  const direct = rows.filter(row => row.current && row.role === "direct");
  const familyCount = new Set(direct.map(row => row.offer?.family_asin).filter(Boolean)).size;
  const comparable = direct.filter(row => comparableIds.includes(row.reference_id));
  const observed = comparable.flatMap(row => row.offer?.price.state === "observed" && row.offer.price.price_min_usd != null
    ? [row.offer.price.price_min_usd] : []).sort((a, b) => a - b);
  const median = observed.length ? (observed[Math.floor((observed.length - 1) / 2)] + observed[Math.floor(observed.length / 2)]) / 2 : null;
  const usd = (value: number) => new Intl.NumberFormat("en-US", {style:"currency", currency:"USD"}).format(value);
  if (canSource && current.asin === reviewAsin) {
    return <div id="opportunity-references" tabIndex={-1} className="review-workspace">
      <header className="review-workspace-heading">
        <h2 ref={readerHeading} tabIndex={-1}>官方评论深度报告</h2>
        <select className="field" aria-label="切换报告商品" value={current.reference_id} onChange={event => {
          const next = reviewRows.find(row => row.reference_id === event.target.value);
          if (next) { setActiveId(next.reference_id); onShowReviews(next.asin, false); }
        }}>
          {reviewRows.map(row =>
            <option key={row.reference_id} value={row.reference_id}>{row.title || row.asin}{row.title && ` · ${row.asin}`}</option>)}
        </select>
        <button type="button" className="btn-light" onClick={() => {
          setActiveId(current.reference_id);
          if (!rows.some(row => row.reference_id === current.reference_id)) {
            setSearch("");
            setFilter("current");
          }
          onShowReviews("");
          requestAnimationFrame(() => {
            const saved = returnPosition.current;
            reviewTrigger.current?.focus({ preventScroll: true });
            if (saved) {
              if (listScroll.current) listScroll.current.scrollTop = saved.list;
              window.scrollTo(0, saved.page);
            } else {
              inspectorRef.current?.scrollIntoView({ block: "start" });
            }
          });
        }}><ArrowLeft size={16} aria-hidden="true" />返回商品列表</button>
      </header>
      {renderReviews(current.asin, current.rawImage)}
      <div className="review-use">
        <span>{used ? "此商品已用于当前方案" : "选择此商品后，可将评论依据加入方案草稿。"}</span>
        <button type="button" className="btn-light" disabled={busy} onClick={() => onUse(current.reference_id, !used)}>{used ? "从方案移除" : "用于方案"}</button>
      </div>
    </div>;
  }
  return <div id="opportunity-references" tabIndex={-1} className="reference-workspace">
    <section aria-labelledby="reference-table-title" className="reference-list">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h2 id="reference-table-title" className="text-xl font-semibold">参考商品 <span className="ml-1 align-middle text-sm font-normal text-slate-600">{rows.length}</span></h2>
        <div className="flex flex-wrap gap-2">
          <Link href={standaloneReviewHref(canSource ? current.asin : undefined)} className="btn-light whitespace-nowrap">独立评论分析</Link>
          <label className="relative min-w-36 flex-1"><Search size={14} className="pointer-events-none absolute left-3 top-3 text-slate-500"/><input type="search" aria-label="筛选商品名称或 ASIN" placeholder="商品名称或 ASIN" value={search} onChange={(event) => setSearch(event.target.value)} className="field pl-8" /></label>
          <select aria-label="筛选参考类型" className="field w-auto" value={filter} onChange={(event) => setFilter(event.target.value)}>
            <option value="current">当前范围</option>{Object.entries(roles).map(([value, label]) => <option key={value} value={value}>{label}</option>)}<option value="history">历史范围</option>
          </select>
        </div>
      </div>
      {!!direct.length && <p className="mb-3 flex flex-wrap gap-x-3 gap-y-1 text-xs text-slate-600" aria-label="当前样本摘要">
        <span>{direct.length} 个直接竞品 · {familyCount} 个已确认家族</span>
        <span>{comparable.length ? `${observed.length}/${comparable.length} 个可比竞品有近期报价` : "暂无已核对的可比竞品"}</span>
        {median !== null && <span>报价下限中位数 {usd(median)} · {usd(observed[0])}–{usd(observed[observed.length - 1])} · 不含运费</span>}
      </p>}
      <div ref={listScroll} className="reference-table-scroll">
        <table className="reference-table">
          <thead><tr><th scope="col">商品 / ASIN</th><th scope="col">报价</th><th scope="col">类型</th></tr></thead>
          <tbody>{rows.map((row) => <tr key={row.reference_id} data-active={row.reference_id === current?.reference_id}>
            <td><button type="button" aria-pressed={row.reference_id === current?.reference_id} onClick={() => {
              setActiveId(row.reference_id);
              if (reviewAsin) onShowReviews("");
              if (window.matchMedia("(max-width: 820px)").matches) requestAnimationFrame(() => {
                inspectorRef.current?.scrollIntoView({ block: "start" });
                inspectorRef.current?.focus({ preventScroll: true });
              });
            }} className="flex min-w-0 items-center gap-3 text-left">
              <ProductImage url={row.rawImage} source="amazon" title={`${row.title || row.asin} 的商品图`} className="h-14 w-14" />
              <span className="min-w-0"><span className="block break-words font-medium">{row.title || "商品名称待补"}</span><span className="block text-xs text-slate-600">{row.asin}</span></span>
            </button></td>
            <td><span className="whitespace-nowrap tabular-nums">{row.offer ? priceText(row.offer.price) : "—"}</span>{row.offer && <span className="block text-xs text-slate-600">{priceLabels[row.offer.price.state]}</span>}</td>
            <td>{roles[row.role]}{!row.current && <span className="block text-xs text-slate-600">历史范围</span>}</td>
          </tr>)}</tbody>
        </table>
      </div>
      {!rows.length && <p className="border-b border-slate-200 py-6 text-sm text-slate-600">{references.length ? "当前筛选没有商品。" : "还没有参考商品。可在下方通过 ASIN 添加，或从官方目录研究结果选择。"}</p>}
    </section>
    <section ref={inspectorRef} tabIndex={-1} aria-label="商品详情" className="reference-inspector">
      {current ? <>
        <div className="reference-product">
          <ProductImage key={current.reference_id} url={current.rawImage} source="amazon" title={`${current.title || current.asin} 的商品主图`} className="w-full" detail />
          <div className="min-w-0"><h3 className="break-words text-lg font-semibold">{current.title || "商品名称待补"}</h3>
            <p className="mt-1 text-sm text-slate-600">ASIN {current.asin}{current.brand ? ` · ${current.brand}` : ""}</p>
            {link && <a href={link.original} referrerPolicy="no-referrer" target="_blank" rel="noreferrer" className="mt-2 inline-flex items-center gap-1 text-sm text-primary-700">Amazon 目录 · 查看原图 <ArrowUpRight size={14}/></a>}
            {!link && current.current && <button type="button" className="mt-2 text-sm text-primary-700 underline" onClick={() => onFindImage(current.asin)}>按 ASIN 补查原图</button>}
            <dl className="mt-4 flex flex-wrap gap-x-5 gap-y-2 text-sm">
              <div><dt className="text-xs text-slate-600">报价</dt><dd className="font-medium tabular-nums">{price ? priceText(price) : "待核对"}</dd></div>
              <div><dt className="text-xs text-slate-600">参考类型</dt><dd>{roles[current.role]}</dd></div>
              <div><dt className="text-xs text-slate-600">报价日期</dt><dd>{price?.observed_at?.slice(0, 10) || "待核对"}</dd></div>
            </dl>
          </div>
        </div>
        <dl className="inspector-facts">
          <div><dt>行情依据</dt><dd>{price ? `美国站新品报价 · ${priceLabels[price.state]} · 不含运费` : "暂无当前范围的报价对照"}{price?.snapshot_id && <button type="button" className="ml-2 text-primary-700 underline" onClick={() => onResearch(price.snapshot_id!)}>查看出处</button>}{quoteDetails.length > 0 && <p className="mt-1 text-xs text-slate-600">{quoteDetails.join(" · ")}</p>}</dd></div>
          {overview?.feedback && <div><dt>本商品买家反馈</dt><dd>
            <p>{overview.feedback.historical ? "历史证据" : "已归档"} · {overview.feedback.observed_at.slice(0, 10)} · {overview.feedback.snippet_count} 段不同原文</p>
            {overview.feedback.positive.length > 0 && <p className="mt-1">正向 · {overview.feedback.positive.join("、")}</p>}
            {overview.feedback.negative.length > 0 && <p className="mt-1">负向 · {overview.feedback.negative.join("、")}</p>}
            {overview.feedback.trend && <p className="mt-1 text-xs text-slate-600">最新官方主题趋势 · {overview.feedback.trend.topic} · {overview.feedback.trend.point.end} · 出现占比 {overview.feedback.trend.point.value}%</p>}
            <button type="button" className="mt-1 text-primary-700 underline" onClick={() => onShowReviews(current.asin, false)}>查看评论报告</button>
            <button type="button" className="ml-3 text-primary-700 underline" onClick={() => onResearch(overview.feedback!.snapshot_id)}>查看研究出处</button>
          </dd></div>}
          {cues.length > 0 && <div><dt>跨竞品评价线索</dt><dd>{cues.map((item) => `${item.topic} · ${item.family_count} 个商品家族`).join(" · ")}</dd></div>}
          <div><dt>规格核对</dt><dd>{salesUnit && comparableIds.includes(current.reference_id) ? `已核对与本方案可比 · ${salesUnit.label}（${salesUnit.units_per_sale} 件）` : "规格和包装件数待核对"}</dd></div>
          {(overview?.catalog || current.imageSource) && <div><dt>目录资料</dt><dd>
            {overview?.catalog && <p className="mb-1">{[overview.catalog.brand, overview.catalog.class_name, ...overview.catalog.parents.map(asin => `父 ASIN ${asin}`), overview.catalog.children.length ? `${overview.catalog.children.length} 个已确认子体` : "", overview.catalog.observed_at.slice(0, 10)].filter(Boolean).join(" · ")}</p>}
            <button type="button" className="text-primary-700 underline" onClick={() => onResearch((overview?.catalog?.snapshot_id || current.imageSource)!)}>查看此商品的目录记录</button>
          </dd></div>}
        </dl>
        {current.current && current.role === "direct" && <details className="border-b border-slate-200 py-3">
          <summary className="cursor-pointer text-sm font-medium">报价观察记录{history.length > 0 && ` · ${history.length}`}</summary>
          {!history.length ? <p className="mt-2 text-xs text-slate-600">暂无同范围的报价记录。</p> : <>
            <p className="mt-2 text-xs text-slate-600">美国站新品 · 不含运费 · UTC 时间</p>
            <ul className="mt-2 divide-y divide-slate-200">
              {history.map(point => <li key={`${point.snapshot_id}:${point.observed_at}`} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2 text-xs">
                <time dateTime={point.observed_at}>{point.observed_at?.slice(0, 16).replace("T", " ")}</time>
                <span className="font-medium tabular-nums">{priceText(point)}</span>
                <span className="text-slate-600">{priceLabels[point.state]}</span>
                {point.snapshot_id && <button type="button" onClick={() => onResearch(point.snapshot_id!)} className="text-primary-700 underline">出处</button>}
              </li>)}
            </ul>
          </>}
        </details>}
        {current.current && matches.length > 0 && <section aria-label="关联方案货源" className="border-b border-slate-200 py-3">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2"><h4 className="text-sm font-semibold">关联方案的 1688 货源</h4><button type="button" className="text-xs text-primary-700 underline" onClick={onSourcing}>查看找货与报价</button></div>
          <div className="divide-y divide-slate-200">{matches.slice(0, 3).map((match) => <div key={match.match_id} className="flex min-w-0 items-center gap-3 py-2 text-sm">
            <ProductImage source="1688" url={match.source_evidence?.image_url} title={match.source_evidence?.title || match.offer_id} className="h-12 w-12" />
            <div className="min-w-0"><p className="break-words font-medium">{match.source_evidence?.title || match.supplier_name || `1688 商品 ${match.offer_id}`}</p><p className="text-xs text-slate-600">{match.match_status === "confirmed" ? "规格已核对" : "规格待核对"}</p></div>
          </div>)}</div>
        </section>}
        <div className="mt-4 flex flex-wrap items-end gap-3">
          <button type="button" className={used ? "btn-light" : "btn-dark"} disabled={busy || current.role === "excluded" || !current.current} onClick={() => onUse(current.reference_id, !used)}>{used ? "从方案移除" : "用于方案"}</button>
          {canSource && <button ref={reviewTrigger} type="button" className="btn-light" onClick={() => {
            returnPosition.current = { page: window.scrollY, list: listScroll.current?.scrollTop || 0 };
            setActiveId(current.reference_id);
            onShowReviews(current.asin);
            requestAnimationFrame(() => {
              readerHeading.current?.scrollIntoView({ block: "start" });
              readerHeading.current?.focus({ preventScroll: true });
            });
          }}>生成评论分析</button>}
          {canSource && sourcingPlans.options.length > 0 && <label className="min-w-0 max-w-full text-xs text-slate-600">找货方案
            <select className="field mt-1 max-w-full" value={sourcingPlans.selectedId} disabled={busy} onChange={(event) => sourcingPlans.onSelect(event.target.value)}>
              <option value="">暂不指定方案</option>
              {sourcingPlans.options.map((plan) => <option key={plan.id} value={plan.id}>{plan.label}</option>)}
            </select>
          </label>}
          {canSource && <Link className="btn-light" href={supplierHref(current.asin)}>{sourcingPlans.selectedId ? "带规格去 1688 找货" : "去 1688 找货"}</Link>}
          <label className="text-xs text-slate-600">参考类型<select className="field mt-1" value={current.role} disabled={busy || !current.current} onChange={(event) => onRole(current.reference_id, event.target.value as Role)}>
            {Object.entries(roles).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select></label>
        </div>
      </> : <p className="py-6 text-sm text-slate-600">选择列表中的商品，查看主图、报价和来源。</p>}
    </section>
  </div>;
}
