"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { MessageSquare } from "lucide-react";
import { apiRequest, ApiError } from "@/lib/api";
import { opportunityNextHref, opportunityStepLabel } from "@/lib/journeyNavigation";
import ProductImage from "@/components/product/ProductImage";
import type { ProductImageSource } from "@/lib/productImageUrl";
import OpportunityDiscovery, { opportunityError } from "@/components/candidate/OpportunityDiscovery";
import { MoveToTrashButton } from "@/components/product/SelectionTrash";
import { ScreenLine, ThresholdLine, type ScreenSummary, type Threshold } from "@/components/candidate/OpportunityProfitScreen";

import { emptyFilters, selectOpportunities, type ListEntry } from "@/lib/opportunityList";
import { OpportunityListTools, categoryLabel } from "@/components/candidate/OpportunityListTools";
import { followStatuses } from "@/components/candidate/OpportunityFollowUp";

type Opportunity = ListEntry & {
  opportunity_id: string;
  revision: number;
  keyword: string;
  status: string;
  presentation?: { name_zh?: string | null; lookup_asin?: string | null; image?: { url: string; source: ProductImageSource } | null };
  summary?: { reference_count?: number; concept_count?: number };
  readiness?: { next_action?: string; gaps?: {code:string;label:string}[] };
  decision_next_step?: string;
  evidence_review?: {code:string;record_id:string;message:string}[];
  profit_screen_summary?: ScreenSummary;
  profit_threshold_summary?: Pick<Threshold, "limit" | "stale">;
};

