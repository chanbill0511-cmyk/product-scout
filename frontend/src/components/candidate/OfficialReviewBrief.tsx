import { ArrowUpRight, ChevronDown, ClipboardCheck } from "lucide-react";
import type { BuyerSummary, CloudInsights, Finding, OfficialReport, StudySection, TopicRow } from "./OfficialReviewDetails";
import { buyerFeedbackSummary, currentFeedback, feedbackHighlights, metricText, painPointStrength, studySections, themePerformance, type MentionRow } from "./officialReviewPresentation";
import styles from "./OfficialReviewBrief.module.css";

type Evidence = (ids: string[], snippets?: string[]) => void;

export function BuyerFeedbackOverview({ report, evidence }: { report: OfficialReport; evidence: (summary: BuyerSummary) => void }) {
  const summary = buyerFeedbackSummary(report);
  return <section className={styles.reader} aria-label="买家反馈摘要">
    <h3>买家反馈摘要</h3>
    {summary.claims?.length ? summary.claims.map(claim => <div key={claim.sentiment} className={styles.excerpt}>
      <h4>{claim.text}</h4>
      <blockquote lang="en">{claim.excerpt}</blockquote>
    </div>) : <p>{summary.text}</p>}
    {!!summary.refs.length && <button className={styles.evidence} type="button"
      onClick={() => evidence(summary)}>
      核对摘要依据 <ArrowUpRight size={14} aria-hidden="true" />
    </button>}
  </section>;
}

function MentionColumn({ rows, maximum, title, evidence, negative = false }: {
  rows: MentionRow[]; maximum: number; title: string; evidence?: Evidence; negative?: boolean;
}) {
  return <section className={styles.direction} data-negative={negative || undefined}>
    <h5>{title}</h5>
    {rows.length ? <ul>
      {rows.map(row => <li key={row.id}>
        <div className={styles.barLabel}>
          {evidence ? <button type="button" onClick={() => evidence([row.id])}>{row.label}</button> : <span>{row.label}</span>}
          <span>{row.mentions} 次</span>
        </div>
        <div className={styles.track} aria-hidden="true"><span style={{ width: `${row.mentions / maximum * 100}%` }} /></div>
      </li>)}
    </ul> : <p className={styles.empty}>该方向暂无可绘制的提及次数。</p>}
  </section>;
}

function AnalysisCard({ item, evidence, section }: { item: Finding; evidence?: Evidence; section?: StudySection }) {
  const hasDetails = (section !== "synthesis" && item.observation) || (section !== "causes" && item.hypothesis) ||
    (section !== "synthesis" && item.action && item.decision);
  return <li className={styles.analysisCard}>
    {item.kind && <span className={styles.kind}>{item.kind}</span>}
    <h5>{item.title}</h5>
    {section && <dl className={styles.sectionFields}>
      {section === "causes" && item.hypothesis && <div><dt>可能原因</dt><dd>{item.hypothesis}</dd></div>}
      {section === "scenarios" && <>
        {item.scenario && <div><dt>场景</dt><dd>{item.scenario}</dd></div>}
        {item.task && <div><dt>用户任务</dt><dd>{item.task}</dd></div>}
      </>}
      {section === "synthesis" && <>
        {item.observation && <div><dt>取舍依据</dt><dd>{item.observation}</dd></div>}
        {item.decision && <div><dt>决策条件</dt><dd>{item.decision}</dd></div>}
      </>}
    </dl>}
    {(item.action || (section !== "synthesis" && item.decision)) && <div className={styles.nextStep}>
      <ClipboardCheck size={17} aria-hidden="true" />
      <div><strong>{item.action ? "验样动作" : "决策条件"}</strong><p>{item.action || item.decision}</p></div>
    </div>}
    {item.proposed_test_parameters && <p className={styles.note}>以上数值为 AI 建议的验样条件。</p>}
    {hasDetails && <details className={styles.details}>
      <summary>展开分析过程 <ChevronDown size={15} aria-hidden="true" /></summary>
      <dl>
        {section !== "synthesis" && item.observation && <div><dt>依据</dt><dd>{item.observation}</dd></div>}
        {section !== "causes" && item.hypothesis && <div><dt>可能原因</dt><dd>{item.hypothesis}</dd></div>}
        {section !== "synthesis" && item.action && item.decision && <div><dt>决策条件</dt><dd>{item.decision}</dd></div>}
      </dl>
    </details>}
    {evidence && item.refs.length > 0 && <button className={styles.evidence} type="button" onClick={() => evidence(item.refs, item.snippet_refs)}>
      查看官方依据 <ArrowUpRight size={14} aria-hidden="true" />
    </button>}
  </li>;
}

