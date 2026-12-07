"use client";
import { emptyFilters, type Filters } from "@/lib/opportunityList";
import { followStatuses } from "./OpportunityFollowUp";
const categories:Record<string,string>={home:"家居",toys_and_games:"玩具与游戏",computer_accessories:"电脑配件",travel:"旅行用品",general:"综合",kitchen:"厨房",electronics:"电子产品",sports:"运动",beauty:"美容",pet:"宠物",office:"办公",toys:"玩具",automotive:"汽车用品"};
export const categoryLabel=(key:string)=>categories[key]||key;
export function OpportunityListTools({filters:f,change,cats}:{filters:Filters;change:(v:Filters)=>void;cats:string[]}){
  const patch=(v:Partial<Filters>)=>change({...f,...v});
  return <div className="my-4 space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm">
    <div className="grid grid-cols-2 gap-2 lg:grid-cols-[2fr_1fr_1fr_auto]">
      <input className="field col-span-2 min-w-0 lg:col-span-1" type="search" aria-label="搜索已有机会" placeholder="搜索中文名、关键词或 ASIN" value={f.search} onChange={e=>patch({search:e.target.value})}/>
      <select className="field min-w-0" aria-label="按品类筛选" value={f.category} onChange={e=>patch({category:e.target.value})}><option value="">全部品类</option>{cats.map(c=><option key={c} value={c}>{categoryLabel(c)}</option>)}</select>
      <select className="field min-w-0" aria-label="按跟进进度筛选" value={f.stage} onChange={e=>patch({stage:e.target.value})}><option value="">全部跟进进度</option>{Object.entries(followStatuses).map(([k,label])=><option key={k} value={k}>{label}</option>)}</select>
      <button type="button" className="btn-light col-span-2 lg:col-span-1" onClick={()=>change(emptyFilters)}>清除筛选</button>
    </div>
    <div className="flex flex-wrap items-center gap-2 text-xs">
      <select aria-label="选择时间字段" className="rounded-md border p-2" value={f.clock} onChange={e=>patch({clock:e.target.value})}><option value="updated_at">更新时间</option><option value="created_at">创建时间</option></select>
      <input aria-label="起始日期" className="min-w-0 rounded-md border p-2" type="date" value={f.since} onChange={e=>patch({since:e.target.value})}/>
      <span>至</span><input aria-label="截止日期" className="min-w-0 rounded-md border p-2" type="date" value={f.until} onChange={e=>patch({until:e.target.value})}/>
      <button type="button" className="rounded-md border bg-white p-2" onClick={()=>patch({order:f.order==="desc"?"asc":"desc"})}>{f.order==="desc"?"最新在前 ↓":"最早在前 ↑"}</button>
      <label className="ml-auto flex items-center gap-2 p-2"><input type="checkbox" checked={f.group} onChange={e=>patch({group:e.target.checked})}/>同词、同名或同款归组</label>
    </div>
    {f.since&&f.until&&f.since>f.until&&<p role="alert" className="text-amber-800">起始日期需要早于或等于截止日期。</p>}
    {f.group&&<p className="text-xs text-slate-600">相同关键词、相同中文名或共享直接对标 ASIN 的机会放在一起。每条记录仍独立保留，组内商品需要分别核对。</p>}
  </div>
}
