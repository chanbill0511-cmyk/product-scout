"use client";
import {useEffect, useState} from "react";
import Link from "next/link";
import {apiRequest} from "@/lib/api";
import {intervalLabel, useReadings} from "@/components/runtime/HealthSignal";

const messages:Record<string,string>={
  frontend:"当前网页构建不可用或版本不符，请检查前端实例",standby_web:"备用网页构建未就绪，暂停发布",
  monitor:"采样中断或未按时更新，请检查本机监控服务", monitor_settings:"监控配置无法读取，请检查设置",
  worker:"后台进程心跳异常，检查任务进程与独占锁",
  disk:"可用空间低于 8 GiB，请核对归档后清理临时文件",memory:"后台内存达到 1,536 MiB，请检查持续增长",
  queue:"Amazon 待执行任务达到 10 笔，请检查积压与限流",store:"无法读取队列，请检查数据库",
  version:"当前版本与发布记录不一致",standby:"备用 API 未就绪，暂停版本切换",cache:"缓存连接异常，检查 Redis 和采集服务",
  web:"前端账户入口异常",api:"业务数据库未就绪",scraper:"1688 服务异常",
  web_slow:"前端响应超过 1 秒",api_slow:"后端响应超过 1 秒",scraper_slow:"1688 服务响应超过 1 秒"
};
const events:Record<string,string>={"interrupted-switch-completed":"切换中断后已复核完成",activated:"切换完成",rejected:"预检拒绝",reverted:"切换失败，已回退","automatic-rollback":"自动回退","interrupted-switch-reverted":"中断后已回退","standby-ready":"备用就绪","staging-reverted":"备用部署回退","interrupted-staging-reverted":"备用部署中断后已恢复","worker-rollback":"后台异常回退"};
const stamp=(n:number)=>new Date(n*1000).toLocaleString("zh-CN",{hour12:false});
const card="rounded-2xl border border-slate-200 bg-white p-5";
const unit=(v:number|null|undefined,u:string)=>v==null?"未知":v+" "+u;
function duration(seconds:number){
  const hours=Math.floor(seconds/3600);
  const minutes=Math.floor(seconds/60)%60;
  if(hours)return `${hours} 小时 ${minutes} 分钟`;
  return minutes?`${minutes} 分钟 ${seconds%60} 秒`:`${seconds} 秒`;
}
const percent=(value:number)=>value>0&&value<0.01?"<0.01%":`${Math.floor(value*100)/100}%`;
type Audit={scope:string;projects:number;issues:number;scenarios:number;orders:number;settlements:number;without_breakdown:number;without_quote:number;rows:Array<{id:string;name:string;revision:number;issues:string[];has_breakdown:boolean;quote_linked:boolean}>};

