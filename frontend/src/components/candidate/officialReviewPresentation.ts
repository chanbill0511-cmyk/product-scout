import type { BuyerClaim, BuyerSummary, CloudInsights, OfficialReport, StudySection, TopicRow } from "./OfficialReviewDetails";

export type MentionRow = TopicRow & { mentions: number };

export const studySections: { id: StudySection; title: string; description: string }[] = [
  { id: "causes", title: "常见差评问题与可能原因", description: "用负向反馈或正负分歧定位问题，列出可能的触发条件和复现办法。" },
  { id: "scenarios", title: "使用情境洞察", description: "根据体验线索提出待核验的使用场景和用户任务。" },
  { id: "synthesis", title: "综合洞察", description: "结合不同体验线索，说明保留什么、优先验证什么，以及不同结果如何决策。" },
];

const hasCount = (row: TopicRow): row is MentionRow =>
  typeof row.mentions === "number" && Number.isSafeInteger(row.mentions) && row.mentions >= 0;

export function currentFeedback(report: OfficialReport) {
  return (report.topics || []).filter(row => !row.historical && ["positive", "negative"].includes(row.sentiment))
    .sort((first, second) => (hasCount(second) ? second.mentions : -1) - (hasCount(first) ? first.mentions : -1));
}

export function feedbackHighlights(report: OfficialReport) {
  const ranked = currentFeedback(report).filter(hasCount);
  const positive = ranked.filter(row => row.sentiment === "positive").slice(0, 4);
  const negative = ranked.filter(row => row.sentiment === "negative").slice(0, 4);
  return { positive, negative, maximum: Math.max(1, ...positive.map(row => row.mentions), ...negative.map(row => row.mentions)) };
}

export function buyerFeedbackSummary(report: OfficialReport): BuyerSummary {
  if (report.buyer_summary?.claims?.length && report.buyer_summary.claims.every(claim => claim.excerpt)) {
    return report.buyer_summary;
  }
  const current = currentFeedback(report);
  const rows = ["positive", "negative"].map(sentiment => {
    const sameDirection = current.filter(row => row.sentiment === sentiment);
    return sameDirection[0];
  }).filter((row): row is TopicRow => Boolean(row));
  const sentences = rows.map(row => {
    return `Amazon 返回了「${row.label}」的${row.sentiment === "negative" ? "负向线索" : "正向主题"}。`;
  });
  return { text: sentences.join("") || "当前暂无可归纳的商品反馈。", refs: rows.map(row => row.id),
    snippet_refs: [] };
}

export function summaryReferences(report: OfficialReport, claim: BuyerClaim) {
  const seen = new Set<string>();
  return (report.topics || []).filter(topic => !topic.historical && claim.refs.includes(topic.id))
    .flatMap(topic => topic.sources.filter(source => !source.historical)
      .flatMap(source => (source.review_snippets || []).flatMap(snippet => {
        if (!claim.snippet_refs.includes(snippet.id) || seen.has(snippet.id)) return [];
        seen.add(snippet.id);
        return [{ topic, source, snippet }];
      })));
}

export function cloudLead(cloud?: CloudInsights | null) {
  if (cloud?.version !== 2 && cloud?.version !== 3) return undefined;
  if (cloud.sections?.synthesis?.length) return cloud.sections.synthesis[0];
  return cloud.findings.find(item => item.kind === "设计取舍" && (item.action || item.decision)) ||
    cloud.findings.find(item => item.action || item.decision) || cloud.findings[0];
}

export function themePerformance(report: OfficialReport) {
  const themes = new Map<string, { label: string; positive?: TopicRow; negative?: TopicRow }>();
  for (const topic of currentFeedback(report)) {
    const key = (topic.topic || topic.label).trim().toLowerCase().replace(/\s+/g, " ");
    const row = themes.get(key) || { label: topic.label };
    if (topic.sentiment === "positive") row.positive = topic;
    else row.negative = topic;
    themes.set(key, row);
  }
  return [...themes.values()];
}

export function painPointStrength(row: TopicRow) {
  return hasCount(row) ? row.mentions > 2 ? "多次提及" : row.mentions ? "少量提及" : "未观察到提及" : "提及量待核对";
}

export function metricText(row: TopicRow) {
  return [row.mentions != null && `提及 ${row.mentions} 次`,
    row.percentage != null && `官方主题占比 ${row.percentage}%`,
    row.impact != null && `评分影响 ${row.impact > 0 ? "+" : ""}${row.impact}`]
    .filter(Boolean).join(" · ") || "商品指标未返回";
}
