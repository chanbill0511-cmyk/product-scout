"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { ArrowDownToLine, ExternalLink, Printer } from "lucide-react";
import { apiFetch } from "@/lib/api";

export const reportApi = "/api/v1/review-analyzer/research-reports";
export type ReviewSubject = { asin: string; marketplace: "US"; opportunity_id?: string | null; scope_version?: number | null };
export type CloudFinding = { id: string; section: string; label: string; title: string; observation: string;
  hypothesis: string; action: string; support: string[]; counter: string[] };
export type FindingSelection = { report_id: string; finding_id: string; title: string; action: string; asin: string };
export type Sample = { id: string; text: string; rating: number | null; date?: string | null; asin?: string | null; parent_asin?: string | null;
  variant?: string | null; verified?: boolean | null; image?: boolean | null; video?: boolean | null };
type Spread = { known: number; unknown: number; values: { label: string; count: number }[] };
type Coverage = { known: number; count: number };
export type SampleStatistics = { stars: { stars: number; count: number }[]; rated: number; dates: string[];
  asins: Spread; parents: Spread; variants: Spread; verified: Coverage; image: Coverage; video: Coverage };
type Segment = { label: string; theme?: string; count: number; pct: number; average: number | null; stars: number[];
  ids: string[]; positive?: string[]; negative?: string[] };
export type Report = { id: string; subject: ReviewSubject; created_at: string; model: string; received: number;
  duplicates: number; rejected_count: number; total: number; analyzed: number; status: string; question: string; findings: CloudFinding[];
  samples: Sample[]; sample_statistics: SampleStatistics; analysis: {
    themes: Segment[]; points: Segment[]; stages: Segment[]; tones: { label: string; count: number }[];
    excerpts: Record<string, { tags: { theme: string; point: string; quote: string }[];
      stages: string[]; context?: string; context_quote?: string; stage_quote?: string }>;
  } };
const sections = [
  ["keep", "建议保留"], ["verify", "优先验样"], ["observe", "继续观察"], ["root", "差评现象与可能原因"],
  ["context", "使用情境"], ["disagreement", "正负分歧"], ["journey", "用户旅程与预期落差"],
  ["pattern", "综合反馈簇"], ["minor", "少数但值得关注的反馈"],
];
const tabs = [["summary", "综合判断"], ["stats", "样本与分布"], ["insights", "深度洞察"], ["evidence", "原文证据"]] as const;
type Tab = typeof tabs[number][0];

function SampleRow({ row, excerpt, forPrint = false }: { row: Sample; excerpt?: Report["analysis"]["excerpts"][string]; forPrint?: boolean }) {
  return <article className="review-research-item py-3" id={forPrint ? undefined : `sample-${row.id}`}>
    <p className="text-xs text-slate-600">{[row.id, row.rating == null ? "未提供星级" : `${row.rating} 星`, row.date, row.asin, row.variant].filter(Boolean).join(" · ")}</p>
    <blockquote className="mt-1 break-words text-sm leading-relaxed">{row.text}</blockquote>
    {excerpt && <ul className="mt-2 space-y-1 text-xs text-slate-600">
      {excerpt.tags.map((tag, i) => <li key={i}>{tag.point} · {tag.quote}</li>)}
      {excerpt.context_quote && <li>情境 · {excerpt.context} · {excerpt.context_quote}</li>}
      {excerpt.stage_quote && <li>阶段 · {excerpt.stages.join("、")} · {excerpt.stage_quote}</li>}
    </ul>}
  </article>;
}

