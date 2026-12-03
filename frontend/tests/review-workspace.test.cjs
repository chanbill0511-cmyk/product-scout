const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const ts = require("typescript");
const React = require("react");
const { renderToStaticMarkup } = require("react-dom/server");

function load(relative, dependencies = {}) {
  const filename = path.join(__dirname, "../src", relative);
  const { outputText } = ts.transpileModule(fs.readFileSync(filename, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2020 },
  });
  const module = { exports: {} };
  new Function("module", "exports", "require", outputText)(module, module.exports, key =>
    Object.hasOwn(dependencies, key) ? dependencies[key] : require(key));
  return module.exports;
}
const { default: Workspace } = load("components/candidate/OpportunityReferenceWorkspace.tsx", {
  "@/components/product/ProductImage": { __esModule: true, default: () => null },
  "@/lib/productImageUrl": load("lib/productImageUrl.ts"),
  "@/lib/opportunityScope": load("lib/opportunityScope.ts"),
  "@/components/candidate/OpportunityDecision": { priceText: () => "", priceLabels: {} },
});
const scope = { opportunity_id: "fixture", marketplace: "US", keyword: "bathroom counter organizer set", category: "bath", scope_version: 1 };
const props = {
  scope, references: [
    { reference_id: "r1", asin: "B000000001", title: "Organizer", scope, role: "direct" },
    { reference_id: "r2", asin: "B000000002", title: "Organizer set", scope, role: "benchmark" },
    { reference_id: "r3", asin: "B000000003", scope, role: "excluded" },
    { reference_id: "r4", asin: "B000000004", scope: { ...scope, scope_version: 0 }, role: "direct" },
  ],
  images: {}, competitors: [], comparableIds: [], selectedIds: [], matches: [], feedback: [],
  sourcingPlans: { options: [], selectedId: "" }, supplierHref: () => "/supply-chain",
  standaloneReviewHref: asin => `/review-analyzer${asin ? `?asin=${asin}` : ""}`,
  renderReviews: asin => React.createElement("article", null, "review body for " + asin),
};
test("a valid opportunity review deep link renders the selected product in a full-width reader", () => {
  const html = renderToStaticMarkup(React.createElement(Workspace, { ...props, reviewAsin: "B000000002" }));
  assert.match(html, /review body for B000000002/);
  assert.match(html, /返回商品列表/);
  assert.match(html, /切换报告商品/);
  assert.doesNotMatch(html, /reference-inspector|reference-table-scroll|B000000003|B000000004/);
});
test("historical, excluded and absent targets keep the list available without opening a report", () => {
  for (const reviewAsin of ["B000000003", "B000000004", "X", ""]) {
    const html = renderToStaticMarkup(React.createElement(Workspace, { ...props, reviewAsin }));
    assert.match(html, /reference-table-scroll/);
    assert.doesNotMatch(html, /review body for/);
  }
});

test("standalone review link uses the visible eligible reference and works without a reference", () => {
  const link = references => renderToStaticMarkup(React.createElement(Workspace, { ...props, references, reviewAsin: "" }))
    .match(/<a[^>]+href="([^"]+)"[^>]*>独立评论分析<\/a>/)?.[1];
  assert.equal(link(props.references), "/review-analyzer?asin=B000000001");
  assert.equal(link([props.references[2]]), "/review-analyzer");
  assert.equal(link([props.references[3]]), "/review-analyzer");
  assert.equal(link([]), "/review-analyzer");
});

