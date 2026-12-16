"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ArrowRight, CheckCircle2, CircleAlert, Clock3, LoaderCircle, RotateCw, Settings2 } from "lucide-react";
import { apiRequest } from "@/lib/api";
import { candidateWorkspaceHref } from "@/lib/journeyNavigation";
import { searchesToReview, sourcingAction, type ScraperStatus } from "@/lib/operations";
import type { Readings } from "./HealthSignal";

type Candidate = {
  id: string;
  name: string;
  revision: number;
  issues: string[];
  quote_issues: string[];
  has_breakdown: boolean;
  quote_linked: boolean;
};

type Audit = {
  scope: string;
  projects: number;
  issues: number;
  scenarios: number;
  orders: number;
  settlements: number;
  rows: Candidate[];
};

const panel = "rounded-2xl border border-slate-200 bg-white px-5 py-5 sm:px-6";
const textLink = "font-medium text-teal-800 hover:underline";
const primary = "inline-flex items-center justify-center gap-2 rounded-lg bg-white px-4 py-2.5 font-semibold text-teal-950 transition hover:bg-teal-50 disabled:opacity-60";
const date = (time: string) => new Date(time).toLocaleString("zh-CN", { hour12: false });
const reasons: Record<string, string> = {
  AUTH_REQUIRED: "登录或验证未完成", PAGE_BUDGET_EXCEEDED: "历史访问限制", COLLECTION_PAUSED: "连续异常，采集已暂停", TIMEOUT: "采集超时",
  EMPTY_RESULT: "未取得商品", RESULT_NOT_PARSED: "商品解析失败", PROCESS_INTERRUPTED: "采集中断",
};

function StateRow({ name, detail, state, good }: {
  name: string; detail: string; state: string; good?: boolean;
}) {
  const Icon = good == null ? Clock3 : good ? CheckCircle2 : CircleAlert;
  return <div className="flex items-center justify-between gap-4 py-4 last:pb-0">
    <div><h3 className="font-medium">{name}</h3><p className="mt-1 text-xs leading-5 text-slate-500">{detail}</p></div>
    <span className={"flex shrink-0 items-center gap-1.5 text-xs font-medium " +
      (good == null ? "text-slate-500" : good ? "text-teal-700" : "text-amber-800")}>
      <Icon size={15} />{state}
    </span>
  </div>;
}

function AuditGroup({ title, rows, quote = false }: { title: string; rows: Candidate[]; quote?: boolean }) {
  if (!rows.length) return <div className="flex justify-between py-3.5"><span>{title}</span><span className="text-slate-500">0 个</span></div>;
  return <details className="py-3.5">
    <summary className="cursor-pointer font-medium text-teal-900">{title}<span className="float-right tabular-nums">{rows.length} 个</span></summary>
    <ul className="mt-3 space-y-3">{rows.map(row =>
      <li key={row.id} className="break-words rounded-lg bg-slate-50 p-3">
        <strong>{row.name || "未命名候选"} · V{row.revision}</strong>
        {quote && row.quote_linked && <p className="mt-1 text-xs text-amber-900">
          {row.quote_issues.includes("CANDIDATE_QUOTE_STALE") ? "报价日期待更新" : "核对单价、汇率、起订量和数量档位"}
        </p>}
        <div className="mt-2 flex flex-wrap gap-3 text-xs">
          {quote && <Link className={textLink} href={candidateWorkspaceHref(row.id, "supply", "supplier-confirmations")}>核对报价 →</Link>}
          <Link className={textLink} href={candidateWorkspaceHref(row.id, "profit-risk", "profit-scenarios")}>重算利润 →</Link>
          {row.issues.includes("order") && <Link className={textLink} href={candidateWorkspaceHref(row.id,"execution")}>核对采购 →</Link>}
          {row.issues.includes("settlement") && <Link className={textLink} href={candidateWorkspaceHref(row.id,"review")}>查看结算 →</Link>}
        </div>
      </li>)}</ul>
  </details>;
}

type Opportunity = {
  opportunity_id: string;
  keyword: string;
  presentation?: { name_zh?: string };
  follow_up?: { status?: string };
  status: string;
};