function Segments({ title, rows, openEvidence }: { title: string; rows: Segment[]; openEvidence: (ids: string[]) => void }) {
  if (!rows.length) return <section><h4 className="font-semibold">{title}</h4><p className="mt-1 text-sm text-slate-500">暂无可统计记录</p></section>;
  return <section>
    <h4 className="font-semibold">{title}</h4>
    <div className="overflow-x-auto"><table className="w-full min-w-[520px] text-left text-sm">
      <thead className="text-xs text-slate-600"><tr>{["项目", "条数／占比", "正向／负向", "低／中／高星", "关联均星"].map(name =>
        <th className="px-2 py-2" key={name} scope="col">{name}</th>)}</tr></thead>
      <tbody className="divide-y divide-slate-100">{rows.map((row, index) => <tr key={index}>
        <th scope="row" className="px-2 py-2 font-normal">
          <button type="button" className="text-teal-800 underline print:hidden" onClick={() => openEvidence(row.ids)}>{row.label}</button>
          <span className="hidden print:inline">{row.label}</span>
        </th>
        <td className="px-2 py-2">{row.count}／{row.pct}%</td>
        <td className="px-2 py-2">{row.positive ? `${row.positive.length}／${row.negative?.length || 0}` : "—"}</td>
        <td className="px-2 py-2">{row.stars.join("／")}</td>
        <td className="px-2 py-2">{row.average ?? "—"}</td>
      </tr>)}</tbody>
    </table></div>
  </section>;
}

function FeedbackBars({ points, total, openEvidence }: {
  points: Segment[]; total: number; openEvidence: (ids: string[]) => void;
}) {
  if (!points.length || !total) return null;
  return <div className="grid gap-4 md:grid-cols-2">
    {(["positive", "negative"] as const).map(tone => {
      const list = points.flatMap(row => {
        const ids = row[tone];
        return ids?.length ? [{ label: row.label, ids }] : [];
      }).sort((a, b) => b.ids.length - a.ids.length).slice(0, 6);
      return <section key={tone} className="review-research-item min-w-0 rounded-xl border border-slate-200 p-4">
        <h4 className="mb-2 font-semibold">{tone === "positive" ? "用户认可点" : "差评痛点"}</h4>
        {!list.length && <p className="text-sm text-slate-500">暂无该方向的反馈。</p>}
        <ul className="space-y-1">{list.map(({ label, ids }, i) => <li key={i} className="space-y-1 text-xs">
          <div className="flex items-center justify-between gap-2">
            <button type="button" className="text-left text-teal-800 underline print:hidden" onClick={() => openEvidence(ids)}>{label}</button>
            <span className="hidden print:inline">{label}</span>
            <span>{ids.length} 条 · {(ids.length / total * 100).toFixed(1)}%</span>
          </div>
          <meter className="h-2 w-full" min={0} max={total} value={ids.length} aria-label={label} />
        </li>)}</ul>
      </section>;
    })}
  </div>;
}