function ThemeCell({ row, evidence }: { row?: TopicRow; evidence?: Evidence }) {
  if (!row) return <span className={styles.note}>无该方向记录</span>;
  return <div>
    <span>{metricText(row)}</span>
    {evidence && <button className={styles.tableEvidence} type="button" onClick={() => evidence([row.id])}>依据</button>}
  </div>;
}

function ThemePerformance({ report, evidence }: { report: OfficialReport; evidence?: Evidence }) {
  const themes = themePerformance(report);
  const table = (rows: typeof themes) => <table className={styles.topicTable}>
    <thead><tr><th scope="col">主题</th><th scope="col">正向表现</th><th scope="col">负向表现</th></tr></thead>
    <tbody>{rows.map((row, index) => <tr key={`${row.label}:${index}`}>
      <th scope="row">{row.label}{row.positive && row.negative && <span className={styles.mixed}>正负反馈并存</span>}</th>
      <td><ThemeCell row={row.positive} evidence={evidence} /></td>
      <td><ThemeCell row={row.negative} evidence={evidence} /></td>
    </tr>)}</tbody>
  </table>;
  return <section className={styles.feedback}>
    <div className={styles.sectionTitle}><h4>评价主题表现</h4><p>对照同一主题的正负提及次数、官方占比和评分影响。</p></div>
    {themes.length ? table(themes.slice(0, 8)) : <p className={styles.empty}>当前无可对照的商品主题。</p>}
    {themes.length > 8 && <details className={styles.details}>
      <summary>展开其余 {themes.length - 8} 个主题 <ChevronDown size={15} aria-hidden="true" /></summary>
      {table(themes.slice(8))}
    </details>}
  </section>;
}

export function OfficialReviewBrief({ report, cloud, evidence }: { report: OfficialReport; cloud: CloudInsights; evidence?: Evidence }) {
  const { positive, negative, maximum } = feedbackHighlights(report);
  const painPoints = currentFeedback(report).filter(row => row.sentiment === "negative").slice(0, 6);
  return <section className={styles.brief}>
    <div className={styles.sectionTitle}>
      <h3>{cloud.version === 3 ? "DeepSeek 多维分析" : "DeepSeek 深度分析"}</h3>
      <p>{cloud.model}{cloud.partial ? " · 已保留可核对内容" : ""}</p>
    </div>
    <section className={styles.feedback}>
      <div className={styles.sectionTitle}>
        <h4>用户反馈分布</h4>
        <p>两侧共用提及次数刻度，每侧最多四项。</p>
      </div>
      <div className={styles.columns}>
        <MentionColumn rows={positive} maximum={maximum} title="正向主题" evidence={evidence} />
        <MentionColumn rows={negative} maximum={maximum} title="负向主题" evidence={evidence} negative />
      </div>
    </section>
    <section className={styles.feedback}>
      <div className={styles.sectionTitle}><h4>差评痛点</h4><p>按 Amazon 返回的负向主题提及次数排序。</p></div>
      {painPoints.length ? <ul className={styles.painPoints}>{painPoints.map(row => <li key={row.id}>
        <div><strong>{row.label}</strong><small>{painPointStrength(row)}</small></div>
        <ThemeCell row={row} evidence={evidence} />
      </li>)}</ul> : <p className={styles.empty}>当前无可列出的负向主题。</p>}
    </section>
    <ThemePerformance report={report} evidence={evidence} />
    {studySections.map(section => {
      const findings = cloud.sections?.[section.id] || [];
      return <section key={section.id}>
        <div className={styles.sectionTitle}><h4>{section.title}</h4><p>{section.description}</p></div>
        {findings.length ? <ul className={styles.cards}>
          {findings.map((item, index) => <AnalysisCard item={item} section={section.id} evidence={evidence} key={`${item.title}:${index}`} />)}
        </ul> : <p className={styles.sectionEmpty}>{cloud.version === 3 ? "本次没有通过证据校验的该维度判断。" : "旧版归档尚未生成该维度。"}</p>}
      </section>;
    })}
    {cloud.version === 2 && <details className={styles.details}>
      <summary>查看旧版云端判断 <ChevronDown size={15} aria-hidden="true" /></summary>
      <ul className={styles.cards}>
        {cloud.findings.map((item, index) => <AnalysisCard item={item} evidence={evidence} key={`${item.title}:${index}`} />)}
      </ul>
    </details>}
  </section>;
}
