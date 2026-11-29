const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const ts = require("typescript");

const filename = path.join(__dirname, "../src/lib/opportunityPool.ts");
const compiled = ts.transpileModule(fs.readFileSync(filename, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
}).outputText;
const fixture = { exports: {} };
new Function("module", "exports", compiled)(fixture, fixture.exports);
const { currentPrice, emptyPoolFilters, filterPool, priceBounds } = fixture.exports;
const now = Date.parse("2026-11-29T08:00:00Z");
const expired = "2026-11-29T07:00:00Z";
const fresh = "2026-11-29T08:10:00Z";
const groups = [{ references: [
  { asin: "B012345678", price: { state: "observed", offer_points_usd: [25], expires_at: fresh } },
  { asin: "B012345679", price: { state: "observed", offer_points_usd: [15, 35], expires_at: fresh } },
  { asin: "B012345670", price: { state: "no_price" } },
  { asin: "B012345671", price: { state: "unavailable", error_code: "HTTP_403" } },
] }];

test("bathroom counter organizer set uses offers within the entered range and leaves unknowns visible", () => {
  const selected = filterPool(groups, { min: "20", max: "30", repeat: true }, now);
  assert.deepEqual(selected.summary, { matching: 1, pending: 2, excluded: 1 });
  assert.deepEqual(selected.groups[0].references.map(row => row.asin), ["B012345678", "B012345670", "B012345671"]);
  assert.deepEqual(filterPool(groups, emptyPoolFilters, now).groups, groups);
  assert.equal(filterPool([{ references: groups[0].references.slice(0, 2) }], { min: "100", max: "", repeat: false }, now).groups.length, 0);
});

test("expired prices become pending and invalid bounds never qualify for a query", () => {
  assert.equal(currentPrice({ state: "observed", offer_points_usd: [25], expires_at: expired }, now).state, "historical");
  assert.deepEqual(filterPool(groups, { min: "20", max: "30", repeat: true }, Date.parse(fresh)).summary,
    { matching: 0, pending: 4, excluded: 0 });
  assert.equal(priceBounds({ min: "30", max: "20", repeat: false }).valid, false);
  assert.equal(priceBounds({ min: "", max: "", repeat: false }).active, false);
  assert.equal(priceBounds({ min: "0", max: "", repeat: false }).active, true);
});

test("comparison requires fresh observations, matching dimensions and packaging, and independent samples", () => {
  const { comparableQuotes, representativeReferences } = fixture.exports;
  const spec = { package_quantity: 2, item_dimensions_cm: { length: 20, width: 12, height: 10 } };
  const row = (asin, family_key, overrides = {}) => ({
    asin, family_key, is_parent: false, spec, price: { state: "observed", offer_points_usd: [25], expires_at: fresh },
    ...overrides,
  });
  const first = { id: "stacked", references: [row("A", "family-x"), row("A2", "family-x"), row("P", "family-x", { is_parent: true })] };
  const second = { id: "tray", references: [row("B", "family-y"), row("B2", "family-y"), row("C", "family-z", {
    spec: { ...spec, package_quantity: 1 },
  })] };
  assert.deepEqual(representativeReferences(first, 2).map(item => item.asin), ["A"]);
  assert.deepEqual(comparableQuotes([first, second], now)[0].map(item => item.reference.asin), ["A", "B"]);
  assert.deepEqual(comparableQuotes([first, { ...second, references: [row("D", "family-y", {
    spec: { ...spec, item_dimensions_cm: { length: 20, width: 12 } },
  })] }], now), []);
  assert.deepEqual(comparableQuotes([first, second], Date.parse(fresh)), []);
});