export default function Operations(){
  const {data,error}=useReadings();
  const [audit,setAudit]=useState<Audit|null>(null);
  const [unavailable,setUnavailable]=useState(false);
  const [refresh,setRefresh]=useState(0);
  useEffect(()=>{
    let active=true;
    setUnavailable(false);
    apiRequest<Audit>("/api/v1/dashboard/admission",{cache:"no-store"}).then(v=>{if(active)setAudit(v)}).catch(()=>{if(active)setUnavailable(true)});
    return ()=>{active=false};
  },[refresh]);
  const m=data?.latest;
  const paused=data?.monitoring?.enabled===false;
  const interval=data?.monitoring?.interval_seconds??30;
  const acceptanceMode=interval===(data?.monitoring?.acceptance_interval_seconds??30);
  const windowStart=data?.windows[0]?.observed_since;
  const monitorInterrupted=data?.alerts.includes("monitor");
  const history=data?.history??[];
  const scale=Math.max(20,...history.map(h=>h.ms??0));
  return <main className="mx-auto max-w-6xl space-y-5 py-5 text-sm text-slate-800">
    <header className="flex flex-wrap items-end justify-between gap-3">
      <div><p className="text-xs font-semibold tracking-widest text-teal-800">PRODUCTSCOUT　/　运行中心</p>
      <h1 className="mt-2 font-serif text-3xl font-semibold">运行监控与数据准入</h1></div>
      <div className="text-right text-xs text-slate-500">
        <p>{paused?"自动检查已暂停":`${m?"采样于 "+stamp(m.at):"等待有效采样"} · 每 ${intervalLabel(interval)}检查`}</p>
        <Link href="/settings#runtime-monitoring" className="mt-1 inline-block text-teal-800 underline">监控设置</Link>
      </div>
    </header>
    {error&&<p role="alert" className="rounded-lg bg-rose-100 p-4 text-rose-900">连接异常，以下可能为上一次读数。</p>}
    {data?.alerts.map(a=><p role="alert" key={a} className="rounded-lg bg-amber-100 p-3 text-amber-950">{messages[a]||a}</p>)}
    {m&&<section className="overflow-hidden rounded-2xl bg-[#123638] p-6 text-white">
      <div className="flex flex-wrap justify-between gap-3"><h2 className="text-lg font-semibold">{m.ports.api.version||"版本未知"} · {m.slot==="blue"?"蓝组":m.slot==="green"?"绿组":"未知组"}</h2>
      <span className="text-teal-100">{m.standby?"备用 API 就绪":"备用 API 待核验"} · Redis {m.redis?"已连接":"未连接"}</span></div>
      <dl className="my-6 grid grid-cols-2 gap-5 tabular-nums md:grid-cols-4">
        {Object.entries({"网页账户":unit(m.ports.web.ms,"ms"),"业务就绪":unit(m.ports.api.ms,"ms"),"1688 服务":unit(m.ports.scraper.ms,"ms"),"磁盘可用":unit(m.disk_gib,"GiB")}).map(([k,v])=><div key={k}><dt className="text-xs text-teal-100">{k}</dt><dd className="mt-1 text-2xl font-medium">{v}</dd></div>)}
      </dl>
      <p className="text-xs text-teal-100">最近 {history.length} 次后端响应 · 柱高上限 {scale} ms · 红色表示请求失败</p>
      <div className="mt-3 flex h-16 items-end gap-1 border-b border-teal-600" aria-label="后端响应时间变化">
        {history.map(h=><span key={h.at} title={stamp(h.at)+" · "+unit(h.ms,"ms")} className={"flex-1 rounded-t-sm "+(h.ms==null?"bg-rose-400":"bg-teal-300")} style={{maxWidth:"2rem",height:(h.ms==null?100:Math.max(3,h.ms/scale*100))+"%"}}/>)}
      </div>
      <p className="mt-4 leading-6 text-teal-50">Amazon 排队 {m.queued??"未知"} · 运行 {m.running??"未知"} · 后台心跳间隔 {unit(m.worker_age,"秒")} · 后台内存 {unit(m.rss_mb,"MiB")}</p>
    </section>}
    <section className={card}><h2 className="text-lg font-semibold">持续运行验收</h2>
      {paused || !acceptanceMode ? <p className="mt-2 text-slate-600">开启自动检查并设为每 30 秒，开始新的 24／72 小时验收。</p> : <>
      <p className="mt-1 text-slate-500">保留最近 7 天。进度计至最近一次采样，切换版本或断采超过 65 秒后重新计时。完整窗口出现异常需复核。</p>
      {error?<p className="mt-2 text-xs text-slate-500">暂时无法确认当前进度。</p>
        :monitorInterrupted?<p className="mt-2 text-xs text-amber-800">连续观测已中断，等待有效采样。</p>
        :windowStart!=null?<p className="mt-2 text-xs text-teal-800">本轮连续采样始于 {stamp(windowStart)}</p>
        :data&&<p className="mt-2 text-xs text-slate-500">等待当前版本的连续采样。</p>}
      {data?.windows.map(w=><div key={w.hours} className="mt-3 border-t pt-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <strong>{w.hours} 小时</strong>
          {!error&&!monitorInterrupted&&w.observed_seconds!=null&&w.progress_pct!=null&&<span className="tabular-nums">已连续观测 {duration(w.observed_seconds)} · {percent(w.progress_pct)}</span>}
          <span>{error?"待更新":w.state==="passed"?"通过":w.state==="attention"?"需复核":"待验"}</span>
        </div>
        <p className="mt-1 text-xs text-slate-500">{w.samples} 次采样 · 异常 {w.abnormal} 次{w.max_sample_gap!=null&&` · 采样最长间隔 ${w.max_sample_gap} 秒`}</p>
      </div>)}
      </>}
    </section>
    <div className="grid gap-4 md:grid-cols-2">
      <section className={card}><h2 className="text-lg font-semibold">告警与恢复</h2>
        {data&&!data.incidents.length&&<p className="mt-3 text-slate-500">暂无已记录事件</p>}
        {data?.incidents.map(i=><div key={i.id} className="mt-3 border-t pt-3"><p>{messages[i.code]||i.code}</p><p className="text-xs text-slate-500">{stamp(i.opened)} · {i.closed?"恢复于 "+stamp(i.closed):"待处理"}</p></div>)}</section>
      <section className={card}><h2 className="text-lg font-semibold">近期发布与回滚</h2>
        {data?.events.map((e,i)=><p className="mt-3 border-t pt-3" key={i}>{events[e.action]||e.action} · {e.slot==="blue"?"蓝组":"绿组"}<span className="block text-xs text-slate-500">{stamp(e.time)}</span></p>)}</section>
    </div>
    <section className={card}>
      <div className="flex flex-wrap justify-between gap-2"><h2 className="text-lg font-semibold">财务核对与准入</h2><button onClick={()=>setRefresh(v=>v+1)} className="text-teal-800 underline">重新核对</button></div>
      {unavailable?<p role="alert">无法读取财务依据，请稍后重试。</p>:audit?<><p className="my-3 rounded-lg bg-amber-50 p-3 text-amber-950">{audit.scope==="test"?"测试工作区，禁止据此放行真实交易。":"正式准入须另行审批。"} 仅核对已保存明细的算术一致性，各复盘期间不累加。</p>
      <p>{audit.projects} 个候选 · 已核对 {audit.scenarios} 组情景、{audit.orders} 笔采购、{audit.settlements} 份结算 · 差异 {audit.issues} 项</p>
      <details className="mt-3"><summary className="cursor-pointer text-teal-800">缺少费用明细 {audit.without_breakdown} 个 · 未关联报价 {audit.without_quote} 个</summary>
      {audit.rows.map(r=><Link key={r.id} href={"/candidates/"+r.id+"?workspace=profit-risk"} className="mt-2 flex flex-wrap justify-between gap-2 border-t py-2"><span>{r.name} · V{r.revision}</span><span>{r.issues.length?"存在差异":r.has_breakdown?"已核明细":"待补明细"} · {r.quote_linked?"已关联报价":"待补报价"}</span></Link>)}</details></>:<p>正在核对…</p>}
    </section>
  </main>
}
