/* Navigation is a reference to a current object, never authority to rebind it. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const ts = require('typescript');
const sourceRoot = path.join(__dirname, '../src/lib');
function load(name) {
  const filename = path.join(sourceRoot, name.endsWith('.ts') ? name : `${name}.ts`);
  const compiled = ts.transpileModule(fs.readFileSync(filename, 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText;
  const module = { exports: {} };
  new Function('require', 'module', 'exports', compiled)(dependency => {
    assert.ok(dependency.startsWith('./'), 'Navigation tests may only load local pure helpers');
    return load(dependency.slice(2));
  }, module, module.exports);
  return module.exports;
}
const { resolveOpportunityLocation, opportunityLocationHref, opportunityNextHref, opportunityStepLabel, safeJourneyReturnPath, journeyToolHref, opportunitySupplierHref, sourcingReturnHref } = load('journeyNavigation');
const copy = value => JSON.parse(JSON.stringify(value));
const scope = { opportunity_id: 'op-a', marketplace: 'US', keyword: 'fixture bags', category: 'general', scope_version: 1 };
const opportunity = {
  opportunity_id: 'op-a', research_scope: scope,
  references: [{ reference_id: 'ref-a', asin: 'B000000001', role: 'competitor', scope }, { reference_id: 'ref-b', asin: 'B000000002', role: 'competitor', scope }],
  concepts: [{ concept_id: 'concept-a', current_version_id: 'version-a2', versions: [
    { version_id: 'version-a1', reference_ids: ['ref-a'], scope },
    { version_id: 'version-a2', reference_ids: ['ref-a'], scope },
  ] }],
  sourcing_matches: [
    { match_id: 'match-a', concept_version_id: 'version-a2', match_status: 'confirmed', scope, quotes: [
      { quote_id: 'quote-a', match_id: 'match-a', concept_version_id: 'version-a2', scope },
    ] },
    { match_id: 'match-b', concept_version_id: 'version-a2', match_status: 'confirmed', scope, quotes: [
      { quote_id: 'quote-b', match_id: 'match-b', concept_version_id: 'version-a2', scope },
    ] },
  ],
};
const selection = { workspace: 'candidate', version: 'version-a2', match: 'match-a', quote: 'quote-a', primary: 'ref-a' };
const query = () => new URL(opportunityLocationHref('op-a', selection), 'https://productscout.invalid').searchParams;

test('a full current selection roundtrips through a reloadable opportunity URL', () => {
  const result = resolveOpportunityLocation(opportunity, query());
  assert.deepEqual(result.location, selection);
  assert.deepEqual(result.invalid, []);
});

test('the saved concept editor position roundtrips independently from the sourcing selection', () => {
  const editor = { ...selection, workspace: 'concepts', concept: 'concept-a', conceptVersion: 'version-a2' };
  const href = opportunityLocationHref('op-a', editor);
  const resolved = resolveOpportunityLocation(opportunity, new URL(href, 'https://productscout.invalid').searchParams);
  assert.deepEqual(resolved.location, editor);
  assert.deepEqual(resolved.invalid, []);
});

test('a superseded or foreign editor version is cleared instead of silently opening the latest version', () => {
  for (const [concept, version] of [['concept-a', 'version-a1'], ['foreign-concept', 'version-a2']]) {
    const input = query(); input.set('concept_id', concept); input.set('concept_version_id', version);
    const resolved = resolveOpportunityLocation(opportunity, input);
    assert.equal(resolved.location.concept, undefined);
    assert.equal(resolved.location.conceptVersion, undefined);
    assert.ok(resolved.invalid.includes('编辑方案'));
    assert.equal(resolved.location.match, 'match-a');
  }
});

test('unknown and other-opportunity IDs are cleared with explicit affected-field notices', () => {
  const input = new URLSearchParams('workspace=candidate&version_id=foreign-version&match_id=foreign-match&quote_id=foreign-quote&primary_reference_id=foreign-reference');
  const result = resolveOpportunityLocation(opportunity, input);
  assert.deepEqual(result.location, { workspace: 'candidate', version: '', match: '', quote: '', primary: '' });
  assert.deepEqual(result.invalid, ['方案版本', '货源', '报价', '主要参考']);
});

test('a superseded concept version cannot restore its downstream choice chain', () => {
  const input = query(); input.set('version_id', 'version-a1');
  const result = resolveOpportunityLocation(opportunity, input);
  assert.equal(result.location.version, ''); assert.equal(result.location.match, '');
  assert.equal(result.location.quote, ''); assert.equal(result.location.primary, '');
  assert.ok(result.invalid.includes('方案版本'));
});

test('quote ownership and concept reference selection remain enforced in navigation', () => {
  const input = query(); input.set('quote_id', 'quote-b'); input.set('primary_reference_id', 'ref-b');
  const result = resolveOpportunityLocation(opportunity, input);
  assert.equal(result.location.version, 'version-a2'); assert.equal(result.location.match, 'match-a');
  assert.equal(result.location.quote, ''); assert.equal(result.location.primary, '');
  assert.deepEqual(result.invalid, ['报价', '主要参考']);
});

test('excluded references, rejected matches and stale research scopes cannot be silently restored', () => {
  const excluded = copy(opportunity); excluded.references[0].role = 'excluded';
  assert.equal(resolveOpportunityLocation(excluded, query()).location.primary, '');
  const rejected = copy(opportunity); rejected.sourcing_matches[0].match_status = 'rejected';
  const rejection = resolveOpportunityLocation(rejected, query());
  assert.equal(rejection.location.match, ''); assert.equal(rejection.location.quote, '');
  const stale = copy(opportunity); stale.research_scope.scope_version = 2;
  assert.deepEqual(resolveOpportunityLocation(stale, query()).location, { workspace: 'candidate', version: '', match: '', quote: '', primary: '' });
});

test('next actions target their actual workspaces and source entry preserves capture identity', () => {
  const expected = { DEMAND_UNVERIFIED: 'demand', DEMAND_NOT_SUPPORTED: 'demand', CONCEPT_MISSING: 'concepts', SOURCE_MISSING: 'sourcing', QUOTE_UNCONFIRMED: 'sourcing', REFERENCES_MISSING: 'references', SCENARIO_UNKNOWN: 'references' };
  for (const [code, workspace] of Object.entries(expected)) {
    const url = new URL(opportunityNextHref({ ...opportunity, readiness: { gaps: [{ code }] } }), 'https://productscout.invalid');
    assert.equal(url.searchParams.get('workspace'), workspace);
    if (code === 'SCENARIO_UNKNOWN') assert.equal(url.searchParams.get('anchor'), 'opportunity-settings');
  }
  const sourced = new URL(opportunityNextHref({ ...opportunity, readiness: { gaps: [{ code: 'DEMAND_UNVERIFIED' }] } }, 'capture_task_id=task-a&offer_id=12345'), 'https://productscout.invalid');
  assert.equal(sourced.searchParams.get('workspace'), 'sourcing');
  assert.equal(sourced.searchParams.get('capture_task_id'), 'task-a');
  assert.equal(sourced.searchParams.get('offer_id'), '12345');
});

test('decision next step can target official pricing ahead of generic readiness', () => {
  const withMissingConcept = { ...opportunity, readiness: { gaps: [{ code: 'CONCEPT_MISSING' }] } };
  const url = new URL(opportunityNextHref(withMissingConcept, '', 'COMPETITOR_PRICE_MISSING'), 'https://productscout.invalid');
  assert.equal(url.searchParams.get('workspace'), 'references');
  assert.equal(url.searchParams.get('anchor'), 'opportunity-research');
  assert.equal(url.searchParams.get('decision_research'), 'pricing');
  assert.equal(opportunityNextHref({ ...withMissingConcept, decision_next_step: 'COMPETITOR_PRICE_MISSING' }), url.pathname + url.search);
  assert.equal(opportunityStepLabel('COMPETITOR_PRICE_MISSING'), '核对直接竞品报价');
});

test('an invalid tab gets a notice and a source entry chooses the sourcing workspace', () => {
  const result = resolveOpportunityLocation(opportunity, new URLSearchParams('tab=not-a-workspace&capture_task_id=task-a&offer_id=12345'));
  assert.equal(result.location.workspace, 'sourcing'); assert.deepEqual(result.invalid, ['工作区']);
  const href = opportunityLocationHref('op-a', selection, 'tab=old&capture_task_id=task-a&offer_id=12345');
  assert.ok(!new URL(href, 'https://productscout.invalid').searchParams.has('tab'));
});

test('tool URLs preserve explicit keyword ASIN concept and a safe exact return location', () => {
  const returnTo = opportunityLocationHref('op-a', selection);
  const href = journeyToolHref('/keyword-research', { opportunityId: 'op-a', keyword: '收纳 bags & clips', asin: 'B000000001', conceptVersionId: 'version-a2', returnTo });
  const parsed = new URL(href, 'https://productscout.invalid');
  assert.equal(parsed.pathname, '/keyword-research');
  assert.equal(parsed.searchParams.get('keyword'), '收纳 bags & clips');
  assert.equal(parsed.searchParams.get('asin'), 'B000000001');
  assert.equal(parsed.searchParams.get('concept_version_id'), 'version-a2');
  assert.equal(parsed.searchParams.get('return_to'), returnTo);
  assert.equal(parsed.searchParams.get('marketplace'), 'US');
});

test('return links allow only local product workspaces', () => {
  const allowed = ['/opportunities/op-a?workspace=sourcing&match_id=match-a', '/candidates/candidate-a?workspace=profit-risk', '/supply-chain#history'];
  for (const value of allowed) assert.equal(safeJourneyReturnPath(value), value);
  for (const value of [null, '', 'https://example.invalid', '//example.invalid', '/api/v1/candidates', '/settings', '/candidates/../../api/private', '/candidates\\other', '/candidates\n/other'])
    assert.equal(safeJourneyReturnPath(value), null);
  const rejected = new URL(journeyToolHref('/keyword-research', { returnTo: 'https://example.invalid' }), 'https://productscout.invalid');
  assert.equal(rejected.searchParams.has('return_to'), false);
});

test('1688 lookup carries the reference and returns the chosen capture to the same current concept', () => {
  const origin = 'https://productscout.invalid';
  const lookup = new URL(opportunitySupplierHref('op-a', 'B000000001', 'version-a2'), origin);
  assert.equal(lookup.pathname, '/supply-chain');
  assert.equal(lookup.searchParams.get('tab'), 'supplier1688');
  assert.equal(lookup.searchParams.get('opportunity_id'), 'op-a');
  assert.equal(lookup.searchParams.get('reference_asin'), 'B000000001');
  assert.equal(lookup.searchParams.get('version_id'), 'version-a2');
  const result = new URL(sourcingReturnHref('op-a', 'version-a2', { taskId: 'capture-1', offerId: '12345' }), origin);
  assert.equal(result.pathname, '/opportunities/op-a');
  assert.equal(result.searchParams.get('capture_task_id'), 'capture-1');
  assert.equal(result.searchParams.get('offer_id'), '12345');
  const resolved = resolveOpportunityLocation(opportunity, result.searchParams);
  assert.equal(resolved.location.workspace, 'sourcing');
  assert.equal(resolved.location.version, 'version-a2');
});
