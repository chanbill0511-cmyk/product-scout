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
