import { ArrowUpRight, ChevronDown, ClipboardCheck } from "lucide-react";
import type { CloudInsights, Finding, OfficialReport } from "./OfficialReviewDetails";
import { cloudLead, feedbackHighlights, type MentionRow } from "./officialReviewPresentation";
import styles from "./OfficialReviewBrief.module.css";

type Evidence = (ids: string[], snippets?: string[]) => void;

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

function AnalysisCard({ item, evidence }: { item: Finding; evidence?: Evidence }) {
  const hasDetails = item.observation || item.hypothesis || (item.action && item.decision);
  return <li className={styles.analysisCard}>
    {item.kind && <span className={styles.kind}>{item.kind}</span>}
    <h5>{item.title}</h5>
    {(item.action || item.decision) && <div className={styles.nextStep}>
      <ClipboardCheck size={17} aria-hidden="true" />
      <div><strong>{item.action ? "验样动作" : "决策条件"}</strong><p>{item.action || item.decision}</p></div>
    </div>}
    {item.proposed_test_parameters && <p className={styles.note}>以上数值为 AI 建议的验样条件。</p>}
    {hasDetails && <details className={styles.details}>
      <summary>展开分析过程 <ChevronDown size={15} aria-hidden="true" /></summary>
      <dl>
        {item.observation && <div><dt>依据</dt><dd>{item.observation}</dd></div>}
        {item.hypothesis && <div><dt>可能原因</dt><dd>{item.hypothesis}</dd></div>}
        {item.action && item.decision && <div><dt>决策条件</dt><dd>{item.decision}</dd></div>}
      </dl>
    </details>}
    {evidence && item.refs.length > 0 && <button className={styles.evidence} type="button" onClick={() => evidence(item.refs, item.snippet_refs)}>
      查看官方依据 <ArrowUpRight size={14} aria-hidden="true" />
    </button>}
  </li>;
}

export function OfficialReviewBrief({ report, cloud, evidence }: { report: OfficialReport; cloud: CloudInsights; evidence?: Evidence }) {
  const lead = cloudLead(cloud);
  if (!lead) return null;
  const { positive, negative, maximum } = feedbackHighlights(report);
  return <section className={styles.brief}>
    <div className={styles.hero}>
      <div className={styles.lead}>
        <h3>DeepSeek 深度分析</h3>
        <p className={styles.takeaway}>{lead.title}</p>
        {lead.observation && <p className={styles.deck}>{lead.observation}</p>}
        <p className={styles.model}>{cloud.model}{cloud.partial ? " · 已保留可核对内容" : ""}</p>
      </div>
      <div className={styles.priority}>
        <span>{lead.decision ? "样品怎么定" : lead.action ? "优先验什么" : "目前的解释"}</span>
        <p>{lead.decision || lead.action || lead.hypothesis}</p>
        {evidence && lead.refs.length > 0 && <button type="button" onClick={() => evidence(lead.refs)}>核对首要判断 <ArrowUpRight size={15} aria-hidden="true" /></button>}
      </div>
    </div>
    {(positive.length > 0 || negative.length > 0) && <section className={styles.feedback}>
      <div className={styles.sectionTitle}>
        <h4>官方反馈速览</h4>
        <p>两侧共用提及次数刻度，每侧最多四项。</p>
      </div>
      <div className={styles.columns}>
        <MentionColumn rows={positive} maximum={maximum} title="正向主题" evidence={evidence} />
        <MentionColumn rows={negative} maximum={maximum} title="负向主题" evidence={evidence} negative />
      </div>
    </section>}
    <section>
      <div className={styles.sectionTitle}><h4>判断与验样</h4><p>展开可查依据、可能原因和决策条件。</p></div>
      <ul className={styles.cards}>
        {cloud.findings.map((item, index) => <AnalysisCard item={item} evidence={evidence} key={`${item.title}:${index}`} />)}
      </ul>
    </section>
  </section>;
}
