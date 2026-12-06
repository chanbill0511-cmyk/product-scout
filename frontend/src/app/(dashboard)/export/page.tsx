"use client";

import { useEffect, useState } from "react";
import { Download } from "lucide-react";
import { apiFetch, apiRequest } from "@/lib/api";
import AmazonCategorySelect from "@/components/ui/AmazonCategorySelect";

type Scope = "test" | "production";
type Product = {
  id: string; title: string; asin: string | null; brand: string | null;
  source: string; observed_at: string | null; price: number | null; currency: string;
  rating: number | null; review_count: number | null; category: string | null;
};
type Preview = { products: Product[]; snapshot: string; scope: Scope; workspace: Scope };

export default function ExportPage() {
  const [category, setCategory] = useState("all");
  const [scope, setScope] = useState<Scope>("production");
  const [reload, setReload] = useState(0);
  return <main className="mx-auto max-w-6xl space-y-5">
    <div><h1 className="text-2xl font-bold">商品数据导出</h1>
      <p className="mt-2 text-sm text-slate-600">仅导出商品原始字段。缺失值留空，测算和决策请查看候选决策单。</p>
    </div>
    <div className="flex flex-wrap items-center gap-3">
      <div className="inline-flex rounded-lg border bg-white p-1">
        {(["production", "test"] as const).map(value =>
          <button key={value} aria-pressed={scope === value} onClick={() => setScope(value)}
            className={`rounded-md px-4 py-2 text-sm ${scope === value ? "bg-slate-800 text-white" : "text-slate-700"}`}>
            {value === "production" ? "正式数据" : "测试数据"}
          </button>)}
      </div>
      <AmazonCategorySelect value={category} onChange={setCategory} includeAll allValue="all"
        allLabel="全部品类 / All Categories" className="max-w-full rounded-lg border bg-white px-3 py-2 text-sm" />
      <button className="btn-light" onClick={() => setReload(x => x + 1)}>刷新</button>
    </div>
    <ProductList key={JSON.stringify([category, scope, reload])} category={category} scope={scope} />
  </main>;
}

function ProductList({category, scope}: {category: string; scope: Scope}) {
  const [preview, setPreview] = useState<Preview>();
  const [ids, setIds] = useState(new Set<string>());
  const [format, setFormat] = useState("csv");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    const query = new URLSearchParams({category, scope});
    apiRequest<Preview>(`/api/v1/export/json?${query}`, {signal: controller.signal})
      .then(value => { if (!controller.signal.aborted) setPreview(value); })
      .catch(() => { if (!controller.signal.aborted) setError("商品库读取失败，请刷新重试。"); });
    return () => controller.abort();
  }, [category, scope]);

  if (!preview) return error ? <p role="alert">{error}</p> : <p role="status">正在读取商品…</p>;
  const rows = preview.products;
  const all = rows.length > 0 && ids.size === rows.length;
  async function save() {
    if (!preview || !ids.size || busy) return;
    setBusy(true);
    setError("");
    try {
      const response = await apiFetch("/api/v1/export/download", {method: "POST",
        body: JSON.stringify({category, scope, ids: Array.from(ids), format, snapshot: preview.snapshot})});
      const url = URL.createObjectURL(await response.blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = `ProductScout_${scope === "test" ? "测试数据" : "正式数据"}_${ids.size}.${format}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
    } catch (e) {
      setError(e instanceof Error ? e.message : "导出失败，请刷新后重新选择。");
    } finally {
      setBusy(false);
    }
  }
  return <section className="space-y-4">
    {scope === "test" && <p className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">测试文件中的每条商品均保留测试标记和原始来源，不用于采购。</p>}
    {!rows.length ? <p className="rounded-xl border bg-white p-8 text-center text-slate-600">
      {preview.workspace === "test" && scope === "production"
        ? "当前工作区的所有商品均为测试数据。请切换到「测试数据」查看和下载。"
        : "当前范围没有符合条件的商品。"}
    </p> : <>
      <div className="flex flex-wrap items-center gap-3">
        <span className="mr-auto text-sm">共 {rows.length} 件，已选 {ids.size} 件</span>
        <select aria-label="文件格式" className="rounded-lg border bg-white p-2" value={format} onChange={e => setFormat(e.target.value)}>
          <option value="csv">CSV（Excel 兼容）</option><option value="json">JSON</option>
        </select>
        <button className="flex items-center gap-2 rounded-lg bg-teal-700 px-4 py-2 text-white disabled:opacity-40"
          disabled={busy || !ids.size} onClick={save}><Download size={16}/>{busy ? "生成中…" : `导出 (${ids.size})`}</button>
      </div>
      {error && <p role="alert" className="text-red-700">{error}</p>}
      <div className="overflow-auto rounded-xl border bg-white"><table className="w-full text-left text-sm">
        <thead className="bg-slate-50"><tr><th className="p-3"><input type="checkbox" aria-label="全选" checked={all}
          onChange={() => setIds(new Set(all ? [] : rows.map(p => p.id)))} /></th>
          {["商品 / ASIN", "原始来源", "品类", "价格", "评分", "评价数", "观测时间"].map(k => <th key={k} className="whitespace-nowrap p-3">{k}</th>)}</tr></thead>
        <tbody>{rows.map(p => <tr key={p.id} className={ids.has(p.id) ? "border-t bg-teal-50" : "border-t"}>
          <td className="p-3"><input aria-label={p.title} type="checkbox" checked={ids.has(p.id)} onChange={() => setIds(prev => {
            const next = new Set(prev);
            if (next.has(p.id)) next.delete(p.id); else next.add(p.id);
            return next;
          })}/></td>
          <td className="min-w-52 p-3">{p.title}<div className="text-xs text-slate-500">{[p.brand,p.asin].filter(Boolean).join(" · ")}</div></td>
          <td className="p-3">{p.source || "未知"}</td><td className="p-3">{p.category || "—"}</td>
          <td className="whitespace-nowrap p-3">{p.price == null ? "—" : p.currency + " " + p.price}</td>
          <td className="p-3">{p.rating ?? "—"}</td><td className="p-3">{p.review_count ?? "—"}</td>
          <td className="p-3">{p.observed_at?.slice(0,10) || "—"}</td>
        </tr>)}</tbody>
      </table></div>
    </>}
  </section>;
}
