"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { apiRequest, ApiError } from "@/lib/api";
import ProductImage from "@/components/product/ProductImage";
import AuthenticatedLink from "@/components/ui/AuthenticatedLink";

type Summary = {snapshot_id:string; count:number; signals:number; captured_at:string; source_url:string};
type Product = {asin:string; main_image_url?:string; title:string; brand?:string; position:number; price_usd?:number;
  sponsored:boolean; rating?:number; review_count?:number; badge_text?:string; low_review_signal:boolean; group:string};
type Page = Summary & {source_type:string;products:Product[]; reused?:boolean};
type Opportunity = {opportunity_id:string; revision:number; keyword:string; status:string; presentation?:{name_zh?:string}};
const path = "/api/v1/keyword-research/search-observations";
const normalized = (term:string) => term.trim().toLowerCase().replace(/\s+/g, " ");
const date = (iso:string) => new Date(iso).toLocaleString("zh-CN");
function message(error:unknown) {
  if (error instanceof ApiError) {
    const detail = (error.detail as {detail?:{message?:string}})?.detail;
    if (detail?.message) return detail.message;
  }
  return error instanceof Error ? error.message : "操作失败，请重试";
}

export default function SearchObservation({keyword}:{keyword:string}) {
  const term = normalized(keyword);
  return term.length >= 2 ? <Observation key={term} term={term}/> : null;
}

