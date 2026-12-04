"use client";

import { useEffect, useRef, useState } from "react";
import { apiRequest } from "@/lib/api";
import type { CandidateWrite } from "@/lib/candidateWrite";
import AmazonCategorySelect from "@/components/ui/AmazonCategorySelect";
import { useAuthStore } from "@/stores/authStore";
import { decodeProfitDraft, encodeProfitDraft, profitDraftKey, restoreProfitDraft, stableIdentity } from "@/lib/profitDraft";

const inputs = [
  ["product_cost", "采购成本 / 销售单位 USD", ""], ["selling_price", "售价假设 USD", ""],
  ["monthly_units", "月销量假设 / 销售单位", "100"], ["shipping_cost", "头程 / 销售单位 USD", "3"],
  ["packaging_cost", "包装 / 销售单位 USD", "0"], ["labeling_qc_cost", "贴标质检 / 销售单位 USD", "0"],
  ["domestic_shipping_cost", "国内运费 / 销售单位 USD", "0"], ["inbound_cost", "入仓 / 销售单位 USD", "0"],
  ["ad_spend_ratio", "广告占售价比例（小数）", "0.1"], ["return_rate", "退货率（小数）", "0.03"],
  ["return_loss_ratio", "每次退货损失占售价（小数）", "0.5"], ["duty_tax_ratio", "关税比例（小数）", "0"],
  ["loss_ratio", "损耗比例（小数）", "0"], ["promotion_ratio", "促销比例（小数）", "0"],
  ["capital_cost_ratio", "资金成本比例（小数）", "0"], ["clearance_loss_ratio", "清仓损失比例（小数）", "0"],
  ["inspection_cost_total", "验货总额 USD", "0"], ["customs_clearance_cost_total", "清关总额 USD", "0"],
  ["sample_cost_total", "样品总额 USD（未知留空）", ""], ["startup_cost_total", "启动总额 USD", "0"],
  ["cash_reserve_total", "现金储备 USD", "0"], ["budget", "首单预算 USD（未知留空）", ""],
  ["order_units", "计划首单数量（未知留空）", ""], ["moq", "MOQ", "1"], ["sample_units", "样品销售单位数量（总额未知时用于试算）", "1"],
  ["weight_lb", "完整销售包装重量 lb", "1"],
] as const;
const initial = Object.fromEntries(inputs.map(([key,,value]) => [key,value]));
const feeFields = [["fba_per_unit","FBA 配送费 / 销售单位 USD"],["storage_per_unit","销售周期仓储总额 / 销售单位 USD"],["referral_rate","佣金率（小数）"],["referral_minimum_per_unit","最低佣金 / 销售单位 USD"],["other_per_unit","其他销售平台费 / 销售单位 USD"]] as const;
const control = "mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-amber-600 focus:outline-none";
type Quote = { confirmation_id: string; quote_id: string; supplier_name?: string; quote_currency?: string; quoted_price?: number | null; moq?: number | null };
type Props = { draftContext?: string; candidateConflict?: boolean; candidateId?: string; candidateWrite?: CandidateWrite; initialCategory?: string; planPriceUsd?: number | null; quotes?: Quote[]; evidence?: {id:string;label:string}[]; onProject?: (project: any) => void };

