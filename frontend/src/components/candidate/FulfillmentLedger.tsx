"use client";

import { useEffect, useRef, useState } from "react";
import { apiRequest } from "@/lib/api";

const titles = { SAMPLE: "样品验收", ORDER: "采购单", PURCHASE: "到货验收", LAUNCH: "上架批次" };
type Kind = keyof typeof titles;
type Row = { record_id:string; type:string; occurred_at:string; notes:string; fulfillment?:Record<string, any> };
type Lesson = {source_id:string; review_id:string; name:string; text:string; retrospective:boolean; horizon_days:number};
type Props = {
  project:{project_id:string; execution_records:Row[]; tasks:unknown[]};
  busy:string;
  post:(key:string, suffix:string, body:unknown, success:string)=>Promise<boolean>;
};
const parents = {ORDER:"SAMPLE", PURCHASE:"ORDER", LAUNCH:"PURCHASE"};
const button = "rounded-lg bg-slate-900 px-4 py-2 text-sm text-white disabled:opacity-40";
export function FulfillmentLedger({project,busy,post}:Props) {
  const [kind, setKind] = useState<Kind>("SAMPLE");
  const [lessons, setLessons] = useState<Lesson[] | null>(null);
  const [failed, setFailed] = useState(false);
  const request = useRef("");
  const id = project.project_id;
  useEffect(()=>{
    let active=true;
    apiRequest<Lesson[]>("/api/v1/candidates/"+id+"/review-lessons")
      .then(items=>{if(active)setLessons(items)})
      .catch(()=>{if(active)setFailed(true)});
    return ()=>{active=false};
  },[id]);
  const rows=project.execution_records.filter(r=>r.fulfillment);
  const remaining=(r:Row)=>Number(r.fulfillment?.accepted ?? r.fulfillment?.quantity) -
    rows.reduce((n,x)=>n+(x.fulfillment?.parent_id===r.record_id ? x.fulfillment.quantity : 0),0);
  const choices=kind==="SAMPLE"?[]:rows.filter(r=>r.type===parents[kind] &&
    (r.type==="SAMPLE" ? r.fulfillment?.result==="passed" : remaining(r)>0));
  return <section className="rounded-2xl border border-slate-200 bg-white p-5 text-sm">
    <h2 className="font-serif text-2xl font-semibold">批次执行台账</h2>
    <p className="mt-2 text-slate-600">仅登记测试单据，不会付款、联系供应商或发布商品。数量按销售单位填写。采购和上架会复核报价、风险与首单预算。</p>
    <div className="my-4 flex flex-wrap gap-2">{(Object.keys(titles) as Kind[]).map((k,i)=>
      <button key={k} disabled={!!busy} aria-pressed={kind===k} onClick={()=>{request.current="";setKind(k)}}
        className={"rounded-lg px-3 py-2 "+(k===kind?"bg-teal-900 text-white":"bg-slate-100")}>{i+1} · {titles[k]}</button>)}</div>
    <form key={kind} className="grid gap-3 md:grid-cols-3" onChange={()=>{request.current=""}} onSubmit={async e=>{
      e.preventDefault();
      const form=e.currentTarget;
      const {notes,...raw}=Object.fromEntries(new FormData(form));
      const data:Record<string,unknown>={...raw,step:kind};
      for(const field of ["quantity","rejected"]) if(field in raw)data[field]=Number(raw[field]);
      request.current ||= crypto.randomUUID();
      if(await post("ledger","/execution-records",{type:kind,notes,data,request_id:request.current},titles[kind]+"已登记。")){
        request.current="";form.reset();
      }
    }}>
      <label>单据编号<input className="field" required maxLength={120} name="reference"/></label>
      {kind==="SAMPLE"?<label>样品结果<select className="field" required name="result" defaultValue="">
        <option value="">请选择</option><option value="passed">合格</option><option value="failed">不合格</option></select></label>:<>
        <label>上一步单据<select required className="field" name="parent_id" defaultValue="">
          <option value="">{choices.length?"请选择单据":"暂无可用单据"}</option>
          {choices.map(r=><option value={r.record_id} key={r.record_id}>{r.fulfillment?.reference}{kind!=="ORDER"?" · 剩余 "+remaining(r):""}</option>)}</select></label>
        <label>数量<input className="field" type="number" min="1" step="1" required name="quantity"/></label>
      </>}
      {kind==="ORDER"&&<label>审批凭据编号<input className="field" required name="approval_reference"/></label>}
      {kind==="PURCHASE"&&<label>拒收数量<input className="field" required type="number" min="0" step="1" name="rejected"/></label>}
      {kind==="LAUNCH"&&<><label>卖家 SKU<input className="field" required name="seller_sku"/></label>
        <label>上架 ASIN<input className="field" required pattern="[A-Z0-9]{10}" name="listing_asin"/></label></>}
      <label>核对说明<input className="field" required name="notes"/></label>
      <div className="self-end"><button disabled={!!busy || (kind!=="SAMPLE"&&!choices.length)} className={button}>登记{titles[kind]}</button></div>
    </form>
    {rows.slice().reverse().map(r=>{
      const f=r.fulfillment!;
      const parent=rows.find(x=>x.record_id===f.parent_id);
      return <div key={r.record_id} className="mt-3 break-words border-t pt-3">
        <strong>{titles[f.step as Kind]} · {f.reference}</strong> {parent && " ← "+parent.fulfillment?.reference}
        {r.type==="SAMPLE"?(f.result==="passed"?" · 合格":" · 不合格"):" · 数量 "+f.quantity}
        {r.type==="ORDER"&&" · "+f.supplier+" · 货款 "+f.currency+" "+f.goods_total+" · 待收 "+remaining(r)+" · 审批 "+f.approval_reference}
        {r.type==="PURCHASE"&&" · 拒收 "+f.rejected+" · 合格 "+f.accepted+" · 待上架 "+remaining(r)}
        {r.type==="LAUNCH"&&" · "+f.seller_sku+" / "+f.listing_asin}
        <p className="text-xs text-slate-500">{new Date(r.occurred_at).toLocaleString()} · {r.notes}</p>
      </div>
    })}
    <h3 className="mt-6 border-t pt-4 font-semibold">同站点、关键词和类目的复盘建议</h3>
    <p className="mt-1 text-xs text-slate-500">{failed?"读取失败，请刷新重试":!lessons?"正在读取":lessons.length?"采纳后生成核对任务，不改变评分。":"暂无完整复盘建议"}</p>
    {lessons?.map(l=>{
      const used=project.tasks.some((t:any)=>t.review_origin?.review_id===l.review_id);
      return <div key={l.review_id} className="mt-3 flex flex-wrap items-center justify-between gap-2 bg-slate-50 p-3">
        <div><a href={"/candidates/"+l.source_id+"?workspace=review"} className="text-teal-800 underline">{l.name} · {l.horizon_days} 天{l.retrospective?" · 事后补记":""}</a><p>{l.text}</p></div>
        <button className={button} disabled={used||!!busy} onClick={()=>post("lesson","/review-lessons/"+l.source_id+"/"+l.review_id,{},"复盘建议已加入核对任务。")}>{used?"已采纳":"加入核对任务"}</button>
      </div>
    })}
  </section>
}