export default function CloudReviewReportView({ report, full = false, onAdopt, selected = [] }: {
  report: Report; full?: boolean; onAdopt?: (selection: FindingSelection) => void; selected?: FindingSelection[];
}) {
  const [tab, setTab] = useState<Tab>("summary");
  const [evidenceIds, setEvidenceIds] = useState<string[]>([]);
  const [expanded, setExpanded] = useState(25);
  const [exportError, setExportError] = useState("");
  const [downloading, setDownloading] = useState(false);
  const evidence = useMemo(() => new Map(report.samples.map(row => [row.id, row])), [report.samples]);
  const visibleEvidence = evidenceIds.length ? evidenceIds.flatMap(id => evidence.get(id) || []) : report.samples;
  useEffect(() => {
    if (!full) return;
    const id = window.location.hash.slice(1);
    if (!id.startsWith("finding-")) return;
    setTab("insights");
    requestAnimationFrame(() => requestAnimationFrame(() => document.getElementById(id)?.scrollIntoView()));
  }, [full, report.id]);

  async function markdown() {
    if (downloading) return;
    setDownloading(true); setExportError("");
    try {
      const response = await apiFetch(`${reportApi}/${report.id}/markdown`, { cache: "no-store" });
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = `ProductScout-review-${report.subject.asin}-${report.id.slice(0, 8)}.md`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch {
      setExportError("暂时无法导出 Markdown，请重试。");
    } finally {
      setDownloading(false);
    }
  }

  function openEvidence(ids: string[]) {
    setEvidenceIds([...new Set(ids)]); setExpanded(25); setTab("evidence");
  }

  function finding(item: CloudFinding, anchor: boolean) {
    const adopted = selected.some(value => value.report_id === report.id && value.finding_id === item.id);
    return <article key={item.id} id={anchor ? `finding-${item.id}` : undefined} className="review-research-item space-y-2 rounded-xl border border-slate-200 bg-white p-4">
      <h5 className="font-semibold">{item.title}</h5>
      <p className="break-words text-sm leading-relaxed">{item.observation}</p>
      {item.hypothesis && <p className="break-words text-sm text-slate-600"><b>待验证解释</b>　{item.hypothesis}</p>}
      {item.action && <p className="break-words rounded-lg bg-teal-50 p-2 text-sm text-teal-950"><b>下一步</b>　{item.action}</p>}
      <p className="text-xs text-slate-600">
        <button type="button" className="text-teal-800 underline print:hidden" onClick={() => openEvidence(item.support)}>支持 {item.support.join("、")}</button>
        <span className="hidden print:inline">支持 {item.support.join("、")}</span>
        {item.counter.length > 0 && <>　<button type="button" className="text-teal-800 underline print:hidden" onClick={() => openEvidence(item.counter)}>反例 {item.counter.join("、")}</button>
          <span className="hidden print:inline">反例 {item.counter.join("、")}</span></>}
      </p>
      {onAdopt && <button type="button" className="btn-light print:hidden" disabled={adopted} onClick={() =>
        onAdopt({ report_id: report.id, finding_id: item.id, title: item.title, action: item.action, asin: report.subject.asin })}>
        {adopted ? "已加入方案草稿" : "加入方案草稿"}
      </button>}
    </article>;
  }
  const sums = report.sample_statistics, al = report.analysis;
  return <article className={`cloud-review-report space-y-5 ${full ? "cloud-review-print" : ""}`}>
    <header className="space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div><h2 className="text-2xl font-semibold">评论研究报告</h2>
          <p className="mt-1 text-sm text-slate-600">当前商品 {report.subject.asin} · Amazon 美国站 · {report.created_at.slice(0, 10)} · DeepSeek / {report.model}</p></div>
        <div className="flex flex-wrap gap-2 print:hidden">
          <button type="button" className="btn-light" disabled={downloading} onClick={markdown}><ArrowDownToLine size={15} />Markdown</button>
          {full ? <button type="button" className="btn-light" onClick={() => window.print()}><Printer size={15} />打印／保存 PDF</button> :
            <Link className="btn-light" href={`/review-report/${report.id}`} target="_blank"><ExternalLink size={15} />完整报告／PDF</Link>}
        </div>
      </div>
      {exportError && <p className="text-sm text-amber-800 print:hidden" role="alert">{exportError}</p>}
      <dl className="grid grid-cols-2 gap-2 rounded-xl bg-teal-50 p-3 text-sm sm:grid-cols-4">
        {[[report.received, "导入原始"], [report.duplicates, "去重"], [report.rejected_count, "无效行"],
          [`${report.analyzed}／${report.total}`, "已分析／有效"]].map(([value, title]) => <div key={title}><dt className="text-xs text-slate-600">{title}</dt><dd className="font-semibold">{value}</dd></div>)}
      </dl>
      <p className="text-xs text-slate-600">报告统计来自用户提供的样本。当前商品用于归档定位，样本覆盖以导入来源为准。</p>
      {report.status !== "succeeded" && <p className="rounded bg-amber-50 p-2 text-sm text-amber-900">报告部分完成。已保存可用统计与证据。</p>}
      {report.question && <p className="break-words text-sm">研究问题　{report.question}</p>}
    </header>
    <nav aria-label="云端报告章节" className="work-tabs print:hidden">{tabs.map(([key, label]) =>
      <button type="button" className="work-tab" key={key} aria-current={tab === key ? "page" : undefined} onClick={() => setTab(key)}>{label}</button>)}</nav>
    <section hidden={tab !== "summary"} className="review-research-section grid gap-3 md:grid-cols-3">
      {sections.slice(0, 3).map(([key, label]) => <section key={key} className="min-w-0 space-y-2">
        <h4 className="font-semibold">{label}</h4>
        {report.findings.filter(item => item.section === key).map(item => finding(item, false))}
        {!report.findings.some(item => item.section === key) && <p className="text-sm text-slate-500">暂无已归纳的判断。</p>}
      </section>)}
    </section>
    <section hidden={tab !== "stats"} className="review-research-section space-y-5">
      <div className="grid gap-4 md:grid-cols-2">
        <section className="space-y-2 rounded-xl border border-slate-200 p-4">
          <h4 className="font-semibold">样本星级与情绪</h4>
          <p className="text-xs text-slate-600">已知星级 {sums.rated}／{report.total}。文本情绪覆盖 {report.analyzed} 条。</p>
          {sums.stars.map(row => <div key={row.stars} className="flex items-center gap-2 text-xs">
            <span className="w-10">{row.stars} 星</span><meter className="h-2 w-full accent-teal-700" min={0} max={sums.rated || 1} value={row.count} aria-label={`${row.stars} 星样本量`} /><span>{row.count}</span>
          </div>)}
          <p className="text-xs">{al.tones.map(row => `${row.label} ${row.count}`).join(" · ")}</p>
        </section>
        <section className="space-y-2 rounded-xl border border-slate-200 p-4 text-sm">
          <h4 className="font-semibold">来源与覆盖范围</h4>
          <p>评论日期　{sums.dates.join(" 至 ") || "未提供"}</p>
          {([[sums.asins, "来源 ASIN"], [sums.parents, "父 ASIN"], [sums.variants, "变体"]] as const).map(([spread, title]) =>
            <p className="break-words" key={title}>{title}　{spread.values.map(row => `${row.label} ${row.count}`).join("、") || "未提供"} · 未知 {spread.unknown}</p>)}
          {([[sums.verified, "已验证购买"], [sums.image, "图评"], [sums.video, "视频"]] as const).map(([entry, label]) =>
            <p key={label}>{label}　{entry.known ? `${entry.count}／${entry.known} 已知` : "未提供"}</p>)}
        </section>
      </div>
      <p className="text-xs text-slate-600">每项占比以 {report.analyzed} 条已分析样本为分母。单条评论可命中多个主题或阶段。均星只计算有星级的关联评论。</p>
      <FeedbackBars points={al.points} total={report.analyzed} openEvidence={openEvidence} />
      <Segments title="评价主题" rows={al.themes} openEvidence={openEvidence} />
      <Segments title="用户反馈分布" rows={al.points} openEvidence={openEvidence} />
      <Segments title="用户旅程" rows={al.stages} openEvidence={openEvidence} />
    </section>
    <section hidden={tab !== "insights"} className="review-research-section space-y-4">
      {sections.map(([key, label]) => <section key={key} className={`space-y-2 ${sections.slice(0, 3).some(([id]) => id === key) ? "print:hidden" : ""}`}>
        <h4 className="font-semibold">{label}</h4>
        {report.findings.filter(item => item.section === key).map(item => finding(item, true))}
        {!report.findings.some(item => item.section === key) && <p className="text-sm text-slate-500">样本暂无足够依据。</p>}
      </section>)}
    </section>
    <section hidden={tab !== "evidence"} className="review-research-section">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2 print:hidden">
        <p className="text-sm text-slate-600">原文证据 · 本机确认后的文本 · {visibleEvidence.length} 条</p>
        {evidenceIds.length > 0 && <button type="button" className="btn-light" onClick={() => setEvidenceIds([])}>显示所有样本</button>}
      </div>
      <div className="divide-y divide-slate-100 print:hidden">
        {visibleEvidence.slice(0, expanded).map(row => <SampleRow key={row.id} row={row} excerpt={al.excerpts[row.id]} />)}
        {visibleEvidence.length > expanded && <button type="button" className="btn-light mt-2" onClick={() => setExpanded(expanded + 25)}>查看更多样本</button>}
      </div>
      {full && <div className="hidden divide-y divide-slate-100 print:block">
        <h4 className="pb-2 font-semibold">原文证据</h4>
        {report.samples.map(row => <SampleRow key={row.id} row={row} excerpt={al.excerpts[row.id]} forPrint />)}
      </div>}
    </section>
  </article>;
}