export default function Opportunities() {
  const [items, setItems] = useState<Opportunity[] | null>(null),
    [keyword, setKeyword] = useState(""),
    [nameZh, setNameZh] = useState(""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const [panel, setPanel] = useState<"discover" | "saved">("discover");
  const [covers, setCovers] = useState<string[]>([]);
  const [coverBusy, setCoverBusy] = useState(false);
  const [coverResults, setCoverResults] = useState<Record<string, string>>({});
  const [coverNotice, setCoverNotice] = useState("");
  const [view, setView] = useState("active");
  const [history,setHistory] = useState<{project_id:string;keyword:string;findings:{message:string}[]}[] | null>(null);
  const [scanFailed,setScanFailed] = useState(false);
  useEffect(() => {
    if (view !== "review") return;
    const controller = new AbortController();
    setHistory(null);
    setScanFailed(false);
    apiRequest<{candidates:NonNullable<typeof history>}>("/api/v1/opportunities/review/candidates",{signal:controller.signal})
      .then(result => { if (!controller.signal.aborted) setHistory(result.candidates); })
      .catch(() => { if (!controller.signal.aborted) setScanFailed(true); });
    return () => controller.abort();
  },[view]);
  const needsReview = (items || []).filter(item => item.evidence_review?.length);
  const [filters,setFilters]=useState(emptyFilters);
  const [page,setPage]=useState(1);
  const [perPage,setPerPage]=useState(10);
  const categories=useMemo(()=>[...new Set((items||[]).map(o=>o.category||"general"))].sort(),[items]);
  const groups=useMemo(()=>selectOpportunities(items||[],view,filters),[items,view,filters]);
  const pageCount=Math.max(1,Math.ceil(groups.length/perPage));
  const activePage=Math.min(page,pageCount);
  const pageGroups=groups.slice((activePage-1)*perPage,activePage*perPage);
  const visibleItems=pageGroups.map(g=>g.item);
  function changePage(next:number) { setPage(next);setCovers([]);setCoverNotice(""); }
  const pager=<nav aria-label="机会分页" className="my-3 flex flex-wrap items-center gap-2 text-sm text-slate-600">
    <span role="status" className="w-full text-xs text-slate-500 sm:mr-auto sm:w-auto">共 {groups.length} {filters.group?"组":"条"} · 第 {activePage} / {pageCount} 页</span>
    <select aria-label="每页数量" className="rounded-md border bg-white p-2" value={perPage} onChange={e=>{setPerPage(Number(e.target.value));changePage(1)}}>
      {[10,20,50].map(n=><option key={n} value={n}>每页 {n}</option>)}
    </select>
    <button type="button" className="btn-light disabled:opacity-40" disabled={activePage<=1} onClick={()=>changePage(activePage-1)}>上一页</button>
    <button type="button" className="btn-light disabled:opacity-40" disabled={activePage>=pageCount} onClick={()=>changePage(activePage+1)}>下一页</button>
  </nav>;
  const router = useRouter();
  const pending = useRef<{ key: string; requestId: string } | null>(null);
  const submitting = useRef(false);
  const [sourceQuery, setSourceQuery] = useState("");
  const [discoveryKeyword, setDiscoveryKeyword] = useState("");
  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    const out = new URLSearchParams();
    for (const key of ["capture_task_id", "detail_task_id", "offer_id", "offer_url"]) {
      const value = q.get(key);
      if (value) out.set(key, value);
    }
    setSourceQuery(out.toString());
    setDiscoveryKeyword((q.get("keyword") || "").slice(0, 200));
    if (out.size || q.get("view") === "saved") setPanel("saved");
  }, []);
  const listRequest = useRef(0);
  const loadItems = useCallback(() => {
    const request = ++listRequest.current;
    apiRequest<{ opportunities: Opportunity[] }>("/api/v1/opportunities?compact=true")
      .then((x) => { if (request === listRequest.current) setItems(x.opportunities); })
      .catch(() => { if (request === listRequest.current) setError("机会列表暂时不可用"); });
  }, []);
  useEffect(loadItems, [loadItems]);
  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submitting.current) return;
    submitting.current = true;
    setBusy(true);
    setError("");
    try {
      const key = JSON.stringify([keyword.trim(), nameZh.trim()]);
      if (pending.current?.key !== key)
        pending.current = { key, requestId: crypto.randomUUID() };
      const x = await apiRequest<{ opportunity: any }>(
        "/api/v1/opportunities",
        {
          method: "POST",
          body: JSON.stringify({
            request_id: pending.current.requestId,
            keyword: keyword.trim(),
            ...(nameZh.trim() ? { name_zh: nameZh.trim() } : {}),
            category: "general",
            fulfillment: "UNKNOWN",
          }),
        },
      );
      pending.current = null;
      router.push(
        `/opportunities/${x.opportunity.opportunity_id}${sourceQuery ? `?${sourceQuery}` : ""}`,
      );
    } catch (e) {
      const detail = e instanceof ApiError ? (e.detail as any)?.detail : null;
      setError(
        typeof detail?.message === "string"
          ? detail.message
          : "创建未确认；可使用相同输入重试。",
      );
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  };
  async function fillCovers() {
    const targets = visibleItems.filter(row => covers.includes(row.opportunity_id) && !row.presentation?.image && row.presentation?.lookup_asin);
    if (!targets.length || coverBusy) return;
    setCoverBusy(true);
    setError("");
    setCoverNotice("");
    try {
      const { results } = await apiRequest<{results: Record<string, {status: string; opportunity?: Opportunity}>}>("/api/v1/opportunities/covers/backfill", {
        method: "POST", body: JSON.stringify({ opportunities: targets.map(({opportunity_id, revision}) => ({opportunity_id, revision})) }),
      });
      setItems(current => current?.map(item => ({...item,...results[item.opportunity_id]?.opportunity})) ?? []);
      setCoverResults(previous => ({ ...previous, ...Object.fromEntries(Object.entries(results).map(([id, result]) => [id, result.status])) }));
      setCovers(previous => previous.filter(id => !results[id]));
      const statuses = Object.values(results);
      setCoverNotice(`已补图 ${statuses.filter(result => result.status === "filled").length} 条，目录无图 ${statuses.filter(result => result.status === "no_image").length} 条，资料变化或已跳过 ${statuses.filter(result => ["changed", "skipped"].includes(result.status)).length} 条。`);
      if (statuses.some(result => result.status === "changed")) {
        const { opportunities } = await apiRequest<{opportunities: Opportunity[]}>("/api/v1/opportunities?compact=true");
        setItems(opportunities);
      }
    } catch (error) {
      setError(opportunityError(error, "这批图片补查未完成，可在相同选择下重试。"));
    } finally { setCoverBusy(false); }
  }

  return (
    <main className="app-page mx-auto max-w-[1440px]">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-3xl font-semibold tracking-tight">市场机会</h1>
          <p className="mt-2 text-sm text-slate-500">
            从美国站需求开始，逐步核对商品、方案和供货。
          </p>
        </div>
        <Link href="/review-analyzer" className="btn-light"><MessageSquare size={16} aria-hidden="true" />评论分析</Link>
      </header>
      <nav className="work-tabs mt-3" aria-label="市场机会工作区">
        <button type="button" className="work-tab" aria-current={panel === "discover" ? "page" : undefined} onClick={() => setPanel("discover")}>发现商品</button>
        <button type="button" className="work-tab" aria-current={panel === "saved" ? "page" : undefined} onClick={() => { setPanel("saved"); loadItems(); }}>我的机会</button>
      </nav>
      <div hidden={panel !== "discover"}><OpportunityDiscovery key={discoveryKeyword} initialKeyword={discoveryKeyword} onSaved={loadItems} /></div>
      <div hidden={panel !== "saved"}>
      <form onSubmit={create} className="mt-5 flex flex-wrap gap-3">
        <label className="min-w-64 flex-1">
          <span className="sr-only">市场关键词</span>
          <input
            className="field"
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            placeholder="输入美国市场关键词"
            required
          />
        </label>
        <label className="min-w-52 flex-1">
          <span className="sr-only">产品中文名</span>
          <input className="field" value={nameZh} onChange={(e) => setNameZh(e.target.value)} placeholder="产品中文名（选填）" maxLength={200} />
        </label>
        <button className="btn-dark" disabled={busy}>
          {busy ? "创建中…" : "新建机会"}
        </button>
      </form>
      {error && (
        <p role="alert" className="mt-4 text-sm text-red-700">
          {error}
        </p>
      )}
      <section className="mt-10">
        <div className="flex items-center justify-between gap-3">
          <h2 className="text-lg font-semibold">{view === "review" ? "历史资料复核" : view === "archived" ? "已归档机会" : "最近机会"}</h2>
          <label className="text-sm"><span className="sr-only">机会状态</span><select className="rounded-lg border border-slate-200 bg-white px-3 py-2" value={view} onChange={(event) => { setView(event.target.value); changePage(1); }}><option value="active">进行中与观察</option><option value="archived">已归档</option><option value="review">待复核（{needsReview.length} 个机会）</option><option value="all">全部</option></select></label>
        </div>
        <OpportunityListTools filters={filters} change={next=>{setFilters(next);changePage(1)}} cats={categories}/>
        {items && pager}
        {view === "review" && <div className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm">
          <h3 className="font-semibold">候选项目复核</h3>
          {scanFailed ? <p role="alert">读取候选资料失败，请重新进入待复核。</p> : !history ? <p>正在检查历史记录…</p> : history.length === 0 ? <p>未发现需要核对的候选记录。</p> :
            history.map(row => <Link key={row.project_id} href={`/candidates/${row.project_id}`} className="mt-2 block border-t border-amber-200 pt-2">
              <span className="font-medium underline">{row.keyword} · {row.findings.length} 项</span>
              <span className="ml-2">{[...new Set(row.findings.map(f => f.message))].join(" · ")}</span></Link>)}
        </div>}
        {visibleItems.some(item => !item.presentation?.image && item.presentation?.lookup_asin) && <div className="mt-3 flex flex-wrap items-center gap-3 text-sm">
          <button type="button" className="btn-light" disabled={coverBusy}
            onClick={() => setCovers(visibleItems.filter(item => !item.presentation?.image && item.presentation?.lookup_asin).slice(0, 20).map(item => item.opportunity_id))}>选择本页缺图</button>
          <button type="button" className="btn-dark" disabled={coverBusy || !covers.some(id => visibleItems.some(item => item.opportunity_id === id))}
            onClick={fillCovers}>{coverBusy ? "查询原图中…" : "批量补查图片"}</button>
          {coverNotice && <span role="status" className="text-slate-600">{coverNotice}</span>}
        </div>}
        {items === null ? (
          <p className="mt-5 text-sm text-slate-500">加载中…</p>
        ) : visibleItems.length === 0 ? (
          <p className="mt-5 text-sm text-slate-500">
            {items.length && Object.keys(emptyFilters).some(k=>filters[k as keyof typeof filters]!==emptyFilters[k as keyof typeof filters]) ? "没有符合筛选条件的机会。试试清除筛选。" : view === "review" ? "暂无待复核记录。" : view === "archived" ? "暂无归档机会。" : "暂无进行中的机会，输入关键词开始。"}
          </p>
        ) : (
          <div className="mt-3 divide-y divide-slate-200 border-y border-slate-200">
            {pageGroups.map(({item:o,others}) => {
              const title = o.presentation?.name_zh || o.keyword;
              const cover = o.presentation?.image;
              return <div key={o.opportunity_id} className="flex flex-wrap items-start justify-between gap-2 py-4 md:items-center">
                {!cover && o.presentation?.lookup_asin && <input type="checkbox" aria-label={`选择补图 ${title}`} checked={covers.includes(o.opportunity_id)}
                  disabled={coverBusy || covers.length >= 20 && !covers.includes(o.opportunity_id)}
                  onChange={(event) => setCovers(current => event.target.checked ? [...current, o.opportunity_id] : current.filter(id => id !== o.opportunity_id))} />}
                <Link href={opportunityNextHref(o, sourceQuery)} className="flex min-w-0 flex-1 items-start gap-3 hover:text-primary-700 md:items-center">
                  <ProductImage source={cover?.source || "amazon"} url={cover?.url} title={title} className="h-16 w-16" />
                  <span className="min-w-0">
                    <b className="block break-words">{title}</b>
                    <span className="mt-1 block break-words text-xs text-slate-600">
                      {categoryLabel(o.category||"general")} · {followStatuses[(o.follow_up?.status||"pending_review") as keyof typeof followStatuses]}
                      {o.updated_at && " · 更新于 "+new Date(o.updated_at).toLocaleDateString("zh-CN")}
                    </span>
                    {!!o.readiness?.gaps?.length && <span className="mt-1 block text-xs text-amber-800">还需核对 · {o.readiness.gaps.map(g=>g.label).join("、")}</span>}
                    {!!o.evidence_review?.length && <span className="mt-1 block text-xs text-amber-800">待复核 {o.evidence_review.length} 项 · {o.evidence_review[0].message.split("，")[0]}</span>}
                    <span className="mt-1 block break-words text-xs text-slate-600">
                      {title !== o.keyword && `${o.keyword} · `}
                      美国站 · {o.summary?.reference_count ?? "未知"} 个参考商品 · {o.summary?.concept_count ?? "未知"} 个方案
                    </span>
                    <span className="mt-1 block text-xs text-slate-600">
                      {cover && `${cover.source === "amazon" ? "Amazon 参考图" : "1688 货源图"} · `}
                      {coverResults[o.opportunity_id] === "no_image" ? "目录未返回原图 · " : ""}
                      {coverResults[o.opportunity_id] === "changed" ? "资料已更新，请重新选择 · " : ""}
                      {sourceQuery ? "继续关联货源" : o.status === "archived" ? "查看已归档机会"
                        : o.decision_next_step ? opportunityStepLabel(o.decision_next_step) : o.readiness?.next_action || "继续研究"} →
                    </span>
                    <span className="mt-1 block text-xs">
                      {o.profit_threshold_summary && (!o.profit_screen_summary || o.profit_screen_summary.stale)
                        ? <ThresholdLine value={o.profit_threshold_summary} /> : <ScreenLine summary={o.profit_screen_summary} />}
                    </span>
                  </span>
                </Link>
                <div className="flex w-full flex-wrap items-center justify-end gap-2 md:w-auto">
                  {o.presentation?.lookup_asin && <Link className="rounded px-2 py-1 text-sm text-primary-700 hover:bg-primary-50"
                    href={`/opportunities/${o.opportunity_id}?workspace=references&anchor=opportunity-feedback&review_asin=${encodeURIComponent(o.presentation.lookup_asin)}`}>看官方评论</Link>}
                  {!cover && o.presentation?.lookup_asin && <Link className="rounded px-2 py-1 text-sm text-primary-700 hover:bg-primary-50"
                    href={`/opportunities/${o.opportunity_id}?workspace=references&anchor=opportunity-research&decision_research=${encodeURIComponent(`cover:${o.presentation.lookup_asin}`)}`}>补查图片</Link>}
                  <MoveToTrashButton kind="opportunities" id={o.opportunity_id} revision={o.revision} name={title}
                    onMoved={() => setItems((current) => current?.filter((item) => item.opportunity_id !== o.opportunity_id) ?? [])} />
                </div>
                {others.length>0 && <details className="w-full rounded-md bg-slate-50 px-3 py-2 text-sm">
                  <summary className="cursor-pointer font-medium text-teal-800">同组还有 {others.length} 条研究</summary>
                  {others.map(row=><Link key={row.opportunity_id} href={opportunityNextHref(row,sourceQuery)} className="mt-2 block break-words border-t pt-2">
                    {row.presentation?.name_zh||row.keyword} · {row.keyword} · {followStatuses[(row.follow_up?.status||"pending_review") as keyof typeof followStatuses]}
                    <span className="ml-2 text-xs text-slate-600">{row.readiness?.next_action} →</span>
                  </Link>)}
                </details>}
              </div>;
            })}
          </div>
        )}
      </section>
      </div>
    </main>
  );
}
