const assert = require("node:assert/strict");
const test = require("node:test");
const ts = require("typescript");
const fs = require("node:fs");
const source = fs.readFileSync(require.resolve("../src/lib/operations.ts"), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } });
const helpers = {};
new Function("exports", compiled.outputText)(helpers);
const { sourcingAction, searchesToReview } = helpers;

const ready = {
  connected: true, browser_ready: true, main_enabled: true, navigation_enabled: true,
  daily_visits: 500, rate: {used: 2, limit: 6}, site_session: {state: "signed_in"},
};

test("service health alone cannot authorize collection", () => {
  const status = overrides => sourcingAction({...ready, ...overrides});
  assert.equal(status({}).href, "/supply-chain");
  assert.equal(status({connected: false}).command, "scraper-service/start");
  assert.equal(status({main_enabled: false}).href, "/settings#runtime-scraper_1688");
  assert.equal(status({navigation_enabled: false}).href, "/settings#scraper-control");
  assert.match(status({waiting_seconds: 8}).title, /排队/);
  assert.match(status({rate: null}).title, /待确认/);
  assert.match(status({blocked_until:"2099-01-01T00:00:00Z",pause_reason:"COLLECTION_PAUSED"}).title, /自动暂停/);
  assert.equal(status({browser_ready: false}).command, "scraper-restart");
  assert.equal(status({site_session: {state: "verification_required"}}).command, "scraper-open-login");
  assert.match(status({blocked_until: "2099-01-01T00:00:00Z"}).title, /冷却/);
});

test("only the newest attempt per keyword needs review", () => {
  const runs = [
    {keyword:"a",status:"succeeded",result_count:2}, {keyword:"a",status:"failed"},
    {keyword:"b",status:"partial"}, {keyword:"b",status:"failed"},
    {keyword:"c",status:"succeeded",result_count:0}, {keyword:"d",status:"running"},
  ];
  assert.deepEqual(searchesToReview(runs).map(run => run.keyword), ["b","c"]);
});

test("incomplete listings can be inspected without treating failed or empty tasks as results", () => {
  const result = {source: "low_quality", quality_gate: {passed: false}, results: [{offer_id: "123456"}]};
  const reply = {error: "SCRAPER_LOW_QUALITY", data: {task: {status: "succeeded"}, result}};
  assert.equal(helpers.hasReviewableListings(reply), true);
  assert.equal(helpers.hasReviewableListings({...reply, error: "AUTH_REQUIRED"}), false);
  assert.equal(helpers.hasReviewableListings({...reply, data: {...reply.data, task: {status: "failed"}}}), false);
  assert.equal(helpers.hasReviewableListings({...reply, data: {...reply.data, result: {...result, results: []}}}), false);
});
