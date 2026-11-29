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

function loadScreening() {
  const filename = path.join(__dirname, "../src/lib/opportunityPoolScreening.ts");
  const source = ts.transpileModule(fs.readFileSync(filename, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
  }).outputText;
  const module = { exports: {} };
  new Function("require", "module", "exports", source)(name => {
    assert.equal(name, "./opportunityPool");
    return fixture.exports;
  }, module, module.exports);
  return module.exports;
}

test("pool combines known specs, sample and price coverage while retaining unknowns by default", () => {
  const { screenPool } = loadScreening();
  const spec = { classification_id: "11", package_quantity: 2, materials: ["Wood"],
    item_dimensions_cm: { length: 20, width: 12, height: 10 }, package_dimensions_cm: { weight_g: 400 } };
  const quote = { state: "observed", offer_points_usd: [25], expires_at: fresh };
  const group = (id, itemSpec, price, refs = {}) => ({ id, demand: [],
    feedback: { review_topics: [], return_topics: [] },
    references: [{ asin: id, family_key: "family:" + id, price, spec: itemSpec, ...refs }],
  });
  const data = [group("one", spec, quote), group("two", spec, quote),
    group("large", { ...spec, package_dimensions_cm: { weight_g: 700 } }, quote),
    group("unknown", { ...spec, package_dimensions_cm: {} }, { state: "unqueried" })];
  const filter = { min: "20", max: "30", repeat: false, packageCount: "2", material: "Wood",
    maxPackageWeight: "500", comparableOnly: true };
  const selected = screenPool(data, filter, now, []);
  assert.deepEqual(selected.summary, { matching: 2, pending: 1, excluded: 1 });
  assert.deepEqual(selected.groups.map(item => item.id), ["one", "two", "unknown"]);
  assert.deepEqual(screenPool(data, { ...filter, hideUnknown: true }, now, []).groups.map(item => item.id), ["one", "two"]);
  assert.equal(screenPool(data, { ...filter, sampleCount: "2" }, now, []).groups.length, 0);
});

test("pool uses explicit demand grain, dated themes, fees and restrictions", () => {
  const { screenPool } = loadScreening();
  const cutoff = new Date(now - 86400_000).toISOString();
  const data = [{ id: "first", demand: [{ metric: "CONVERSION_RATE", value: .19, data_cutoff: cutoff,
    state: "positive", consecutive_periods: 3 }], feedback: {
    review_topics: [{ topic: "Unstable", sentiment: "negative", samples: [{ observed_at: cutoff, confirmed_family: true }, { observed_at: cutoff, confirmed_family: true }] }],
    return_topics: [{ topic: "Assembly", observed_at: cutoff }],
  }, references: [{ asin: "A", family_key: "family:1", price: { state: "unqueried" }, spec: { item_dimensions_cm: {} },
    fee: { state: "observed", amount_usd: 6, expires_at: fresh },
    restriction: { state: "no_reported_restriction", expires_at: fresh },
  }] }];
  const filter = { ...emptyPoolFilters, recentDemand: true, demandMetric: "CONVERSION_RATE", demandMin: "15", demandPeriods: "2",
    reviewTopic: "unstable", recurringTopic: true, returnTopic: "assembly",
    maxFee: "7", listingStatus: "no_reported_restriction", hideUnknown: true };
  assert.equal(screenPool(data, filter, now, []).summary.matching, 1);
  assert.equal(screenPool(data, { ...filter, demandScope: "keyword" }, now, []).summary.pending, 1);
  assert.equal(screenPool(data, { ...filter, maxFee: "5" }, now, []).summary.excluded, 1);
  assert.equal(screenPool(data, filter, Date.parse(fresh), []).groups.length, 0);
});

test("per-unit price ignores catalog package quantity until sales units are confirmed", () => {
  const { screenPool } = loadScreening();
  const price = { state: "observed", offer_points_usd: [24], expires_at: fresh };
  const row = { asin: "A", spec: { package_quantity: 2, item_dimensions_cm: {} }, price, family_key: "asin:A" };
  const mk = (reference) => [{ id: "group", demand: [], feedback: { review_topics: [], return_topics: [] }, references: [reference] }];
  const filter = { ...emptyPoolFilters, priceUnit: "each", min: "10", max: "13" };
  assert.equal(screenPool(mk(row), filter, now, []).summary.pending, 1);
  assert.equal(screenPool(mk({ ...row, confirmed_sales_unit: { count: 2 } }), filter, now, []).summary.matching, 1);
  assert.equal(screenPool(mk({ ...row, confirmed_sales_unit: { count: 3 } }), filter, now, []).summary.excluded, 1);
});