function OpportunityChecks({ refresh }: { refresh: number }) {
  const [items, setItems] = useState<Opportunity[] | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    setItems(null);
    setFailed(false);
    apiRequest<{ opportunities: Opportunity[] }>("/api/v1/opportunities?compact=true",
      { signal: controller.signal, cache: "no-store" }).then(({ opportunities }) => {
      if (controller.signal.aborted) return;
      setItems(opportunities.filter(row => row.status !== "archived" &&
        ["pending_inquiry", "pending_quote"].includes(row.follow_up?.status ?? "")));
    }).catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [refresh]);

  if (failed) return <p role="alert" className="mt-3 text-amber-900">暂时无法核对机会的跟进状态。</p>;
  if (!items) return <p className="mt-3 text-slate-500">正在核对机会…</p>;
  if (!items.length) return <p className="mt-3 text-slate-500">暂无标记为待询价或待核价的机会。</p>;
  return <details className="my-3 border-b border-slate-100 pb-3" open>
    <summary className="cursor-pointer font-medium text-teal-900">待询价或核价的机会 · {items.length} 个</summary>
    <ul className="mt-2 max-h-52 overflow-auto">{items.map(item => <li key={item.opportunity_id}>
      <Link className="flex items-center justify-between gap-3 py-2 hover:text-teal-800"
        href={"/opportunities/" + encodeURIComponent(item.opportunity_id) + "?workspace=sourcing"}>
        <span className="min-w-0 break-words">{item.presentation?.name_zh || item.keyword}</span>
        <span className="shrink-0 text-xs text-teal-800">{item.follow_up?.status === "pending_quote" ? "待核价" : "待询价"} →</span>
      </Link>
    </li>)}</ul>
  </details>;
}

function PurchaseChecks({ audit, failed, refresh }: { audit: Audit | null; failed: boolean; refresh: number }) {
  return <section className={panel} id="purchase">
    <h2 className="text-lg font-semibold">采购前核对</h2>
    <OpportunityChecks refresh={refresh} />
    {failed ? <p role="alert" className="mt-4 text-amber-900">财务数据读取失败，请重新检查。</p>
      : !audit ? <p className="mt-4">正在核对候选…</p>
      : <>
        <p className="my-2 text-xs leading-5 text-slate-500">已核对 {audit.projects} 个候选的已保存记录。{audit.scope === "test" ? "测试数据仅供演练。" : "采购仍需单独审批。"}</p>
        {audit.projects ? <div className="divide-y divide-slate-100">
          <AuditGroup title="存在差异" rows={audit.rows.filter(row => row.issues.length > 0)} />
          <AuditGroup title="报价待补或待核" quote rows={audit.rows.filter(row => !row.quote_linked || row.quote_issues.length > 0)} />
          <AuditGroup title="费用明细待补或待核" rows={audit.rows.filter(row => !row.has_breakdown)} />
        </div> : <p className="my-5 text-sm text-slate-600">有候选后，这里会列出报价和利润明细的差异。</p>}
        <details className="mt-3 text-xs leading-6 text-slate-600">
          <summary className="cursor-pointer">财务核对明细 · 差异 {audit.issues} 项</summary>
          <p>已核对 {audit.scenarios} 组情景、{audit.orders} 笔采购和 {audit.settlements} 份结算。各复盘期间单独核算。</p>
          {audit.rows.map(row => <Link key={row.id} className="block break-words py-1 underline" href={candidateWorkspaceHref(row.id,"profit-risk")}>
            {row.name} · V{row.revision} · {row.issues.length ? "存在差异" : row.has_breakdown ? "明细已核" : "待补明细"} · {row.quote_linked ? "已关联报价" : "待关联报价"}
          </Link>)}
        </details>
      </>}
    <Link href="/opportunities?view=saved" className={"mt-4 inline-block text-sm " + textLink}>查看我的机会 →</Link>
  </section>;
}

