import { evidenceLabels, metricText, quoteLabel, trendPeriods, type OfficialReport, type OfficialTopic, type CloudInsights } from "./OfficialReviewDetails";
import { cloudLead, feedbackHighlights } from "./officialReviewPresentation";

const clean = (value: string) => value.replace(/[\r\n]+/g, " ").replace(/[<>]/g, character => character === "<" ? "&lt;" : "&gt;").replace(/[|]/g, "\\|");

export const officialReviewTitle = (cloud?: CloudInsights | null) =>
  cloud?.version === 2 ? "官方评论报告 · DeepSeek 深度分析" : "官方评论报告 · 本机证据与判断";

export function officialReviewMarkdown(report: OfficialReport, returns: OfficialTopic[], cloud?: CloudInsights | null) {
  const product = report.product;
  const analyzed = cloud?.version === 2;
  const lines = [`# ${officialReviewTitle(cloud)}`, "",
    `${clean(product?.title || report.asin)} · ASIN ${report.asin} · Amazon 美国站`,
    analyzed ? `DeepSeek / ${clean(cloud.model)} · ${cloud.generated_at.slice(0, 10)}${cloud.partial ? " · 已归档部分有依据的判断" : ""}` :
      "深度分析状态：未生成新版 DeepSeek 分析。本文件含本机证据与判断。",
    "", "## 选品结论", "", clean(report.summary)];
  const lead = cloudLead(cloud);
  if (lead) {
    lines.push("", `> AI 归纳 · ${clean(lead.title)}`);
    if (lead.observation) lines.push(`> ${clean(lead.observation)}`);
    if (lead.decision || lead.action) lines.push(`> 优先核验 · ${clean(lead.decision || lead.action)}`);
  }
  const { positive, negative } = feedbackHighlights(report);
  if (lead && (positive.length || negative.length)) {
    lines.push("", "## 官方反馈速览", "", "正负主题共用提及次数刻度，每侧最多四项。", "",
      "| 方向 | 主题 | 提及次数 |", "| --- | --- | --- |");
    for (const row of positive) lines.push(`| 正向 | ${clean(row.label)} | ${row.mentions} |`);
    for (const row of negative) lines.push(`| 负向 | ${clean(row.label)} | ${row.mentions} |`);
  }
  const rows = report.topics || [];
  const byId = new Map(rows.map(row => [row.id, row]));
  const blocks = [
    ...(analyzed ? [{ title: "DeepSeek 深度分析", items: cloud.findings }] : []),
    { title: "本机片段分析", items: report.insights?.snippets },
    { title: "本机跨主题判断", items: report.insights?.combined },
    { title: "待复现的问题", items: report.insights?.issues },
    { title: "待验证的使用情境", items: report.insights?.contexts },
    ...(cloud && !analyzed ? [{ title: `历史云端验样建议 · ${cloud.model}`, items: cloud.findings }] : []),
  ];
  for (const block of blocks) {
    if (!block.items?.length) continue;
    lines.push("", `## ${clean(block.title)}`, "");
    if (block.title === "DeepSeek 深度分析" && cloud?.omissions && Object.keys(cloud.omissions).length) {
      lines.push("本机已省略未通过校验的字段，以下保留可核对的内容。", "");
    }
    for (const item of block.items || []) {
      lines.push(`### ${clean(item.title)}`, "");
      if (item.observation) lines.push(clean(item.observation));
      if (item.hypothesis) lines.push(`- 待验证解释　${clean(item.hypothesis)}`);
      if (item.action) lines.push(`- 怎么验　${clean(item.action)}`);
      if (item.decision) lines.push(`- 验完怎么决定　${clean(item.decision)}`);
      if (item.proposed_test_parameters) lines.push("- 以上数值为 AI 建议的验样条件。");
      lines.push(`- 来源　${item.refs.map(id => {
        const row = byId.get(id);
        if (!row) return "待核对";
        const sources = row.sources.filter(source => !item.snippet_refs?.length ||
          source.review_snippets?.some(snippet => item.snippet_refs?.includes(snippet.id)));
        return `${clean(row.label)}（${row.sentiment === "negative" ? "负向" : "正向"}，${sources.map(source => `${source.evidence_id}#${source.index + 1}`).join("、")}）`;
      }).join("、")}`, "");
    }
  }
  lines.push("", "## 证据附录", "", `快照 ${report.snapshot_id}`, "", "### 商品概况", "",
    `- 父 ASIN　${product?.parents?.join("、") || "待核对"}`,
    `- 目录已确认子体　${product?.children?.length || "待核对"}`,
    `- 美国站新品观察报价　${quoteLabel(product)}${product?.price?.state === "historical" ? "（历史）" : ""}${product?.price?.observed_at ? " · " + product.price.observed_at.slice(0, 10) + " · 不含运费" : ""}`,
    ...(product?.evidence_id ? [`- 目录证据　${product.evidence_id} · ${product.observed_at || ""}`] : []),
    ...(product?.price?.source_evidence_id ? [`- 报价证据　${product.price.source_evidence_id}`] : []),
    "", "### 正向与负向主题", "", "| 方向 | 主题 | 官方指标 |", "| --- | --- | --- |");
  for (const row of rows) lines.push(`| ${row.sentiment === "negative" ? "负向" : "正向"} | ${clean(row.label)}${row.historical ? "（历史）" : ""} | ${metricText(row)} |`);
  if (report.disagreements?.length) lines.push("", "### 正负分歧", "");
  for (const { positive, negative } of report.disagreements || []) {
    lines.push(`- ${clean(positive.label)}　正向 ${metricText(positive)} · 负向 ${metricText(negative)}`);
  }
  lines.push("", "### 趋势与类目", "");
  for (const trend of report.trends || []) {
    lines.push(`- ${clean(trend.label || trend.topic || "")} · ${trend.sentiment === "negative" ? "负向" : "正向"} · ${trend.evidence_id}`);
    const periods = trendPeriods(trend).map(point => point.value != null ?
      `${point.start} 至 ${point.end}　${point.value}%` : `${point.month}　本期未返回`);
    if (periods.length) lines.push(`  ${periods.join("；")}`);
  }
  for (const topic of returns) lines.push(`- 类目退货 · ${clean(topic.topic)} · 节点 ${topic.entity_id} · ${topic.evidence_id}`);
  lines.push("", "### 官方证据索引", "");
  for (const [key, label] of Object.entries(evidenceLabels)) lines.push(`- ${label}　${({ observed: "已取得", historical: "历史", empty: "官方未返回" } as Record<string,string>)[report.statuses[key]] || "待核对"}`);
  for (const row of rows) for (const source of row.sources) {
    const date = source.observed_at || "";
    lines.push(`- ${clean(row.label)} · ${row.sentiment === "negative" ? "负向" : "正向"} · ${source.entity_id} · ${date} · ${source.evidence_id} · 记录 ${source.index + 1}`);
  }
  return lines.join("\n") + "\n";
}
