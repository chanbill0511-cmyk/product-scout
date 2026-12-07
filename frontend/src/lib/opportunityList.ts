export type ListEntry = {
  opportunity_id:string; keyword:string; category?:string; status:string; updated_at?:string; created_at?:string;
  follow_up?:{status:string;reason:string;updated_at:string};
  search_terms?:string[]; reference_asins?:string[]; group_asins?:string[];
  evidence_review?:{code:string;record_id:string;message:string}[]; presentation?:{name_zh?:string|null};
};
export const emptyFilters={search:"",category:"",stage:"",since:"",until:"",clock:"updated_at",order:"desc",group:false};
export type Filters=typeof emptyFilters;
const norm=(v?:string|null)=>v?.normalize("NFKC").trim().toLowerCase().replace(/\s+/g," ")||"";
const stamp=(v?:string)=>v?Date.parse(v)||0:0;
export function selectOpportunities<T extends ListEntry>(rows:T[],view:string,f:Filters) {
  const q=norm(f.search);
  const from=f.since?new Date(f.since+"T00:00:00").getTime():0;
  const to=f.until?new Date(f.until+"T23:59:59.999").getTime():Infinity;
  const when=(o:T)=>stamp(f.clock==="created_at"?o.created_at:o.updated_at);
  const filtered=rows.filter(o=>{
    if (view==="review"?!o.evidence_review?.length:view!=="all"&&(view==="archived")!==(o.status==="archived"))return false;
    if ((f.category&&f.category!==o.category)||(f.stage&&f.stage!==o.follow_up?.status))return false;
    if(when(o)<from||when(o)>to)return false;
    return !q||[o.keyword,o.presentation?.name_zh,...(o.search_terms||[]),...(o.reference_asins||[])].some(s=>norm(s).includes(q));
  }).sort((a,b)=>(when(a)-when(b))*(f.order==="asc"?1:-1)||a.opportunity_id.localeCompare(b.opportunity_id));
  if(!f.group)return filtered.map(item=>({item,others:[] as T[]}));
  // Keep every original record. A shared direct ASIN or exact name suggests related research.
  const owner=new Map<string, number>();
  const parent=filtered.map((_,i)=>i);
  function root(i:number){while(i!==parent[i]){parent[i]=parent[parent[i]];i=parent[i]}return i}
  filtered.forEach((item,i)=>{
    const tags=["kw:"+norm(item.keyword),...(item.group_asins||[]).map(v=>"asin:"+v)];
    if(item.presentation?.name_zh)tags.push("zh:"+norm(item.presentation.name_zh));
    for(const tag of tags){
      const seen=owner.get(tag);
      if(seen===undefined)owner.set(tag,i);
      else {const a=root(i),b=root(seen);parent[Math.max(a,b)]=Math.min(a,b)}
    }
  });
  const groups=new Map<number,T[]>();
  filtered.forEach((item,i)=>{const key=root(i);if(!groups.has(key))groups.set(key,[]);groups.get(key)!.push(item)});
  return [...groups.values()].map(([item,...others])=>({item,others}));
}