export default function ProfitWorkbench({ draftContext, candidateConflict = false, candidateId, candidateWrite, initialCategory = "general", planPriceUsd, quotes = [], evidence = [], onProject }: Props) {
  const ownerId = useAuthStore(state => String(state.user?.id || ""));
  const [form,setForm] = useState<Record<string,string>>(initial);
  const [category,setCategory] = useState(initialCategory);
  const categoryEdited=useRef(false);
  useEffect(()=>{if(!categoryEdited.current){setCategory(initialCategory);setReviewed(false);setRequiredFields([]);setResult(null);}},[initialCategory]);
  const [sizeTier,setSizeTier] = useState("");
  const [feeMode,setFeeMode] = useState<"reference"|"confirmed">("reference");
  const [fees,setFees] = useState<Record<string,string>>({fba_per_unit:"",storage_per_unit:"",referral_rate:"",referral_minimum_per_unit:"",other_per_unit:"",source:"",source_reference:"",verified_at:""});
  const [quoteId,setQuoteId] = useState("");
  const [evidenceIds,setEvidenceIds] = useState<string[]>([]);
  const [fx,setFx] = useState({rate:"",source_reference:"",captured_at:""});
  const [reviewed,setReviewed] = useState(false);
  const [requiredFields,setRequiredFields] = useState<string[]>([]);
  const [result,setResult] = useState<any>(null);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [draftNotice,setDraftNotice] = useState("");
  const [draftReady,setDraftReady] = useState("");
  const [draftChanged,setDraftChanged] = useState(false);
  const storageKey = candidateId && ownerId ? profitDraftKey(ownerId,candidateId) : "";
  const context = draftContext || stableIdentity({category:initialCategory,candidateId});
  const identity = stableIdentity({storageKey,context});
  const requestIdentity=stableIdentity({identity,quoteId,evidenceIds,quoteAllowed:!quoteId || quotes.some(item=>item.quote_id===quoteId),allowedEvidence:evidenceIds.filter(id=>evidence.some(item=>item.id===id))});
  const liveIdentity = useRef(requestIdentity); liveIdentity.current=requestIdentity;
  const previousDraft = useRef({key:"",context:""});
  const editEpoch = useRef(0);
  const requestSequence = useRef(0);
  const requestInFlight = useRef(false);
  const mounted = useRef(true);
  useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;requestSequence.current+=1;}},[]);
  const resetInputs = () => {
    setForm({...initial});setCategory(initialCategory);categoryEdited.current=false;setSizeTier("");
    setFees({fba_per_unit:"",storage_per_unit:"",referral_rate:"",referral_minimum_per_unit:"",other_per_unit:"",source:"",source_reference:"",verified_at:""});
    setQuoteId("");setEvidenceIds([]);setFx({rate:"",source_reference:"",captured_at:""});
    setFeeMode("reference");setReviewed(false);setRequiredFields([]);setResult(null);
  };
  const discardDraft = () => {
    try {if(storageKey)localStorage.removeItem(storageKey);} catch {setError("浏览器未能清除旧草稿，请重试；没有修改已归档数据。");return;}
    editEpoch.current+=1;resetInputs();setDraftChanged(false);setDraftNotice("已放弃本候选的未保存输入；已归档事实不受影响。");setError("");
  };
  useEffect(() => {
    if (candidateConflict) { requestSequence.current+=1;requestInFlight.current=false;setBusy(false);setFeeMode("reference"); setReviewed(false); setRequiredFields([]); setResult(null); }
  }, [candidateConflict]);
  const quoteKeys = quotes.map(item => item.quote_id).join("|");
  const evidenceKeys = evidence.map(item => item.id).join("|");
  useEffect(() => {
    const sameCandidate = Boolean(storageKey) && previousDraft.current.key === storageKey;
    previousDraft.current={key:storageKey,context};
    requestSequence.current+=1;requestInFlight.current=false;setBusy(false);editEpoch.current+=1;
    setReviewed(false);setRequiredFields([]);setResult(null);setFeeMode("reference");setError("");
    if(sameCandidate){
      setQuoteId("");setEvidenceIds([]);setFx({rate:"",source_reference:"",captured_at:""});
      setFees(current=>({...current,verified_at:""}));setSizeTier("");setCategory(initialCategory);categoryEdited.current=false;
      setDraftNotice("商品、销售单位或依据范围已变化；旧输入保留供核对，报价、费用与假设确认已取消，请重新选择。");
    } else {
      resetInputs();setDraftChanged(false);setDraftNotice("");
      if(storageKey && candidateId){
        try {
          const draft=decodeProfitDraft(localStorage.getItem(storageKey),ownerId,candidateId);
          if(draft){
            const restored=restoreProfitDraft(draft,context,quotes.map(item=>item.quote_id),evidence.map(item=>item.id),initialCategory);
            const value=restored.values;
            setForm({...initial,...value.form});setCategory(value.category);categoryEdited.current=value.category!==initialCategory;
            setSizeTier(value.sizeTier);setFees(value.fees);setQuoteId(value.quoteId);setEvidenceIds(value.evidenceIds);setFx(value.fx);
            setDraftChanged(true);
            setDraftNotice(restored.invalidated ? "已恢复旧输入，但商品或依据已变化；旧报价、费用与假设确认未恢复，请重新核对。" : "已恢复本候选草稿；费用及假设确认、测算结果均未恢复，请重新核对。");
          }
        } catch {setDraftNotice("本浏览器无法读取草稿；当前页面切换仍会保留输入，请留意刷新或离开页面。");}
      }
    }
    setDraftReady(identity);
  },[storageKey,context]);
  useEffect(()=>{
    if(!storageKey || draftReady!==identity || !draftChanged || !candidateId)return;
    try {localStorage.setItem(storageKey,encodeProfitDraft(ownerId,candidateId,context,{form,category,sizeTier,fees,quoteId,evidenceIds,fx}));}
    catch {setDraftNotice("本浏览器暂时无法保存草稿；当前页面切换仍保留输入，刷新或离开后可能无法恢复。");}
  },[storageKey,identity,draftReady,draftChanged,candidateId,ownerId,context,form,category,sizeTier,fees,quoteId,evidenceIds,fx]);
  useEffect(() => {
    const allowedQuotes = new Set(quoteKeys ? quoteKeys.split("|") : []);
    const allowedEvidence = new Set(evidenceKeys ? evidenceKeys.split("|") : []);
    if (quoteId && !allowedQuotes.has(quoteId)) {
      setQuoteId(""); setFx({rate:"",source_reference:"",captured_at:""}); setFeeMode("reference");
      setReviewed(false); setRequiredFields([]); setResult(null);
      setError("项目范围已变化，原报价不再适用；请重新选择。");
    }
    const retainedEvidence = evidenceIds.filter(id => allowedEvidence.has(id));
    if (retainedEvidence.length !== evidenceIds.length) {
      setEvidenceIds(retainedEvidence); setFeeMode("reference"); setReviewed(false); setRequiredFields([]); setResult(null);
      setError("项目范围已变化，部分证据不再适用；请重新选择。");
    }
  }, [quoteKeys, evidenceKeys, quoteId, evidenceIds]);
  const quote = quotes.find(item => item.quote_id === quoteId);
  const change = (fn: () => void) => { editEpoch.current+=1;setDraftChanged(true);fn(); setReviewed(false); setRequiredFields([]); setResult(null); };
  const calculate = async () => {
    if(requestInFlight.current || candidateConflict || (candidateId && (!ownerId || draftReady!==identity)))return;
    setError("");
    if(quoteId && !quote){setError("所选报价已不适用，请重新选择。");return;}
    if(evidenceIds.some(id=>!evidence.some(item=>item.id===id))){setError("所选证据已不适用，请重新核对。");return;}
    if (!sizeTier) { setError("请选择完整销售包装尺寸等级，再测算费用。"); return; }
    if (form.product_cost === "" || form.selling_price === "") { setError("请填写美元采购成本和售价。"); return; }
    if (feeMode === "confirmed" && [...feeFields.map(([key])=>key),"source","source_reference","verified_at"].some(key => !fees[key]?.trim())) { setError("请填写全部费用、来源、依据及核验时间；未知费用不能填为零。"); return; }
    if (quoteId && quote?.quote_currency === "CNY" && (!fx.rate || !fx.source_reference || !fx.captured_at)) { setError("人民币报价需要填写汇率、来源和时间。"); return; }
    const body: Record<string,unknown> = { marketplace:"US",currency:"USD",category,size_tier:sizeTier, reviewed_assumptions: reviewed ? requiredFields : [] };
    for (const [key] of inputs) body[key] = form[key] === "" ? null : Number(form[key]);
    if (feeMode === "confirmed") body.confirmed_fees = { ...Object.fromEntries(feeFields.map(([key]) => [key,Number(fees[key])])),source:fees.source,source_reference:fees.source_reference,verified_at:new Date(`${fees.verified_at}T00:00:00`).toISOString(),marketplace:"US",currency:"USD",category,size_tier:sizeTier };
    if (quoteId) {
      body.quote_id = quoteId;
      body.fx_context = quote?.quote_currency === "CNY" ? {from_currency:"CNY",to_currency:"USD",rate:Number(fx.rate),source_reference:fx.source_reference,captured_at:new Date(`${fx.captured_at}T00:00:00`).toISOString()} : {from_currency:"USD",to_currency:"USD",rate:1,source_reference:"同币种",captured_at: new Date().toISOString()};
    }
    if (candidateId) body.evidence_ids = evidenceIds;
    const requestedOwner=ownerId;const requestedIdentity=liveIdentity.current;const requestedEpoch=editEpoch.current;const sequence=++requestSequence.current;
    requestInFlight.current=true;setBusy(true);
    try {
      const data = candidateId && candidateWrite
        ? await candidateWrite<any>("/profit-scenarios",{method:"POST",body:JSON.stringify(body)})
        : await apiRequest<any>("/api/v1/profit-calc/calculate",{method:"POST",body:JSON.stringify(body)});
      if(!mounted.current || sequence!==requestSequence.current || requestedIdentity!==liveIdentity.current || String(useAuthStore.getState().user?.id || "")!==requestedOwner)return;
      if(candidateId && data.project?.project_id===candidateId)onProject?.(data.project);
      if(requestedEpoch!==editEpoch.current){setResult(null);setReviewed(false);setRequiredFields([]);setDraftNotice("此前输入的测算已返回；当前草稿已修改，请核对后重新测算。");return;}
      const calculation = candidateId ? data.calculation : data;
      setResult(calculation);
      const nextRequired: string[] = Array.isArray(calculation?.data_policy?.required_review_fields) ? calculation.data_policy.required_review_fields : [];
      if (JSON.stringify(nextRequired) !== JSON.stringify(requiredFields)) setReviewed(false);
      setRequiredFields(nextRequired);
    } catch (e) { if(mounted.current && sequence===requestSequence.current && requestedIdentity===liveIdentity.current)setError(e instanceof Error ? e.message : "测算失败"); }
    finally {if(mounted.current && sequence===requestSequence.current){requestInFlight.current=false;setBusy(false);}}
  };
  const policy = result?.data_policy;
  const first = result?.first_order;
  const money = (v: unknown) => typeof v === "number" ? `$${v.toFixed(2)}` : "未知";
  return <div className="space-y-5">
    {planPriceUsd != null && planPriceUsd > 0 && <button type="button" disabled={busy || candidateConflict || draftReady !== identity} onClick={() => change(() => setForm((current) => ({ ...current, selling_price: String(planPriceUsd) })))} className="btn-light">用当前方案目标售价 {money(planPriceUsd)} 试算</button>}
    <div className="rounded-xl border border-slate-200 bg-white p-5">
      <h3 className="font-semibold text-slate-900">美国站利润与首单现金 · USD</h3>
      <p className="mt-2 text-sm text-slate-500">成本、销量和数量均按完整销售单位计算；售价、销量、广告和退货是情景假设。1688 人民币报价需按有依据的汇率换算，采购成本请明确填写美元。</p>
      {candidateId && <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600"><p>输入草稿仅保存在当前账号的本机浏览器；切换页面不等于归档，只有明确测算才提交。</p>{draftNotice && <p role="status" className="mt-1">{draftNotice}</p>}<button type="button" className="mt-2 text-blue-700 underline disabled:opacity-50" disabled={busy || !draftChanged} onClick={discardDraft}>放弃本候选草稿</button></div>}
      {candidateId && <label className="mt-4 block text-xs text-slate-600">关联已确认报价（可选）<select className={control} value={quoteId} onChange={e=>change(()=>{setQuoteId(e.target.value);setFx({rate:"",source_reference:"",captured_at:""})})}><option value="">不关联报价，仅试算</option>{quotes.map(q=><option key={q.confirmation_id} value={q.quote_id}>{q.supplier_name} · {q.quote_currency || "币种未标注"} {q.quoted_price ?? "未知"}</option>)}</select></label>}
      {candidateId && evidence.length > 0 && <fieldset className="mt-3 rounded-lg border border-slate-200 p-3"><legend className="text-xs text-slate-600">引用本项目证据</legend>{evidence.map(item=><label key={item.id} className="mr-4 inline-flex gap-2 text-xs"><input type="checkbox" checked={evidenceIds.includes(item.id)} onChange={e=>change(()=>setEvidenceIds(e.target.checked?[...evidenceIds,item.id]:evidenceIds.filter(id=>id!==item.id)))}/>{item.label}</label>)}</fieldset>}
      {quoteId && quote?.quote_currency === "CNY" && <div className="mt-3 grid gap-3 sm:grid-cols-3">{[["rate","1 CNY = 多少 USD"],["source_reference","汇率依据"],["captured_at","汇率日期"]].map(([key,label])=><label key={key} className="text-xs text-slate-600">{label}<input type={key==='captured_at'?'date':'text'} className={control} value={fx[key as keyof typeof fx]} onChange={e=>change(()=>setFx({...fx,[key]:e.target.value}))}/></label>)}</div>}
      <div className="mt-4 grid grid-cols-2 gap-3 md:grid-cols-4">{inputs.filter(([key])=>["product_cost","selling_price","monthly_units","budget","order_units","moq"].includes(key)).map(([key,label])=><label key={key} className="text-xs text-slate-600">{label}<input type="number" step="any" min="0" className={control} value={form[key]} onChange={e=>change(()=>setForm({...form,[key]:e.target.value}))}/></label>)}<label className="text-xs text-slate-600">品类<AmazonCategorySelect className={control} value={category} onChange={value=>change(()=>{categoryEdited.current=true;setCategory(value)})} includeAll allValue="general" allLabel="通用商品" /></label><label className="text-xs text-slate-600">完整销售包装尺寸等级<select className={control} value={sizeTier} onChange={e=>change(()=>setSizeTier(e.target.value))}><option value="">请选择完整销售包装尺寸等级</option><option value="standard_small">标准小件</option><option value="standard_large">标准大件</option><option value="oversize">超大件</option></select></label></div>
      {[["物流、包装与重量",["shipping_cost","packaging_cost","labeling_qc_cost","domestic_shipping_cost","inbound_cost","weight_lb"]],["广告、退货与比例假设",["ad_spend_ratio","return_rate","return_loss_ratio","duty_tax_ratio","loss_ratio","promotion_ratio","capital_cost_ratio","clearance_loss_ratio"]],["样品及首单附加现金",["inspection_cost_total","customs_clearance_cost_total","sample_cost_total","startup_cost_total","cash_reserve_total","sample_units"]]].map(([title,keys])=><details key={title as string} className="mt-3 rounded-lg border border-slate-200 p-3"><summary className="cursor-pointer text-sm font-medium">{title as string}</summary><div className="mt-3 grid grid-cols-2 gap-3 md:grid-cols-4">{inputs.filter(([key])=>(keys as string[]).includes(key)).map(([key,label])=><label key={key} className="text-xs text-slate-600">{label}<input type="number" step="any" min="0" className={control} value={form[key]} onChange={e=>change(()=>setForm({...form,[key]:e.target.value}))}/></label>)}</div></details>)}
      <fieldset className="mt-5 rounded-xl border border-slate-200 p-4"><legend className="px-1 text-sm font-semibold">平台费用依据</legend><div className="flex flex-wrap gap-4 text-sm"><label><input type="radio" checked={feeMode==='reference'} onChange={()=>change(()=>setFeeMode('reference'))}/> 历史参考费率 · 仅试算</label><label><input type="radio" checked={feeMode==='confirmed'} onChange={()=>change(()=>setFeeMode('confirmed'))}/> 已核实逐项费用</label></div><p className="mt-2 text-xs text-slate-500">参考费率不是当前官方费率，不能通过勾选变成已核实费用。</p>{feeMode==='confirmed' && <div className="mt-3 grid grid-cols-2 gap-3 md:grid-cols-4">{[...feeFields,["source","来源名称"],["source_reference","来源依据"],["verified_at","核验日期"]].map(([key,label])=><label key={key} className="text-xs text-slate-600">{label}<input type={key==='verified_at'?'date':feeFields.some(([k])=>k===key)?'number':'text'} step="any" className={control} value={fees[key]} onChange={e=>change(()=>setFees({...fees,[key]:e.target.value}))}/></label>)}</div>}</fieldset>
      <details className="mt-4 rounded-xl bg-slate-50 p-4"><summary className="cursor-pointer text-sm font-medium">核对测算假设及当前值</summary>{requiredFields.length === 0 ? <p className="mt-3 text-xs text-slate-500">请先试算，取得本次需要核对的清单。</p> : <><div className="mt-3 grid gap-2 text-xs text-slate-600 sm:grid-cols-2">{requiredFields.map(key=>{const input = inputs.find(([name])=>name===key);return <div key={key}>{input?.[1] || key}：<strong>{form[key] == null || form[key] === '' ? '未知' : form[key]}</strong></div>})}</div><label className="mt-4 flex items-start gap-2 text-sm"><input type="checkbox" checked={reviewed} onChange={e=>{editEpoch.current+=1;setReviewed(e.target.checked);setResult(null)}}/>我已逐项核对上面的当前值及假设</label></>}</details>
      {error && <p role="alert" className="mt-3 text-sm text-red-700">{error}</p>}
      <button type="button" onClick={calculate} disabled={busy || candidateConflict || Boolean(candidateId && (!ownerId || draftReady!==identity))} className="mt-4 rounded-xl bg-[#17211c] px-5 py-2.5 text-sm font-medium text-white disabled:opacity-50">{busy?'计算中…':candidateId?'测算并归档':'测算情景'}</button>
    </div>
    {result && <div className="rounded-xl border border-slate-200 bg-white p-5"><h3 className="font-semibold">{policy?.is_scoring_eligible ? '已核对输入的条件测算' : '情景试算 · 不具备正式评分资格'}</h3><p className="mt-2 text-sm text-slate-600">{policy?.summary}</p>{policy?.missing_input_messages?.length > 0 && <ul className="mt-2 list-disc pl-5 text-sm text-amber-800">{policy.missing_input_messages.map((m:string,i:number)=><li key={i}>{m}</li>)}</ul>}<div className="mt-4 grid gap-3 md:grid-cols-3">{['optimistic','base','pessimistic'].map(key=>{const x=result.scenarios?.[key];return x && <div key={key} className="rounded-lg bg-slate-50 p-3"><p className="text-xs text-slate-500">{x.label}</p><p className="mt-1 text-lg font-semibold">{x.profit_margin_pct == null?'未知':`${x.profit_margin_pct}%`}</p><p className="text-xs text-slate-500">每销售单位利润 {money(x.net_profit_per_unit)}</p></div>})}</div><div className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-4">{[['售价假设',money(result.revenue?.selling_price)],['月收入情景',money(result.revenue?.monthly_revenue)],['月利润情景',money(result.profit?.monthly_profit)],['年利润情景',money(result.profit?.yearly_profit)],['每销售单位利润',money(result.profit?.net_profit_per_unit)],['ROI',result.profit?.roi == null ? '未知' : `${result.profit.roi.toFixed(1)}%`],['盈亏平衡价',money(result.benchmark?.break_even_price)],['10% 利润可承受采购价',money(result.stress_test?.max_purchase_cost_at_10pct_margin)]].map(([label,value])=><div key={String(label)} className="rounded-lg bg-slate-50 p-3"><p className="text-xs text-slate-500">{label}</p><p className="mt-1 font-medium">{value}</p></div>)}</div><details className="mt-4 rounded-lg border border-slate-200 p-3"><summary className="cursor-pointer text-sm font-medium">查看每销售单位费用明细</summary><div className="mt-3 grid grid-cols-2 gap-2 text-sm sm:grid-cols-3">{[['佣金',result.fees?.referral_fee],['FBA 配送',result.fees?.fba_fee],['销售周期仓储',result.fees?.storage_fee],['头程',result.fees?.shipping],['广告假设',result.fees?.ad_spend],['退货损失假设',result.fees?.return_loss],['费用合计',result.fees?.total_fees]].map(([label,value])=><div key={String(label)}>{label}：{money(value)}</div>)}</div></details>{first && <div className="mt-5 rounded-xl border border-slate-200 p-4"><h4 className="text-sm font-semibold">首单现金计划</h4><div className="mt-3 grid grid-cols-2 gap-3 text-sm md:grid-cols-4">{[['预算',money(first.budget)],['请求数量',first.requested_order_units ?? '未知'],['评估数量',first.assessed_order_units ?? '未知'],['建议数量',first.suggested_order_units ?? '未知'],['每销售单位现金需求',money(first.unit_cash_need)],['按单固定支出',money(first.fixed_order_cash)],['资金需求',money(first.capital_required)],['最低起订资金',money(first.minimum_capital_required)],['预算缺口',money(first.budget_shortfall)],['最低起订缺口',money(first.minimum_budget_shortfall)],['可负担数量',first.affordable_units ?? '未知'],['预算状态',({unknown:'预算未知',below_moq:'低于起订要求',insufficient:'预算不足',within_budget:'预算内'} as Record<string,string>)[first.budget_status] || '未知']].map(([label,value])=><div key={String(label)}><p className="text-xs text-slate-500">{label}</p><p className="mt-1 font-medium">{value}</p></div>)}</div><p className="mt-3 text-xs text-slate-500">样品总额按整单计入，不按样品数量重复计费；现金储备不计入利润。</p></div>}</div>}
  </div>;
}