test("review exports identify the edition and put referenced decisions before evidence tables", () => {
  const presentation = load("components/candidate/officialReviewPresentation.ts");
  const brief = load("components/candidate/OfficialReviewBrief.tsx", {
    "./officialReviewPresentation": presentation,
    "./OfficialReviewBrief.module.css": { __esModule: true, default: {} },
  });
  const details = load("components/candidate/OfficialReviewDetails.tsx", {
    "@/components/product/ProductImage": { __esModule: true, default: () => null },
    "@/lib/officialTopicMetrics": load("lib/officialTopicMetrics.ts"),
    "./OfficialReviewBrief": brief,
    "./officialReviewPresentation": presentation,
  });
  const { officialReviewMarkdown } = load("components/candidate/officialReviewExport.ts", {
    "./OfficialReviewDetails": details, "./officialReviewPresentation": presentation,
  });
  const decision = { kind: "设计取舍", title: "先核对尺寸适配", hypothesis: "格内净宽可能限制取放", action: "试装常用物件", decision: "拿取受阻时调整格位", refs: ["fit"] };
  const report = { asin: "B000000001", snapshot_id: "fixture", summary: "保留分类收纳", statuses: {},
    topics: [
      { id: "fit", label: "整体尺寸", sentiment: "negative", mentions: 1, sources: [{ evidence_id: "archive-source", index: 2 }] },
      { id: "size", label: "整体尺寸", sentiment: "positive", mentions: 8, sources: [] },
      { id: "store", label: "收纳整理", sentiment: "positive", mentions: 10, sources: [] },
      { id: "old", label: "历史提及", sentiment: "positive", historical: true, mentions: 100, sources: [] },
      { id: "unknown", label: "缺少计数", sentiment: "negative", mentions: null, sources: [] },
    ],
    insights: { combined: [decision] } };
  const local = officialReviewMarkdown(report, []);
  const historic = officialReviewMarkdown(report, [], { version: 1, model: "old", findings: [decision] });
  const cloud = {
    version: 3, model: "fixture-model", generated_at: "2026-12-02", findings: [decision],
    sections: {
      causes: [{ ...decision, title: "尺寸不符的原因假设", hypothesis: "外形可能限制手部取放。" }],
      scenarios: [{ ...decision, title: "日常收纳", scenario: "用完后整理窄台面", task: "在保持邻格物品原位时取回常用物。" }],
      synthesis: [{ ...decision, title: "先核对格位和取用空间" }],
    },
  };
  const enhanced = officialReviewMarkdown(report, [], cloud);
  assert.match(local, /^# 官方评论报告 · 本机证据与判断/);
  assert.match(local, /未生成新版 DeepSeek 分析/);
  assert.match(historic, /历史云端验样建议/);
  assert.match(enhanced, /^# 官方评论报告 · DeepSeek 多维分析/);
  assert.match(enhanced, /验完怎么决定　拿取受阻时调整格位/);
  assert.match(enhanced, /整体尺寸（负向，archive-source#3）/);
  const quick = enhanced.split("## 用户反馈分布")[1].split("## 差评痛点")[0];
  assert.match(quick, /\| 正向 \| 收纳整理 \| 10 \|/);
  assert.match(quick, /\| 负向 \| 整体尺寸 \| 1 \|/);
  assert.doesNotMatch(quick, /历史提及|缺少计数/);
  assert.match(enhanced, /\| 整体尺寸 \| 提及 8 次 \| 提及 1 次 \|/);
  for (const heading of ["差评痛点", "评价主题表现", "常见差评问题与可能原因", "使用情境洞察", "综合洞察"]) {
    assert.ok(enhanced.includes("## " + heading));
  }
  const oldEdition = officialReviewMarkdown(report, [], { ...cloud, version: 2, sections: undefined });
  assert.match(oldEdition, /旧版归档尚未生成该维度/);
  assert.match(oldEdition, /## 旧版云端判断/);
  assert.ok(enhanced.indexOf("先核对格位和取用空间") < enhanced.indexOf("## 证据附录"));
  const html = renderToStaticMarkup(React.createElement(brief.OfficialReviewBrief, { report, cloud }));
  assert.match(html, /用户反馈分布/);
  assert.match(html, /width:100%/);
  assert.match(html, /width:10%/);
  assert.match(html, /展开分析过程/);
  assert.match(html, /正负反馈并存/);
  assert.match(html, /用户任务/);
  assert.doesNotMatch(html, /历史提及/);
});
