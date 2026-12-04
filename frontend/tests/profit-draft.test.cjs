/* Input-draft contract checks. No browser, requests, credentials, or real data. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const ts = require('typescript');
const moduleUnderTest = { exports: {} };
const source = fs.readFileSync(path.join(__dirname, '../src/lib/profitDraft.ts'), 'utf8');
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText;
new Function('exports', 'module', compiled)(moduleUnderTest.exports, moduleUnderTest);
const { profitDraftKey, encodeProfitDraft, decodeProfitDraft, profitDraftContext, restoreProfitDraft } = moduleUnderTest.exports;
const copy = value => JSON.parse(JSON.stringify(value));
const values = {
  form: { product_cost: '7.25', selling_price: '19.9', budget: '', sample_cost_total: '0' },
  category: 'general', sizeTier: 'standard_small', quoteId: 'quote-a', evidenceIds: ['demand-a', 'risk-a'],
  fees: { fba_per_unit: '0', storage_per_unit: '', source: 'Fixture fee table', source_reference: 'fixture-only', verified_at: '2026-11-10' },
  fx: { rate: '0.14', source_reference: 'Fixture FX', captured_at: '2026-11-10' },
};
const project = {
  project_id: 'candidate-a', revision: 5, quote_selection_generation: 1,
  system_assessment: { evaluation_context: { candidate_scope: {
    marketplace: 'US', keyword: 'fixture storage', asin: 'B000000001', category: 'general', source_generation: 1,
    source_identity: { offer_id: '12345', variant: { name: '500ml', attributes: { material: 'silicone' } },
      sales_unit: { label: 'pack', units_per_sale: 2 } },
  } } },
};
const context = profitDraftContext(project);
const makeDraft = () => decodeProfitDraft(encodeProfitDraft('owner-a', 'candidate-a', context, values), 'owner-a', 'candidate-a');

test('draft storage keys isolate both owner and candidate without delimiter collisions', () => {
  const keys = [['owner-a', 'candidate-a'], ['owner-b', 'candidate-a'], ['owner-a', 'candidate-b'], ['a:b', 'c'], ['a', 'b:c']].map(args => profitDraftKey(...args));
  assert.equal(new Set(keys).size, keys.length);
});

test('draft serialization stores only inputs and never approvals, results, evidence facts, or tokens', () => {
  const encoded = encodeProfitDraft('owner-a', 'candidate-a', context, {
    ...values, reviewed: true, result: { is_scoring_eligible: true }, feeMode: 'confirmed',
    token: 'fixture-should-not-persist', evidence: { approved: true }, form: { ...values.form, authorization: 'fixture-secret' },
  });
  const saved = JSON.parse(encoded);
  for (const field of ['reviewed', 'result', 'feeMode', 'token', 'evidence']) assert.equal(saved.values[field], undefined);
  assert.equal(saved.values.form.authorization, undefined);
  assert.ok(!encoded.includes('fixture-should-not-persist') && !encoded.includes('fixture-secret'));
});

test('explicit zero and blank unknown values survive draft roundtrip', () => {
  const draft = makeDraft();
  assert.equal(draft.values.form.sample_cost_total, '0');
  assert.equal(draft.values.form.budget, '');
  assert.equal(draft.values.fees.fba_per_unit, '0');
  assert.equal(draft.values.fees.storage_per_unit, '');
  assert.equal(draft.values.form.product_cost, '7.25');
});

test('unreadable, oversized, unsupported and foreign drafts cannot be restored', () => {
  const encoded = encodeProfitDraft('owner-a', 'candidate-a', context, values);
  for (const text of [null, '', '{broken', 'x'.repeat(100001), encoded.replace('profit-draft.v1', 'profit-draft.v99')])
    assert.equal(decodeProfitDraft(text, 'owner-a', 'candidate-a'), null);
  assert.equal(decodeProfitDraft(encoded, 'owner-b', 'candidate-a'), null);
  assert.equal(decodeProfitDraft(encoded, 'owner-a', 'candidate-b'), null);
});

test('an ordinary task or revision update does not change the profit input identity', () => {
  const updated = { ...copy(project), revision: 18, tasks: [{ title: 'Call supplier' }], updated_at: '2026-11-10T01:00:00Z' };
  assert.equal(profitDraftContext(updated), context);
});

test('material scope, source, sales-unit and quote-selection changes invalidate the old input identity', () => {
  const modifications = [
    p => p.system_assessment.evaluation_context.candidate_scope.keyword = 'other fixture',
    p => p.system_assessment.evaluation_context.candidate_scope.asin = 'B000000002',
    p => p.system_assessment.evaluation_context.candidate_scope.category = 'electronics',
    p => p.system_assessment.evaluation_context.candidate_scope.source_identity.offer_id = '98765',
    p => p.system_assessment.evaluation_context.candidate_scope.source_identity.variant.attributes.material = 'glass',
    p => p.system_assessment.evaluation_context.candidate_scope.source_identity.sales_unit.units_per_sale = 3,
    p => p.system_assessment.evaluation_context.candidate_scope.source_generation = 2,
    p => p.quote_selection_generation = 2,
  ];
  for (const modify of modifications) { const updated = copy(project); modify(updated); assert.notEqual(profitDraftContext(updated), context); }
});

test('changing the selected seller-account context also invalidates saved fee assumptions', () => {
  const accountA = { ...copy(project), seller_account_alias: 'fixture-account-a' };
  const accountB = { ...copy(project), seller_account_alias: 'fixture-account-b' };
  assert.notEqual(profitDraftContext(accountA), profitDraftContext(accountB));
});

test('scope changes retain identifiable old inputs while clearing quote, evidence, package size and verification', () => {
  const restored = restoreProfitDraft(makeDraft(), context + '-changed', ['quote-a'], ['demand-a', 'risk-a'], 'electronics');
  assert.equal(restored.changed, true);
  assert.equal(restored.invalidated, true);
  assert.equal(restored.values.form.product_cost, '7.25');
  assert.equal(restored.values.form.selling_price, '19.9');
  assert.equal(restored.values.fees.fba_per_unit, '0');
  assert.equal(restored.values.category, 'electronics');
  assert.equal(restored.values.quoteId, '');
  assert.deepEqual(restored.values.evidenceIds, []);
  assert.equal(restored.values.sizeTier, '');
  assert.equal(restored.values.fees.verified_at, '');
  assert.deepEqual(restored.values.fx, { rate: '', source_reference: '', captured_at: '' });
});

test('unchanged scope restores the selected valid inputs without creating confirmation or a result', () => {
  const restored = restoreProfitDraft(makeDraft(), context, ['quote-a', 'quote-b'], ['demand-a', 'risk-a'], 'general');
  assert.equal(restored.invalidated, false);
  assert.equal(restored.values.quoteId, 'quote-a');
  assert.deepEqual(restored.values.evidenceIds, ['demand-a', 'risk-a']);
  assert.equal(restored.values.sizeTier, 'standard_small');
  assert.equal(restored.values.reviewed, undefined);
  assert.equal(restored.values.result, undefined);
  assert.equal(restored.values.feeMode, undefined);
});

test('a no-longer-qualified quote cannot be restored even if object scope is unchanged', () => {
  const restored = restoreProfitDraft(makeDraft(), context, ['quote-b'], ['demand-a', 'risk-a'], 'general');
  assert.equal(restored.changed, false);
  assert.equal(restored.invalidated, true);
  assert.equal(restored.values.quoteId, '');
  assert.equal(restored.values.fx.rate, '');
  assert.equal(restored.values.fees.verified_at, '');
  assert.equal(restored.values.form.product_cost, '7.25');
});

test('withdrawn evidence is removed without losing valid references or changing the stored original', () => {
  const draft = makeDraft(); const before = JSON.stringify(draft);
  const restored = restoreProfitDraft(draft, context, ['quote-a'], ['demand-a'], 'general');
  assert.equal(restored.invalidated, true);
  assert.deepEqual(restored.values.evidenceIds, ['demand-a']);
  assert.equal(restored.values.fees.verified_at, '');
  assert.equal(JSON.stringify(draft), before);
});
