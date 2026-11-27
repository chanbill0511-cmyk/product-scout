"use client";

import {useEffect,useRef,useState} from "react";
import {apiRequest} from "@/lib/api";
import type {CandidateWrite} from "@/lib/candidateWrite";

type Ref={kind:string;id:string;label:string;opportunity_id?:string};
type Fact={fact_id:string;domain:string;field:string;label:string;value:number|string|null;unit:string;source_type:string;is_scoring_eligible:boolean;captured_at:string|null;period:string|null;evidence_refs:Ref[]};
type Change={change_id:string;label:string;before:Fact|null;after:Fact|null;status:"observed_change"|"plan_change"|"research_change"|"not_comparable";delta:number|null;reason_messages:string[]};
type Note={text:string;cited_fact_ids:string[]};
type Brief={support?:Note[];concerns?:Note[];inquiry_draft?:Note[];questions?:string[]};
type PriceChange={asin:string;opportunity_id:string;before:number;after:number;drop_pct:number;before_at:string;after_at:string;before_snapshot_id:string;after_snapshot_id:string;after_status:string};
type Changes={reference_price_changes?:PriceChange[];supplier_quote_expiry?:{quoted_at:string;due_at:string;basis:string}|null;revision:number;before_snapshot_id:string|null;items:Change[];limitations:string[];decision_brief?:Brief;brief_facts?:Fact[]};
type Digest={revision:number;scope:unknown;facts:Fact[];readiness_gaps:unknown[];limitations:string[];decision_brief?:Brief};
type Summary=Brief & {summary_id:string;based_on_revision:number;assessment_id:string|null;scope:unknown;created_at:string;mode:"evidence"|"ai";digest:Digest;model:string|null;hypotheses:Note[];versions:{digest:string;prompt?:string}};
type Detached={result_id:string;created_at:string;mode:"evidence"|"ai";model:string|null;based_on_revision:number};
type Props={projectId:string;revision:number;write:CandidateWrite;onProject:(project:any)=>void;candidateConflict:boolean};
const statusLabel:Record<Change["status"],string>={observed_change:"观察到的变化",plan_change:"计划变化",research_change:"研究线索变化",not_comparable:"不可比较"};
const source:Record<string,string>={OBSERVED:"实测",DERIVED:"派生",INFERRED:"推断",UNKNOWN:"未知"};
const risk:Record<string,string>={CLEARED:"已人工复核，当前未发现阻断",BLOCKED:"阻断",NEEDS_REVIEW:"待复核"};
const when=(s:string|null|undefined)=>s ? new Date(s).toLocaleString("zh-CN") : "时间未知";
function value(f:Fact|null){if(!f || f.value==null)return "未知";if(typeof f.value === "string")return risk[f.value] || f.value;if(f.unit === "ratio")return `${Number((f.value*100).toFixed(3))}%`;if(f.unit === "percent")return `${f.value}%`;const suffix:Record<string,string>={searches:"次搜索",units:"销售单位",rank:"名",reviews:"条评价",listings:"个商品",USD:"美元", "USD/listing":"美元 / 商品", "USD/sales_unit":"美元 / 销售单位", "CNY/sales_unit":"元 / 销售单位"};return `${f.value}${suffix[f.unit] ? ` ${suffix[f.unit]}` : ""}`;}
function refLink(projectId:string,r:Ref){if(r.kind === "market_import")return `/api/v1/import/market/${encodeURIComponent(r.id)}/raw`;if(r.kind === "amazon_official_snapshot")return `/api/v1/candidates/${encodeURIComponent(projectId)}/amazon-official/${encodeURIComponent(r.id)}`;if(r.kind === "opportunity_research" && r.opportunity_id)return `/opportunities/${encodeURIComponent(r.opportunity_id)}?workspace=references&anchor=opportunity-research&decision_research=${encodeURIComponent(r.id)}`;const location:Record<string,[string,string]>={market_binding:["amazon","market-binding"],demand_bundle:["amazon","market-binding"],supplier_quote:["supply","supplier-confirmations"],risk_review:["profit-risk","risk-review"],assessment_snapshot:["cockpit","gate-overview"],profit_scenario:["profit-risk","profit-scenarios"],concept_economics:["cockpit","concept-economics"]};const target=location[r.kind];return target ? `/candidates/${encodeURIComponent(projectId)}?workspace=${target[0]}&anchor=${target[1]}` : null;}
function FactDetails({fact,projectId}:{fact:Fact|null;projectId:string}){if(!fact)return <span className="text-slate-400">未知</span>;return <div><p className="font-medium text-slate-800">{value(fact)}</p><p className="mt-1 text-xs text-slate-500">{source[fact.source_type] || "来源未标注"} · {fact.is_scoring_eligible ? "可参与评估" : "不参与正式评估"} · {when(fact.captured_at)}{fact.period ? ` · 周期 ${fact.period}` : ""}</p><div className="mt-1 flex flex-wrap gap-x-3 gap-y-1">{fact.evidence_refs?.map(r=>{const href=refLink(projectId,r);return href ? <a key={`${r.kind}-${r.id}`} href={href} target="_blank" rel="noreferrer" className="text-xs text-amber-800 underline">{r.label || "查看依据"}</a> : <span key={`${r.kind}-${r.id}`} className="text-xs text-slate-500">{r.label || "已归档依据"}</span>})}</div></div>}

