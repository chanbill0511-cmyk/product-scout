/* Exercise the actual UI projection expressions without HTTP, browser state or app data. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const ts = require('typescript');
const text = fs.readFileSync(path.join(__dirname, '../src/app/(dashboard)/supply-chain/page.tsx'), 'utf8');
const source = ts.createSourceFile('supply-chain.tsx', text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
function find(predicate) {
  const matches = [];
  const visit = node => { if (predicate(node)) matches.push(node); ts.forEachChild(node, visit); };
  visit(source); assert.equal(matches.length, 1, 'Expected one actual UI projection');
  return matches[0];
}
function compile(code) {
  const compiled = ts.transpileModule(code, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText;
  const module = { exports: {} };
  new Function('module', 'exports', compiled)(module, module.exports);
  return module.exports.default;
}
const variable = name => find(node => ts.isVariableDeclaration(node) && node.name.getText(source) === name).initializer.getText(source);
const declaration = find(node => ts.isFunctionDeclaration(node) && node.name?.text === 'crawlStatusLabel');
const statusLabel = compile(`${declaration.getText(source)}\nexport default crawlStatusLabel;`);
const historySnapshot = compile(`export default ${variable('historySnapshot')};`);
const projectStatus = compile(`export default (context:any) => {const {resultTaskId,crawlTask,supplierResults,retainedCheckpointTaskId}=context;return (${variable('crawlStatus')});};`);
const incomplete = compile(`export default (context:any) => {const {isAlibaba,resultTaskId,crawlStatus,retainedCheckpointTaskId}=context;return (${variable('incompleteResult')});};`);

test('terminal task status remains explicit even when the result is a cached snapshot', () => {
  for (const [status, label] of [['cancelled', '已取消'], ['failed', '失败'], ['interrupted', '已中断'], ['succeeded', '采集完成']])
    assert.equal(statusLabel({ status, snapshot: true, cache_hit: true }), label);
  assert.equal(statusLabel({ snapshot: true }), '快照');
  assert.equal(statusLabel(undefined), '未知');
});

test('a selected history detail updates only its own snapshot and does not mutate the stored object', () => {
  const snapshot = { snapshot_task_id: 'old', crawl_status: { task_id: 'old', status: 'succeeded' }, results: [{ offer_id: '123' }] };
  const before = JSON.stringify(snapshot);
  const displayed = historySnapshot('old', { finished_at: '2026-11-10T00:00:00Z' }, snapshot, 'cancelled');
  assert.equal(displayed.crawl_status.status, 'cancelled');
  assert.equal(displayed.crawl_status.task_id, 'old');
  assert.equal(displayed.results, snapshot.results);
  assert.equal(JSON.stringify(snapshot), before);
});

test('a historical snapshot from another task keeps its own status and identity', () => {
  const snapshot = { snapshot_task_id: 'old', crawl_status: { task_id: 'old', status: 'cancelled', finished_at: '2026-11-08T00:00:00Z' } };
  const displayed = historySnapshot('new', { finished_at: '2026-11-10T00:00:00Z' }, snapshot, 'succeeded');
  assert.deepEqual(displayed.crawl_status, snapshot.crawl_status);
  const activeProjection = projectStatus({ resultTaskId: 'old', crawlTask: { task_id: 'new', status: 'running' }, supplierResults: snapshot });
  assert.equal(activeProjection, snapshot.crawl_status);
});

test('retaining a checkpoint never overwrites the actual final task status with partial', () => {
  for (const status of ['cancelled', 'failed', 'succeeded', 'running']) {
    const projected = projectStatus({ resultTaskId: 'task', crawlTask: { task_id: 'task', status },
      supplierResults: { crawl_status: { task_id: 'task', status: 'running' } }, retainedCheckpointTaskId: 'task' });
    assert.equal(projected.status, status);
    assert.equal(incomplete({ isAlibaba: false, resultTaskId: 'task', crawlStatus: projected, retainedCheckpointTaskId: 'task' }), true);
  }
});

test('result incompleteness is independent of task completion and other platforms', () => {
  assert.equal(incomplete({ isAlibaba: false, resultTaskId: 'old', crawlStatus: { status: 'cancelled' }, retainedCheckpointTaskId: null }), true);
  assert.equal(incomplete({ isAlibaba: false, resultTaskId: 'old', crawlStatus: { status: 'succeeded' }, retainedCheckpointTaskId: null }), false);
  assert.equal(incomplete({ isAlibaba: true, resultTaskId: 'old', crawlStatus: { status: 'cancelled' }, retainedCheckpointTaskId: 'old' }), false);
});

test('details with conflicts leave the core filter and remain visible in all records', () => {
  const project = compile(`export default (context:any) => {
    const {supplierResults,enrichments,titleFilter} = context;
    const resultTaskId = 'list', isAlibaba = false;
    const enrichmentKey = ({sourceTaskId,offerId,section}) => [sourceTaskId,offerId,section].join(':');
    ${['listTaskId','visibleSuppliers','titleSummary','titleKey','titleFilterValue','displayedSuppliers'].map(name =>
      'const '+name+' = '+variable(name)+';').join('\n')}
    return {titleSummary,displayedSuppliers,titleKey};
  };`);
  const context = {
    supplierResults: {keyword:'保鲜袋', title_match_summary:{supported:true,core:2},
      results:['1','2'].map(offer_id => ({offer_id,title_match:{tier:'core'}}))},
    enrichments: {'list:2:detail': {status:'succeeded',item:{title_match:{basis:'title_and_specs',tier:'weak',conflicts:['材质']}}}},
  };
  const filtered = project(context);
  assert.equal(filtered.titleSummary.conflicts, 1);
  assert.deepEqual(filtered.displayedSuppliers.map(row=>row.offer_id), ['1']);
  const all = project({...context,titleFilter:{key:filtered.titleKey,value:'all'}});
  assert.deepEqual(all.displayedSuppliers.map(row=>row.offer_id), ['1','2']);
  assert.equal(context.supplierResults.results[1].title_match.tier, 'core');
});