function Observation({term}:{term:string}) {
  const [history,setHistory] = useState<Summary[]>([]);
  const [page,setPage] = useState<Page>();
  const [targets,setTargets] = useState<Opportunity[]>([]);
  const [target,setTarget] = useState("");
  const [selected,setSelected] = useState<number[]>([]);
  const [group,setGroup] = useState("");
  const [signals,setSignals] = useState(false);
  const [busy,setBusy] = useState(false);
  const [notice,setNotice] = useState("");
  const [error,setError] = useState("");
  const [source,setSource] = useState("");
  const [time,setTime] = useState("");
  const [opened,setOpened] = useState(false);
  const searchUrl = "https://www.amazon.com/s?k="+encodeURIComponent(term);
  const listUrl = path+"?keyword="+encodeURIComponent(term);
  function view(data:Page) {
    setPage(data); setGroup(""); setSignals(false); setSelected([]);
  }
  useEffect(() => {
    if (!opened) return;
    const controller = new AbortController();
    const signal = controller.signal;
    void apiRequest<Summary[]>(listUrl,{signal}).then(rows=>{if (!signal.aborted) setHistory(rows)})
      .catch(e=>{if (!signal.aborted) setError(message(e))});
    void apiRequest<{opportunities:Opportunity[]}>("/api/v1/opportunities?compact=true",{signal}).then(data=>{
      if (signal.aborted) return;
      const matches=data.opportunities.filter(o=>normalized(o.keyword)===term && o.status!=="archived");
      setTargets(matches); if (matches.length===1) setTarget(matches[0].opportunity_id);
    }).catch(e=>{if (!signal.aborted) setError(message(e))});
    return ()=>controller.abort();
  },[term,listUrl,opened]);
  async function run(work:()=>Promise<void>) {
    setBusy(true); setError(""); setNotice("");
    try {await work()} catch (e) {setError(message(e))} finally {setBusy(false)}
  }
  const rows = page?.products.filter(r=>(!group || r.group===group) && (!signals || r.low_review_signal)) || [];
  async function attach() {
    if (!page) return;
    let chosen = targets.find(o=>o.opportunity_id===target);
    if (!chosen && target==="new") {
      const result=await apiRequest<{opportunity:Opportunity}>("/api/v1/opportunities",{method:"POST",
        body:JSON.stringify({request_id:crypto.randomUUID(),keyword:term})});
      chosen=result.opportunity; setTargets(old=>[result.opportunity,...old]); setTarget(chosen.opportunity_id);
    }
    if (!chosen) return;
    const id=chosen.opportunity_id;
    const result=await apiRequest<{revision:number}>(path+"/"+page.snapshot_id+"/references",{method:"POST",
      headers:{"If-Match":String(chosen.revision)},body:JSON.stringify({request_id:crypto.randomUUID(),opportunity_id:id,positions:selected})});
    setTargets(old=>old.map(o=>o.opportunity_id===id?{...o,revision:result.revision}:o));
    setSelected([]); setNotice("已保存为机会参考商品。请在方案中按同组核对，页面观察不会充当官方销量。");
  }
  return <details className="my-5 rounded-xl border border-slate-200 bg-white p-4" onToggle={event=>{if(event.currentTarget.open)setOpened(true)}}>
    <summary className="cursor-pointer font-semibold">美国站搜索页观察 · {term}</summary>
    <div className="mt-4 flex flex-wrap items-center gap-3">
      <button type="button" className="btn-dark" disabled={busy} onClick={()=>void run(async()=>{
        const result=await apiRequest<Page>(path+"/capture?keyword="+encodeURIComponent(term),{method:"POST"},45000);
        view(result);setHistory(old=>[result,...old.filter(r=>r.snapshot_id!==result.snapshot_id)]);
        setNotice(result.reused?"商品卡与已有快照相同，保留原观察时间。":"已读取商品卡并保存在当前工作区。");
      })}>{busy?"处理中…":"读取 Amazon 美国站商品卡"}</button>
      <span className="text-xs text-slate-600">使用专用 Chrome 打开一次搜索页，仅归档商品卡。遇到验证即停止。</span>
    </div>
    <p className="mt-3 text-sm leading-6 text-slate-600">也可以在浏览器打开 <a href={searchUrl} target="_blank" rel="noreferrer" className="text-blue-700 underline">Amazon 美国站搜索结果</a>，等商品显示后按 ⌘S 或 Ctrl+S，选择“仅 HTML”。请保留完整地址和搜索框，只上传 .html 文件。原文件会保存在当前工作区，请先检查个人信息。</p>
    <form className="my-4 grid gap-3 text-sm sm:grid-cols-2" onSubmit={event=>{
      event.preventDefault();
      const form=new FormData(event.currentTarget);
      form.set("keyword",term); form.set("captured_at",new Date(time).toISOString());
      void run(async()=>{
        const result=await apiRequest<Page>(path,{method:"POST",body:form},60000);
        view(result); setHistory(old=>[result,...old.filter(r=>r.snapshot_id!==result.snapshot_id)]);
        setNotice(result.reused?"已打开同一份归档，原观察时间保持不变。":"已归档原始搜索页。");
      });
    }}>
      <label className="sm:col-span-2">浏览器中的完整搜索页地址<input className="field mt-1" required type="url" name="source_url" value={source} onChange={e=>setSource(e.target.value)} placeholder={searchUrl}/></label>
      <label>页面观察时间（本地）<input required type="datetime-local" className="field mt-1" value={time} onChange={e=>setTime(e.target.value)}/></label>
      <label>搜索页文件（最多 12 MB）<input type="file" required accept=".htm,.html,text/html" name="file" className="mt-1 block w-full" onChange={e=>{
        const stamp=e.target.files?.[0]?.lastModified;
        if(stamp){const d=new Date(stamp);setTime(new Date(stamp-d.getTimezoneOffset()*60000).toISOString().slice(0,16))}
      }}/></label>
      <button className="btn-dark w-fit" disabled={busy || !opened}>导入并查看商品</button>
      <label>历史搜索页<select disabled={busy} className="field mt-1" value={page?.snapshot_id||""} onChange={e=>{
        const id=e.target.value; if(id) void run(async()=>view(await apiRequest<Page>(path+"/"+id)));
      }}><option value="">已归档 {history.length} 页</option>{history.map(h=><option key={h.snapshot_id} value={h.snapshot_id}>{date(h.captured_at)} · {h.count} 张商品卡 · {h.signals} 个线索</option>)}</select></label>
    </form>
    {error && <p role="alert" className="my-2 text-sm text-red-700">{error}</p>}
    {notice && <p role="status" className="my-2 text-sm text-emerald-800">{notice}</p>}
    {page && <>
      <div className="flex flex-wrap items-center gap-3 border-t pt-3 text-sm"><strong>US · {page.source_type==="CHROME_CARDS"?"Chrome 商品卡":"手动导入"} · {date(page.captured_at)}</strong>
        <a className="underline" href={page.source_url} target="_blank" rel="noreferrer">来源页</a>
        <AuthenticatedLink href={path+"/"+page.snapshot_id+"/raw"} className="underline">下载原始 HTML 文本</AuthenticatedLink>
      </div>
      <p className="my-2 text-xs leading-5 text-slate-600">本页顺序包括广告。{page.signals} 个低评论线索按 ASIN 去重，需评论数不超过 100、近月购买徽标至少 100+，且未检测到广告标记。徽标只表示商品购买热度，不能推算精确销量或关键词搜索量。分组仅按标题中出现的规格，未标明的参数仍需核对。</p>
      <div className="flex flex-wrap items-center gap-3 text-sm"><select aria-label="同类规格组" className="field min-w-0 max-w-full sm:max-w-sm" value={group} onChange={e=>setGroup(e.target.value)}><option value="">全部规格组</option>{[...new Set(page.products.map(r=>r.group))].map(g=><option key={g}>{g}</option>)}</select>
        <label><input type="checkbox" checked={signals} onChange={e=>setSignals(e.target.checked)}/> 只看低评论线索</label>
        <span>显示 {rows.length} / {page.count} 张</span>
      </div>
      <div className="my-3 max-h-[36rem] divide-y overflow-auto">{rows.map(row=><label key={row.position} className="flex cursor-pointer items-start gap-3 py-3 text-sm">
        <input type="checkbox" aria-label={"选取 "+row.asin+" 第 "+row.position+" 位"} checked={selected.includes(row.position)} disabled={busy} onChange={e=>{
          const checked=e.target.checked;setSelected(old=>checked?[...old.filter(n=>page.products[n-1].asin!==row.asin),row.position]:old.filter(n=>n!==row.position));
        }}/>
        <ProductImage source="amazon" title={row.title} url={row.main_image_url} className="h-20 w-20 shrink-0"/>
        <span className="min-w-0 space-y-1"><span className="block font-medium">#{row.position} · {row.title}</span>
          <span className="block text-xs text-slate-600">{row.asin} · {row.brand||"品牌未标明"} · {row.sponsored?"广告":"未见广告标记"} · {row.group}</span>
          <span className="block">{row.price_usd==null?"价格待核对":"$"+row.price_usd.toFixed(2)} · 评分 {row.rating??"未知"} · 评论 {row.review_count??"未知"} · {row.badge_text||"未见购买徽标"}</span>
          {row.low_review_signal && <strong className="text-emerald-800">低评论线索</strong>}
        </span>
      </label>)}</div>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <select aria-label="保存到市场机会" className="field min-w-0 max-w-full sm:max-w-sm" value={target} onChange={e=>setTarget(e.target.value)}><option value="">选择同词机会</option>
          {targets.map(o=><option key={o.opportunity_id} value={o.opportunity_id}>{o.presentation?.name_zh||o.keyword} · {o.opportunity_id.slice(0,8)}</option>)}<option value="new">创建同词机会并加入</option></select>
        <button type="button" className="btn-dark" disabled={busy||!target||!selected.length||selected.length>50} onClick={()=>void run(attach)}>加入参考商品（{selected.length}）</button>
        {target && target!=="new" && <Link className="underline" href={"/opportunities/"+encodeURIComponent(target)}>打开机会</Link>}
      </div>
    </>}
  </details>;
}