function DecisionBrief({brief,facts,projectId}:{brief:Brief;facts:Fact[];projectId:string}){
  const groups = [["支持继续验证",brief.support], ["需要留意",brief.concerns], ["供应商询价草稿",brief.inquiry_draft]] as const;
  const byId = new Map(facts.map((fact) => [fact.fact_id, fact]));
  return <div className="mt-3 space-y-3 text-sm">{groups.map(([label,notes]) => notes?.length ? <div key={label}>
    <p className="font-medium text-slate-800">{label}</p>
    <ul className="mt-1 space-y-2">{notes.map((note,index) => <li key={index} className="border-l border-slate-200 pl-3">
      <p>{note.text}</p>
      {note.cited_fact_ids.map((id) => {const fact=byId.get(id);return fact ? <details key={id} className="text-xs"><summary className="cursor-pointer text-blue-700">{fact.label}</summary><FactDetails fact={fact} projectId={projectId}/></details> : null;})}
    </li>)}</ul>
  </div> : null)}{brief.questions?.length ? <div><p className="font-medium text-slate-800">待核对问题</p><ul className="ml-4 mt-1 list-disc text-slate-600">{brief.questions.map((text,index) => <li key={index}>{text}</li>)}</ul></div> : null}</div>;
}

export default function EvidenceChanges({projectId,revision,write,onProject,candidateConflict}:Props){
  const [changes,setChanges]=useState<Changes|null>(null);const [history,setHistory]=useState<Summary[]>([]);const [detached,setDetached]=useState<Detached[]>([]);const [error,setError]=useState("");const [notice,setNotice]=useState("");const [busy,setBusy]=useState(false);const [mode,setMode]=useState<"evidence"|"ai">("evidence");const [model,setModel]=useState("ollama-qwen");const [unbound,setUnbound]=useState<Summary|null>(null);const [resultId,setResultId]=useState<string|null>(null);const [openId,setOpenId]=useState<string|null>(null);
  const request=useRef<{id:string;revision:number;mode:string;model:string}|null>(null);const loadSequence=useRef(0);
  const load=async()=>{const sequence=++loadSequence.current;try{const [c,h,d]=await Promise.all([apiRequest<Changes>(`/api/v1/candidates/${projectId}/changes`),apiRequest<{summaries:Summary[]}>(`/api/v1/candidates/${projectId}/evidence-summaries`),apiRequest<{results:Detached[]}>(`/api/v1/candidates/${projectId}/evidence-summary-results`)]);if(sequence!==loadSequence.current)return;setChanges(c);setHistory(h.summaries);setDetached(d.results);setError("");}catch{if(sequence===loadSequence.current)setError("变化或摘要历史读取失败，请稍后重试。");}};
  useEffect(()=>{void load();},[projectId,revision]);
  const save=async()=>{if(candidateConflict||busy)return;setBusy(true);setError("");setNotice("");const prior=request.current;const identity=prior || {id:crypto.randomUUID(),revision,mode,model};request.current=identity;try{const data=await write<{project:any;summary:Summary;reused:boolean}>("/evidence-summaries",{method:"POST",body:JSON.stringify({mode:identity.mode,request_id:identity.id,...(identity.mode === "ai" ? {model:identity.model} : {})})},identity.revision);onProject(data.project);setOpenId(data.summary.summary_id);setResultId(null);setUnbound(null);setNotice(data.reused ? "已读取同一次请求的结果，没有重复生成。" : "摘要已归档；内容固定关联生成时的资料版本。");request.current=null;await load();}catch(e){const id=(e as {resultId?:string})?.resultId;if(id){setResultId(id);try{const data=await apiRequest<{summary:Summary;attachment_status:string}>(`/api/v1/candidates/${projectId}/evidence-summary-results/${encodeURIComponent(id)}`);setUnbound(data.summary);}catch{setError("项目发生冲突，结果已保留但暂时读取失败；请用下方按钮重新读取，勿重新生成。");}}else setError(e instanceof Error ? e.message : "摘要生成失败，请检查运行设置。");}finally{setBusy(false);}};
  const readUnbound=async(id=resultId)=>{if(!id)return;setResultId(id);try{const d=await apiRequest<{summary:Summary}>(`/api/v1/candidates/${projectId}/evidence-summary-results/${encodeURIComponent(id)}`);setUnbound(d.summary);setError("");requestAnimationFrame(()=>document.getElementById("unbound-summary")?.scrollIntoView({behavior:"smooth",block:"start"}));}catch{setError("保留结果暂时不可读取，请稍后重试读取。");}};
  return <section id="evidence-changes" tabIndex={-1} className="rounded-2xl border border-slate-200 bg-white p-6"><div className="flex flex-wrap items-start justify-between gap-3"><div><h2 className="mt-1 text-2xl font-semibold">变化与证据摘要</h2><p className="mt-2 text-sm text-slate-500">变化按原始依据和口径比较；计划、研究线索与实际观察分别呈现。</p></div><button type="button" className="btn-light" onClick={()=>void load()}>重新读取</button></div>
    {changes?.revision === revision && (!!changes.reference_price_changes?.length || changes.supplier_quote_expiry) &&
      <section className="mt-4 border-y border-slate-200 py-3" aria-label="报价与时效复核">
        <h3 className="text-sm font-semibold">报价与时效复核</h3>
        {changes.reference_price_changes?.map(item => <div key={item.asin} className="border-b border-slate-200 py-2 text-sm">
          <p className="font-medium">Amazon {item.asin} · 报价下限下降 {item.drop_pct}%</p>
          <div className="mt-1 flex flex-wrap gap-3 text-xs">
            {([[item.before,item.before_at,item.before_snapshot_id,"原依据"],[item.after,item.after_at,item.after_snapshot_id,"最新归档"]] as const).map(([amount, at, id, label]) =>
              <a key={id} className="text-primary-700 underline" href={refLink(projectId,{kind:"opportunity_research",id,label,opportunity_id:item.opportunity_id}) || undefined}>
                {label} USD {amount.toFixed(2)} · {when(at)}
              </a>)}
          </div>
          <p className="mt-1 text-xs text-slate-600">美国站新品 · 不含运费{item.after_status === "historical" && " · 最新归档已过有效期"}</p>
        </div>)}
        {changes.supplier_quote_expiry && <div className="py-2 text-sm">
          <p>{changes.supplier_quote_expiry.basis} · 已到期</p>
          <p className="text-xs text-slate-600">确认 {when(changes.supplier_quote_expiry.quoted_at)} · 到期 {when(changes.supplier_quote_expiry.due_at)}</p>
          <a className="text-xs text-primary-700 underline" href={refLink(projectId,{kind:"supplier_quote",id:"",label:""}) || undefined}>核对供应商报价</a>
        </div>}
      </section>}
    {changes?.revision === revision && changes?.decision_brief && <DecisionBrief brief={changes.decision_brief} facts={changes.brief_facts || []} projectId={projectId}/>}
    {error && <div role="alert" className="mt-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900"><p>{error}</p>{request.current && !resultId && <button type="button" className="mt-2 text-xs underline" disabled={candidateConflict} onClick={()=>{request.current=null;setError("");setNotice("可发起新请求；AI 新请求会消耗额度。");}}>放弃本次请求，准备新请求</button>}</div>}{notice && <p className="mt-3 text-sm text-emerald-700">{notice}</p>}
    <div className="mt-4 space-y-3">{changes && <p className="text-xs text-slate-500">变化依据版本 {changes.revision}{changes.revision !== revision ? ` · 当前候选已更新至 ${revision}，需核对最新变化` : ""}</p>}{!changes ? <p className="text-sm text-slate-400">正在读取变化…</p> : changes.items.length===0 ? <p className="text-sm text-slate-500">暂无可展示的变化；证据不足或尚无比较基线时可继续收集资料。</p> : changes.items.map(item=><div key={item.change_id} className="rounded-xl border border-slate-200 p-4"><div className="flex flex-wrap items-center justify-between gap-2"><p className="font-medium text-slate-900">{item.label}</p><span className="rounded-full bg-slate-100 px-2 py-1 text-xs text-slate-600">{statusLabel[item.status]}</span></div><div className="mt-3 grid gap-3 md:grid-cols-2"><div><p className="mb-1 text-xs text-slate-400">之前</p><FactDetails fact={item.before} projectId={projectId}/></div><div><p className="mb-1 text-xs text-slate-400">现在</p><FactDetails fact={item.after} projectId={projectId}/></div></div>{item.delta != null && <p className="mt-2 text-xs text-slate-600">差值：{item.after?.unit === "ratio" ? `${Number((item.delta*100).toFixed(3))} 个百分点` : item.after?.unit === "percent" ? `${item.delta} 个百分点` : item.delta}</p>}{item.reason_messages?.length>0 && <p className="mt-2 text-xs text-amber-800">{item.reason_messages.join("；")}</p>}</div>)}{changes?.limitations?.map((s,i)=><p key={i} className="text-xs text-slate-500">{s}</p>)}</div>
    <div className="mt-6 border-t border-slate-100 pt-5"><h3 className="font-semibold text-slate-900">生成摘要</h3><p className="mt-1 text-xs leading-5 text-slate-500">证据摘要无需模型调用。AI 可起草支持理由、反对理由、待核实问题和询价内容。使用前请在连接与配置中启用独立额度。</p><div className="mt-3 flex flex-wrap items-end gap-3"><label className="text-xs text-slate-600">摘要方式<select aria-label="摘要方式" disabled={busy || !!resultId} value={mode} onChange={e=>{setMode(e.target.value as "evidence"|"ai");request.current=null;setResultId(null);setUnbound(null);}} className="field mt-1"><option value="evidence">证据摘要（不调用模型）</option><option value="ai">AI 辅助摘要</option></select></label>{mode === "ai" && <label className="text-xs text-slate-600">模型<select aria-label="模型" disabled={busy || !!resultId} value={model} onChange={e=>{setModel(e.target.value);request.current=null;setResultId(null);setUnbound(null);}} className="field mt-1"><option value="ollama-qwen">本地 Ollama Qwen</option><option value="gpt-6-luna">云端 GPT-6 Luna</option></select></label>}<button type="button" onClick={()=>void save()} disabled={busy||candidateConflict||!!resultId} className="btn-dark disabled:opacity-50">{busy ? "生成中…" : mode === "evidence" ? "生成证据摘要" : "生成 AI 辅助摘要"}</button></div>{mode === "ai" && <p className="mt-2 text-xs text-amber-800">每次新的模型 HTTP 尝试消耗独立额度；云模型可能产生费用。失败或冲突不会自动重试。</p>}{resultId && <div id="unbound-summary" className="mt-3 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900"><p>生成期间项目已变化；结果保留但未绑定，不能直接当作当前资料。</p><button type="button" className="mt-2 text-xs underline" onClick={()=>void readUnbound()}>重新读取保留结果</button>{unbound && <SummaryDetail summary={unbound} projectId={projectId} />}<button type="button" disabled={candidateConflict} className="ml-4 mt-2 text-xs underline disabled:opacity-50" onClick={()=>{request.current=null;setResultId(null);setUnbound(null);setNotice("可发起新摘要；AI 新请求会消耗额度。");}}>已核对，开始新摘要</button></div>}</div>
    <div className="mt-6 border-t border-slate-100 pt-5"><h3 className="font-semibold text-slate-900">历史摘要</h3>{detached.length > 0 && <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50 p-3"><p className="text-xs font-medium text-amber-900">未绑定的保留结果（不会覆盖候选）</p>{detached.map(item=><button type="button" key={item.result_id} className="mt-2 block text-left text-xs text-amber-800 underline" onClick={()=>void readUnbound(item.result_id)}>{item.mode === "ai" ? "AI 辅助摘要" : "证据摘要"} · {when(item.created_at)} · 依据版本 {item.based_on_revision}</button>)}</div>}{history.length ? <div className="mt-3 space-y-2">{history.map(item=><div key={item.summary_id} className="rounded-xl border border-slate-200 p-3"><button type="button" className="w-full text-left text-sm font-medium" onClick={()=>setOpenId(openId===item.summary_id?null:item.summary_id)}>{item.mode === "ai" ? "AI 辅助摘要" : "证据摘要"} · {when(item.created_at)} · 依据版本 {item.based_on_revision}</button>{openId===item.summary_id && <SummaryDetail summary={item} projectId={projectId}/>}</div>)}</div> : <p className="mt-2 text-sm text-slate-500">尚无归档摘要。</p>}</div>
  </section>;
}

function SummaryDetail({ summary, projectId }: { summary: Summary; projectId: string }) {
  const facts = summary.digest?.facts || [];
  const scope = (summary.scope || {}) as any;
  const identity = scope.source_identity || {};
  const explanation = summary.mode === "ai"
    ? { support: summary.support, concerns: summary.concerns, questions: summary.questions, inquiry_draft: summary.inquiry_draft }
    : summary.digest?.decision_brief;
  return <div className="mt-3 space-y-3 text-xs leading-5 text-slate-600">
    <p>依据版本 {summary.based_on_revision} · {when(summary.created_at)} · {summary.mode === "ai" ? `AI 辅助（${summary.model || "模型未知"}），待人工核对` : "证据摘要"}。内容保留生成时的资料。</p>
    <p>当时范围：{scope.marketplace || "站点未知"} · {scope.keyword || "关键词未知"} · ASIN {scope.asin || "未绑定"}{identity.variant?.name ? ` · ${identity.variant.name}` : ""}{identity.sales_unit?.label ? ` · ${identity.sales_unit.label}（${identity.sales_unit.units_per_sale} 件）` : ""}</p>
    {explanation && <DecisionBrief brief={explanation} facts={facts} projectId={projectId} />}
    {summary.hypotheses?.map((h, i) => <div key={i} className="rounded-lg border border-amber-200 bg-amber-50 p-3">
      <p className="font-semibold text-amber-900">待核验假设：{h.text}</p>
      {h.cited_fact_ids.map((id) => { const fact = facts.find((item) => item.fact_id === id); return fact && <details key={id}><summary className="cursor-pointer text-blue-700">{fact.label}</summary><FactDetails fact={fact} projectId={projectId}/></details>; })}
    </div>)}
    <details className="rounded-lg bg-slate-50 p-3"><summary className="cursor-pointer font-medium">生成时的证据（{facts.length} 项）</summary>
      {facts.map((fact) => <div key={fact.fact_id} className="mt-2 border-t border-slate-200 pt-2"><p className="font-medium text-slate-800">{fact.label}</p><FactDetails fact={fact} projectId={projectId}/></div>)}
    </details>
    {summary.digest?.limitations?.map((item, i) => <p key={i}>{item}</p>)}
  </div>;
}