const fees:Record<string,string>={referral_fee:"佣金",fba_fee:"配送",storage_fee:"仓储",other_platform_fee:"平台其他",shipping:"头程",ad_spend:"广告",return_loss:"退货损失",packaging_cost:"包装",labeling_qc_cost:"贴标质检",duty_tax:"税费",loss_cost:"损耗",domestic_shipping_cost:"境内运输",inbound_cost:"入仓",promotion_cost:"促销",capital_cost:"资金占用",clearance_loss:"清仓损失",fixed_order_expense_per_unit:"首单固定费用分摊",total_fees:"费用合计（不含采购）"};
export function ScenarioLedger({cost}:{cost:any}){
  if(!cost?.scenario_breakdowns?.base)return null;
  const keys=["optimistic","base","pessimistic"];
  const line=(title:string,get:(k:string)=>number)=><tr key={title} className="border-t"><th className="py-2 text-left font-medium">{title}</th>{keys.map(k=><td key={k}>{get(k)?.toFixed(2)??"—"}</td>)}</tr>;
  return <details className="rounded-xl border bg-white p-4 text-sm">
    <summary className="cursor-pointer font-semibold">已保存的三情景对账表 · 每销售单位 USD</summary>
    <p className="my-3 text-slate-600">历史试算，仅供核对。首单资金 {cost.first_order?.capital_required} USD。当前资格见决策驾驶舱。</p>
    <table className="w-full text-right tabular-nums"><thead><tr><th/>{keys.map(k=><th key={k}>{cost.scenarios[k].label}</th>)}</tr></thead>
      <tbody>{line("售价",k=>cost.scenarios[k].selling_price)}{line("采购",k=>cost.scenario_breakdowns[k].product_cost)}
      {Object.entries(fees).map(([field,label])=>line(label,k=>cost.scenario_breakdowns[k].fees[field]))}
      {line("单件净利润",k=>cost.scenarios[k].net_profit_per_unit)}{line("净利率 (%)",k=>cost.scenarios[k].profit_margin_pct)}</tbody></table>
  </details>
}

export const statementFields={gross_sales:"销售总额（退款前）",refunds:"退款",goods_cost:"已售商品成本",shipping:"运输费",platform_fees:"平台费",advertising:"广告费",other_costs:"其他扣款",returned_units:"退货数量"};
export function localSecond(value?:string){
  if(!value)return "";
  const d=new Date(value);
  return Number.isNaN(d.getTime())?"":new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,19);
}
export function exactBoundary(value:string,original?:string){
  return original && new Date(value).getTime()===new Date(localSecond(original)).getTime()?original:new Date(value).toISOString();
}
