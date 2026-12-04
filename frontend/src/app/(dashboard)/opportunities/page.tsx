"use client";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { apiRequest, ApiError } from "@/lib/api";
import { opportunityNextHref } from "@/lib/journeyNavigation";
import ProductImage from "@/components/product/ProductImage";
import type { ProductImageSource } from "@/lib/productImageUrl";
import { MoveToTrashButton } from "@/components/product/SelectionTrash";

type Opportunity = {
  opportunity_id: string;
  revision: number;
  keyword: string;
  status: string;
  presentation?: { name_zh?: string | null; lookup_asin?: string | null; image?: { url: string; source: ProductImageSource } | null };
  summary?: { reference_count?: number; concept_count?: number };
  readiness?: { next_action?: string };
};

export default function Opportunities() {
  const [items, setItems] = useState<Opportunity[] | null>(null),
    [keyword, setKeyword] = useState(""),
    [nameZh, setNameZh] = useState(""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const [view, setView] = useState("active");
  const visibleItems = (items || []).filter((item) => view === "all" || (view === "archived" ? item.status === "archived" : item.status !== "archived"));
  const router = useRouter();
  const pending = useRef<{ key: string; requestId: string } | null>(null);
  const submitting = useRef(false);
  const [sourceQuery, setSourceQuery] = useState("");
  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    const out = new URLSearchParams();
    for (const key of ["capture_task_id", "offer_id", "offer_url"]) {
      const value = q.get(key);
      if (value) out.set(key, value);
    }
    setSourceQuery(out.toString());
  }, []);
  useEffect(() => {
    apiRequest<{ opportunities: Opportunity[] }>("/api/v1/opportunities")
      .then((x) => setItems(x.opportunities))
      .catch(() => setError("机会列表暂时不可用"));
  }, []);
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
  return (
    <main className="app-page mx-auto max-w-[1440px]">
      <h1 className="text-3xl font-semibold tracking-tight">市场机会</h1>
      <p className="mt-2 text-sm text-slate-500">
        从美国站需求开始，逐步核对商品、方案和供货。
      </p>
      <form onSubmit={create} className="mt-8 flex flex-wrap gap-3">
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
          <h2 className="text-lg font-semibold">{view === "archived" ? "已归档机会" : "最近机会"}</h2>
          <label className="text-sm"><span className="sr-only">机会状态</span><select className="rounded-lg border border-slate-200 bg-white px-3 py-2" value={view} onChange={(event) => setView(event.target.value)}><option value="active">进行中与观察</option><option value="archived">已归档</option><option value="all">全部</option></select></label>
        </div>
        {items === null ? (
          <p className="mt-5 text-sm text-slate-500">加载中…</p>
        ) : visibleItems.length === 0 ? (
          <p className="mt-5 text-sm text-slate-500">
            {view === "archived" ? "暂无归档机会。" : "暂无进行中的机会，输入关键词开始。"}
          </p>
        ) : (
          <div className="mt-3 divide-y divide-slate-200 border-y border-slate-200">
            {visibleItems.map((o) => {
              const title = o.presentation?.name_zh || o.keyword;
              const cover = o.presentation?.image;
              return <div key={o.opportunity_id} className="flex flex-wrap items-center justify-between gap-2 py-3">
                <Link href={opportunityNextHref(o, sourceQuery)} className="flex min-w-0 flex-1 items-center gap-3 hover:text-primary-700">
                  <ProductImage source={cover?.source || "amazon"} url={cover?.url} title={title} className="h-16 w-16" />
                  <span className="min-w-0">
                    <b className="break-words">{title}</b>
                    <span className="mt-1 block break-words text-xs text-slate-600">
                      {title !== o.keyword && `${o.keyword} · `}
                      美国站 · {o.summary?.reference_count ?? "未知"} 个参考商品 · {o.summary?.concept_count ?? "未知"} 个方案
                    </span>
                    <span className="mt-1 block text-xs text-slate-600">
                      {cover && `${cover.source === "amazon" ? "Amazon 参考图" : "1688 货源图"} · `}
                      {o.readiness?.next_action || "继续研究"} →
                    </span>
                  </span>
                </Link>
                <div className="flex flex-wrap items-center gap-2">
                  {!cover && o.presentation?.lookup_asin && <Link className="rounded px-2 py-1 text-sm text-primary-700 hover:bg-primary-50"
                    href={`/opportunities/${o.opportunity_id}?workspace=references&anchor=opportunity-research&decision_research=${encodeURIComponent(`cover:${o.presentation.lookup_asin}`)}`}>补查图片</Link>}
                  <MoveToTrashButton kind="opportunities" id={o.opportunity_id} revision={o.revision} name={title}
                    onMoved={() => setItems((current) => current?.filter((item) => item.opportunity_id !== o.opportunity_id) ?? [])} />
                </div>
              </div>;
            })}
          </div>
        )}
      </section>
    </main>
  );
}
