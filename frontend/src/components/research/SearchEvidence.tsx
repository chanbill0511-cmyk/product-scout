import AuthenticatedLink from "@/components/ui/AuthenticatedLink";

export type SearchEvidenceRow = {
  asin:string; snapshot_id:string; captured_at:string; position:number;
  price_usd:number|null; sponsored:boolean; badge_text:string|null; group:string;
};

export default function SearchEvidence({rows}:{rows?:SearchEvidenceRow[]}) {
  if (!rows?.length) return null;
  return <details className="my-2 text-xs text-slate-600">
    <summary className="cursor-pointer text-blue-700">同组搜索页观察 · {rows.length} 个商品</summary>
    <p className="my-2">仅供核对历史展示价，不参与费用或销量计算。</p>
    {rows.map(row=><p key={row.asin} className="py-1">
      {row.asin} · {row.group} · {row.price_usd==null?"价格未知":"$"+row.price_usd.toFixed(2)} · {row.sponsored?"广告":"未见广告标记"} · {row.badge_text||"未见购买徽标"} · {new Date(row.captured_at).toLocaleDateString("zh-CN")} · 第 {row.position} 位{" "}
      <AuthenticatedLink href={"/api/v1/keyword-research/search-observations/"+row.snapshot_id+"/raw"} className="underline">原始页面</AuthenticatedLink>
    </p>)}
  </details>;
}