export default function SellerOperations({ data, error, refresh, reload }: {
  data: Readings | null; error: boolean; refresh: number; reload: () => void;
}) {
  const [audit, setAudit] = useState<Audit | null>(null);
  const [auditFailed, setAuditFailed] = useState(false);
  const [scraper, setScraper] = useState<ScraperStatus | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const paused = data?.monitoring?.enabled === false;
  const interval = scraper?.waiting_seconds || scraper?.running || scraper?.queued ? 3 : data?.monitoring?.interval_seconds ?? 30;

  useEffect(() => {
    const controller = new AbortController();
    const options = { signal: controller.signal, cache: "no-store" } as const;
    setAuditFailed(false);
    setAudit(null);
    apiRequest<Audit>("/api/v1/dashboard/admission", options).then(result => {
      if (!controller.signal.aborted) setAudit(result);
    }).catch(() => { if (!controller.signal.aborted) setAuditFailed(true); });
    return () => controller.abort();
  }, [refresh]);

  useEffect(() => {
    const controller = new AbortController();
    let pending = false;
    async function check() {
      if (pending || document.hidden) return;
      pending = true;
      try {
        const status = await apiRequest<ScraperStatus>("/api/v1/supply-chain/scraper-status?include_recent=true",
          { signal: controller.signal, cache: "no-store" }, 8000);
        if (!controller.signal.aborted) { setScraper(status); setFailed(false); }
      } catch {
        if (!controller.signal.aborted) { setScraper(null); setFailed(true); }
      } finally { pending = false; }
    }
    void check();
    const timer = paused ? undefined : window.setInterval(check, interval * 1000);
    document.addEventListener("visibilitychange", check);
    return () => {
      controller.abort();
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", check);
    };
  }, [refresh, paused, interval]);

  const action = scraper && sourcingAction(scraper);
  async function runAction() {
    if (!action?.command || busy) return;
    setBusy(true);
    setNotice("");
    try {
      await apiRequest("/api/v1/supply-chain/" + action.command, { method: "POST" }, 60000);
      setNotice(action.command === "scraper-open-login" ? "请在 1688 专用窗口完成操作，回来后点「重新检查」。" : "");
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "操作未完成，请稍后重试。");
    } finally {
      setBusy(false);
      reload();
    }
  }

  const alerts = data?.alerts ?? [];
  const stale = error || paused || alerts.includes("monitor") || alerts.includes("version");
  const latest = stale ? null : data?.latest;
  const queueKnown = latest && latest.queued != null && latest.running != null;
  const queueIssue = alerts.some(code => ["store", "worker", "queue"].includes(code));
  const webOk = latest?.ports.web.ok && latest.ports.api.ok && !alerts.includes("frontend");
  const review = searchesToReview(scraper?.recent ?? []);
  const statusTitle = failed ? "暂时无法读取 1688 状态" : action?.title ?? "正在检查 1688 找货…";
  const working = Boolean(scraper?.running || scraper?.queued || scraper?.waiting_seconds);
  const connected = action?.href === "/supply-chain" || working;
  const sampleTime = latest ? new Date(latest.at * 1000).toLocaleTimeString("zh-CN", { hour12: false }) : "";
  return <>
    <header className="flex flex-wrap items-center justify-between gap-3">
      <h1 className="text-3xl font-semibold tracking-tight text-slate-900">运行中心</h1>
      <div className="flex flex-wrap items-center gap-4">
        <span className="text-xs text-slate-500">{paused ? "自动检查已暂停" : sampleTime ? "系统采样于 " + sampleTime : "暂无有效系统采样"}</span>
        <button type="button" className="btn-light" disabled={busy} onClick={() => { setNotice(""); reload(); }}><RotateCw size={15}/>重新检查</button>
        <Link href="/settings#runtime-monitoring" aria-label="监控设置" className="text-slate-600"><Settings2 size={18}/></Link>
      </div>
    </header>
    {(stale || alerts.length > 0) && <p role="alert" className="rounded-lg bg-amber-50 px-4 py-3 text-amber-950">
      {paused ? "自动采样已暂停。" : stale ? "系统读数待更新，暂时无法确认当前运行情况。" : "系统采样发现 " + alerts.length + " 项告警。"}
      <a className="ml-2 underline" href="#technical" onClick={() => document.getElementById("technical")?.setAttribute("open", "")}>查看技术运行详情</a>
    </p>}
    <section className="flex flex-wrap items-center justify-between gap-5 rounded-2xl bg-[#103c39] p-6 text-white sm:p-8">
      <div className="max-w-2xl">
        <h2 className="text-2xl font-semibold tracking-tight">{statusTitle}</h2>
        <p className="mt-2 leading-6 text-teal-50">{action?.detail ?? (failed ? "请重新检查，或从找货页查看采集设置。" : "读取本地采集服务、登录状态和访问频率。")}</p>
      </div>
      {action?.command ? <button className={primary} disabled={busy} onClick={runAction}>
        {busy ? <LoaderCircle className="animate-spin" size={16}/> : null}{busy ? "处理中…" : action.label}<ArrowRight size={16}/>
      </button> : (action?.href || failed) && <Link className={primary} href={action?.href || "/supply-chain"}>{action?.label || "打开找货"}<ArrowRight size={16}/></Link>}
      {notice && <p role="status" className="w-full text-sm text-teal-50">{notice}</p>}
    </section>
    {scraper?.connected && scraper.rate && <section aria-label="1688 访问统计" className="rounded-xl border border-slate-200 bg-white px-5 py-4">
      <dl className="grid grid-cols-2 gap-5 tabular-nums sm:grid-cols-4">
        {[
          ["今日访问（UTC）", (scraper.daily_visits ?? "—") + " 次"],
          ["最近 60 秒", scraper.rate.used + " / " + scraper.rate.limit + " 次"],
          ["正在执行", scraper.running == null ? "—" : Math.max(0, scraper.running - (scraper.waiting_seconds ? 1 : 0)) + " 个"],
          ["排队等待", scraper.queued == null ? "—" : (scraper.queued + (scraper.waiting_seconds ? 1 : 0)) + " 个"],
        ].map(([name, value]) => <div key={name}>
          <dt className="text-xs text-slate-500">{name}</dt>
          <dd className="mt-1 text-xl font-semibold text-teal-950">{value}</dd>
        </div>)}
      </dl>
      <div className="mt-3 flex flex-wrap justify-between gap-2 border-t border-slate-100 pt-3 text-xs text-slate-500">
        <span>每日访问量仅作统计。达到频率上限后自动排队，查看历史不计次数。</span>
        <Link className={textLink} href="/settings#scraper-control">调整访问频率 →</Link>
      </div>
    </section>}
    <div className="grid items-start gap-5 lg:grid-cols-[1.3fr_1fr]">
      <section className={panel}>
        <h2 className="text-lg font-semibold">功能状态</h2>
        <div className="divide-y divide-slate-100">
          <StateRow name="Amazon 后台任务" good={queueKnown ? !queueIssue : undefined}
            state={!queueKnown ? "待确认" : queueIssue ? "需检查" : "正常"}
            detail={queueKnown ? "排队 " + latest.queued + " 笔 · 运行 " + latest.running + " 笔" : "暂无有效队列数据"}/>
          <StateRow name="1688 找货" good={!scraper ? undefined : connected}
            state={!scraper ? "待确认" : scraper.waiting_seconds ? "排队中" : connected ? "已连接" : "待处理"}
            detail={scraper?.connected ? "浏览器" + (scraper.browser_ready ? "已连接" : "未连接") + " · " + (scraper.navigation_enabled ? "导航已开启" : "导航待确认") : statusTitle}/>
          <StateRow name="网页与数据库" good={latest ? webOk : undefined}
            state={!latest ? "待确认" : webOk ? "正常" : "需检查"}
            detail={!latest ? "等待最新采样" : webOk ? "登录入口和业务服务均有响应" : "请检查技术运行详情"}/>
        </div>
      </section>
      <PurchaseChecks audit={audit} failed={auditFailed} refresh={refresh} />
    </div>
    <section className={panel}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold">找货记录复查</h2>
        <Link href="/supply-chain" className={textLink}>打开 1688 找货 →</Link>
      </div>
      <p className="mt-2 text-xs leading-6 text-slate-600">{scraper?.last_success?.at && "最近成功于 " + date(scraper.last_success.at) + " · " + (scraper.last_success.count ?? "未知") + " 件。"}
        {!scraper?.recent ? "暂无可核对的采集记录，请检查服务连接。" : !scraper.recent.length ? "最近没有搜索记录。" :
          "从最近 40 条采集记录中，按关键词检查最后一次搜索，发现 " + review.length + " 个词需要复查。"}
      </p>
      {review.map(run => <div key={run.keyword} className="mt-3 flex flex-wrap items-center justify-between gap-3 border-t pt-3">
        <div className="min-w-0 break-words"><strong>{run.keyword}</strong>
          <p className="mt-1 text-xs text-slate-600">{run.finished_at && date(run.finished_at)} · {reasons[run.error_category ?? ""] || (run.status === "partial" ? "仅取得部分结果" : "未取得完整结果")}</p>
        </div>
        <Link className={textLink} href={"/supply-chain?tab=supplier1688&keyword=" + encodeURIComponent(run.keyword)}>带词重新搜索 →</Link>
      </div>)}
    </section>
  </>;
}
