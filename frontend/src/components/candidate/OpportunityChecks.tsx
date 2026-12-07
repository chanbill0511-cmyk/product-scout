import Link from "next/link";
import { opportunityStepLabel } from "@/lib/journeyNavigation";

type CheckValue={keyword:string;status:string;decision_next_step:string;
  summary:{selected_reference_count:number;match_count:number;confirmed_quote_count:number};
  decision_analysis:{demand:{state:string;page_badge?:string};fresh_price_count:number};
  evidence_review?:{code:string}[];profit_screen_summary?:{stale:boolean;base:number;pessimistic:number}|null;
  research_scope:{scope_version:number}; demand_series?:{source_type:string;coverage:number;metric:string;scope:{scope_version:number}}[];
  profit_threshold_summary?:{stale:boolean;limit?:number}|null;
};
const usd=(value:number)=>value.toLocaleString("zh-CN",{style:"currency",currency:"USD"});

export default function OpportunityChecks({value:o}:{value:CheckValue}){
  const demand=o.decision_analysis.demand;
  const reviewed=(code:string)=>o.evidence_review?.some(item=>item.code===code);
  const profit=o.profit_screen_summary;
  const series=o.demand_series?.find(item=>item.scope.scope_version===o.research_scope.scope_version && item.source_type==="OBSERVED" && item.metric==="SEARCH_VOLUME" && item.coverage>=2);
  const labels:Record<string,string>={positive:"近期有正向记录",zero:"最近有效记录为零",historical:"已过期，需重新观察",unknown:"还缺定量需求依据"};
  const facts=[
    ["需求",demand.page_badge?"单品购买徽标 "+demand.page_badge+"，待核对需求":demand.state==="unknown"&&reviewed("demand")?"历史口径待核对":labels[demand.state]],
    ["趋势",series?"已绑定 "+series.coverage+" 个月搜索量":"待核对连续搜索量"],
    ["对标",reviewed("benchmark")?"材质或形态可能不同":o.decision_analysis.fresh_price_count+" 个直接竞品有近期价格"],
    ["货源",o.summary.match_count?o.summary.match_count+" 条关联货源，逐款核对规格":"还未关联当前方案货源"],
    ["采购价",o.summary.confirmed_quote_count?o.summary.confirmed_quote_count+" 条已核对报价，需确认下单数量":reviewed("estimate")?"仅有估算，需书面询价":"还缺已核对的报价"],
    ["利润试算",!profit?"尚未试算":profit.stale?"资料变化或过期，需重算":"单件 "+usd(profit.base)+" · 保守 "+usd(profit.pessimistic)],
  ];
  return <section aria-label="采购前核对" className="my-3 rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="font-semibold">采购前核对</h2>
      <Link className="text-xs text-teal-800 underline" href={"/keyword-research?keyword="+encodeURIComponent(o.keyword)}>核对关键词与两年趋势</Link>
    </div>
    <dl className="my-3 grid gap-x-6 gap-y-3 sm:grid-cols-2 xl:grid-cols-3">
      {facts.map(([title,detail])=><div className="border-l-2 border-slate-200 pl-3" key={title}><dt className="text-xs text-slate-500">{title}</dt><dd className="mt-1 break-words">{detail}</dd></div>)}
    </dl>
    <p className="border-t pt-2 text-xs leading-5 text-slate-600">{o.status==="archived"?"此机会已归档。":"下一步建议为「"+opportunityStepLabel(o.decision_next_step)+"」。"}机会阶段仅供研究，打样和下单需在候选项目里另行审核。</p>
  </section>
}
