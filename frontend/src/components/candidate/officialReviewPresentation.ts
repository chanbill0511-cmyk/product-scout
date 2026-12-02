import type { CloudInsights, OfficialReport, TopicRow } from "./OfficialReviewDetails";

export type MentionRow = TopicRow & { mentions: number };

export function feedbackHighlights(report: OfficialReport) {
  const ranked = (report.topics || []).filter((row): row is MentionRow =>
    !row.historical && typeof row.mentions === "number" && Number.isSafeInteger(row.mentions) && row.mentions >= 0)
    .sort((first, second) => second.mentions - first.mentions);
  const positive = ranked.filter(row => row.sentiment === "positive").slice(0, 4);
  const negative = ranked.filter(row => row.sentiment === "negative").slice(0, 4);
  return { positive, negative, maximum: Math.max(1, ...positive.map(row => row.mentions), ...negative.map(row => row.mentions)) };
}

export function cloudLead(cloud?: CloudInsights | null) {
  if (cloud?.version !== 2) return undefined;
  return cloud.findings.find(item => item.kind === "设计取舍" && (item.action || item.decision)) ||
    cloud.findings.find(item => item.action || item.decision) || cloud.findings[0];
}
