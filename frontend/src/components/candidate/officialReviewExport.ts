import { evidenceLabels, metricText, quoteLabel, trendPeriods, type OfficialReport, type OfficialTopic, type CloudInsights } from "./OfficialReviewDetails";

const clean = (value: string) => value.replace(/[\r\n]+/g, " ").replace(/[<>]/g, character => character === "<" ? "&lt;" : "&gt;").replace(/[|]/g, "\\|");

export function officialReviewMarkdown(report: OfficialReport, returns: OfficialTopic[], cloud?: CloudInsights | null) {
  const product = report.product;
  const lines = ["# 官方评论深度报告", "", `ASIN ${report.asin} · Amazon 美国站`,
    `快照 ${report.snapshot_id}`, "", "## 商品概况", "",
    `- 商品　${clean(product?.title || report.asin)}`,
    `- 父 ASIN　${product?.parents?.join("、") || "待核对"}`,
    `- 目录已确认子体　${product?.children?.length || "待核对"}`,
    `- 美国站新品观察报价　${quoteLabel(product)}${product?.price?.state === "historical" ? "（历史）" : ""}${product?.price?.observed_at ? " · " + product.price.observed_at.slice(0, 10) + " · 不含运费" : ""}`,
    ...(product?.evidence_id ? [`- 目录证据　${product.evidence_id} · ${product.observed_at || ""}`] : []),
    ...(product?.price?.source_evidence_id ? [`- 报价证据　${product.price.source_evidence_id}`] : []),
    "", "## 综合判断", "", clean(report.summary), "", "## 正向与负向主题", "",
    "| 方向 | 主题 | 官方指标 |", "| --- | --- | --- |"];
  const rows = report.topics || [];
  for (const row of rows) lines.push(`| ${row.sentiment === "negative" ? "负向" : "正向"} | ${clean(row.label)}${row.historical ? "（历史）" : ""} | ${metricText(row)} |`);
  lines.push("", "## 正负分歧", "");
  for (const { positive, negative } of report.disagreements || []) {
    lines.push(`- ${clean(positive.label)}　正向 ${metricText(positive)} · 负向 ${metricText(negative)}`);
  }
  const blocks = [
    { title: "常见问题与验样推论", items: report.insights?.issues },
    { title: "使用情境与阶段线索", items: report.insights?.contexts },
    { title: "跨主题综合洞察", items: report.insights?.combined },
    ...(cloud ? [{ title: `云端验样建议 · ${cloud.model}`, items: cloud.findings }] : []),
  ];
  for (const block of blocks) {
    lines.push("", `## ${clean(block.title)}`, "");
    if (!block.items?.length) lines.push("当前证据不足。");
    for (const item of block.items || []) {
      lines.push(`### ${clean(item.title)}`, "");
      if (item.observation) lines.push(clean(item.observation));
      if (item.hypothesis) lines.push(`- 待验证解释　${clean(item.hypothesis)}`);
      lines.push(`- 怎么验　${clean(item.action)}`);
      lines.push(`- 来源　${item.refs.map(id => {
        const row = rows.find(topic => topic.id === id);
        return row ? `${clean(row.label)}（${row.sentiment === "negative" ? "负向" : "正向"}，${row.sources.map(source => `${source.evidence_id}#${source.index + 1}`).join("、")}）` : id;
      }).join("、")}`, "");
    }
  }
  lines.push("", "## 趋势与类目", "");
  for (const trend of report.trends || []) {
    lines.push(`- ${clean(trend.label || trend.topic || "")} · ${trend.sentiment === "negative" ? "负向" : "正向"} · ${trend.evidence_id}`);
    for (const point of trendPeriods(trend)) {
      lines.push(`  - ${point.value != null ? `${point.start} 至 ${point.end}　${point.value}%` : `${point.month}　本期未返回`}`);
    }
  }
  for (const topic of returns) lines.push(`- 类目退货 · ${clean(topic.topic)} · 节点 ${topic.entity_id} · ${topic.evidence_id}`);
  lines.push("", "## 官方证据", "");
  for (const [key, label] of Object.entries(evidenceLabels)) lines.push(`- ${label}　${({ observed: "已取得", historical: "历史", empty: "官方未返回" } as Record<string,string>)[report.statuses[key]] || "待核对"}`);
  for (const row of rows) for (const source of row.sources) {
    const date = source.observed_at || "";
    lines.push(`- ${clean(row.label)} · ${row.sentiment === "negative" ? "负向" : "正向"} · ${source.entity_id} · ${date} · ${source.evidence_id} · 记录 ${source.index + 1}`);
  }
  return lines.join("\n") + "\n";
}
