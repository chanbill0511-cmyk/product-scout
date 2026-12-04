/* Focused render regression tests using the existing React/TypeScript install.
 * No browser automation, real credentials, HTTP calls, or app data are involved.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { createRequire } = require('node:module');
const test = require('node:test');

const frontend = path.resolve(__dirname, '..');
const sourceRoot = path.join(frontend, 'src');
const frontendRequire = createRequire(path.join(frontend, 'package.json'));
const ts = frontendRequire('typescript');
const React = frontendRequire('react');
const ReactDOMServer = frontendRequire('react-dom/server');
const cache = new Map();

function loadSource(relativePath) {
  const filename = path.join(sourceRoot, relativePath);
  if (cache.has(filename)) return cache.get(filename);
  const source = fs.readFileSync(filename, 'utf8');
  const js = ts.transpileModule(source, { compilerOptions: {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020,
    jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true,
  }}).outputText;
  const module = { exports: {} };
  cache.set(filename, module.exports);
  const isolatedRequire = (name) => {
    if (name === '@/lib/api') return {
      apiRequest() { throw new Error('HTTP is forbidden in journey render tests'); },
      apiFetch() { throw new Error('HTTP is forbidden in journey render tests'); },
      ApiError: class ApiError extends Error {},
    };
    if (name === 'next/link') return function Link({ children, ...props }) {
      return React.createElement('a', props, children);
    };
    if (name.startsWith('@/')) {
      const relative = name.slice(2);
      const resolved = [relative, `${relative}.ts`, `${relative}.tsx`, `${relative}/index.tsx`]
        .find((candidate) => fs.existsSync(path.join(sourceRoot, candidate)) && fs.statSync(path.join(sourceRoot, candidate)).isFile());
      assert.ok(resolved, `Missing source import ${name}`);
      return loadSource(resolved);
    }
    return frontendRequire(name);
  };
  new Function('require', 'module', 'exports', js)(isolatedRequire, module, module.exports);
  cache.set(filename, module.exports);
  return module.exports;
}

const Summary = loadSource('components/candidate/OpportunityResearch.tsx').ResearchSummary;
const { groupOfficialTopics, resolveOfficialTopicObservedAt } = loadSource('lib/officialTopicGroups.ts');
const ResearchRefs = loadSource('components/candidate/OpportunityResearchRefs.tsx').default;
const renderRefs = (refs, extraProps = {}) => ReactDOMServer.renderToStaticMarkup(
  React.createElement(ResearchRefs, { status: 'ready', refs, missingSnapshotIds: [], hydratedLegacy: false,
    onRetry: () => {}, ...extraProps }),
);
const displayedReferenceLines = (html) => [...html.matchAll(/<li(?:\s[^>]*)?>(.*?)<\/li>/gs)]
  .map((match) => match[1].replace(/<[^>]*>/g, ''));
const render = (payload, status = 'available', extraProps = {}) => ReactDOMServer.renderToStaticMarkup(
  React.createElement(Summary, { name: 'reference_B012345678', snapshotId: 'fixture-snapshot',
    topicSelections: [], onTopicSelect: () => {}, canSelectTopics: false,
    selectedReferenceIds: ['fixture-reference'], references: [{ reference_id: 'fixture-reference', asin: 'B012345678', role: 'competitor' }],
    ...extraProps, component: {
    status, last_success: { payload }, last_attempt: null,
  }}),
);
const occurrences = (html, term) => html.split(term).length - 1;
const topic = (label, sentiment, entityType = 'asin', entityId = 'B012345678') => ({
  topic: label, topic_id: `fixture-${label}`, sentiment, entity_type: entityType, entity_id: entityId,
  kind: sentiment === 'return' ? 'return' : 'review',
  endpoint: 'item_review_topics', source_evidence_id: `source-${label}`, evidence_version: 'v2',
  report_period: [{ start_date: '2026-10-01', end_date: '2026-10-31' }],
  metrics: { asin: { numberOfMentions: 0 } },
});

test('topic observation time comes from its exact frozen endpoint rather than a later record', () => {
  const item = { ...topic('时间来源原文', 'negative'), payload_hash: 'hash-frozen' };
  const evidence = { topic: item, selection: { snapshot_id: 'frozen', component_key: 'reference_B012345678', collection: 'review_topics', index: 0 } };
  const frozen = { snapshot_id: 'frozen', components: { reference_B012345678: { last_success: { payload: {
    review_topics: [item], components: { item_review_topics: { last_success: {
      source_evidence_id: item.source_evidence_id, payload_hash: 'hash-frozen', observed_at: '2026-11-08T12:00:00Z',
    } } },
  } } } } };
  const later = JSON.parse(JSON.stringify(frozen)); later.snapshot_id = 'later';
  later.components.reference_B012345678.last_success.payload.components.item_review_topics.last_success.observed_at = '2026-11-10T12:00:00Z';
  const original = JSON.stringify([frozen, later]);
  assert.equal(resolveOfficialTopicObservedAt(evidence, [later, frozen]), '2026-11-08T12:00:00Z');
  assert.equal(JSON.stringify([frozen, later]), original);
  const invalidSource = JSON.parse(JSON.stringify(frozen));
  invalidSource.components.reference_B012345678.last_success.payload.components.item_review_topics.last_success.source_evidence_id = 'another-source';
  assert.equal(resolveOfficialTopicObservedAt(evidence, [invalidSource]), null);
  const invalidHash = JSON.parse(JSON.stringify(frozen));
  invalidHash.components.reference_B012345678.last_success.payload.components.item_review_topics.last_success.payload_hash = 'another-hash';
  assert.equal(resolveOfficialTopicObservedAt(evidence, [invalidHash]), null);
  assert.equal(resolveOfficialTopicObservedAt({ ...evidence, topic: { ...item, entity_id: 'B000000002' } }, [frozen]), null);
  assert.equal(resolveOfficialTopicObservedAt(evidence, [later]), null);
});

test('missing feedback fields are not presented as zero results', () => {
  const html = render({});
  assert.equal(occurrences(html, '本次结果未提供'), 4);
  assert.equal(occurrences(html, '0 条'), 0);
  assert.match(html, /不能按零条或无风险理解/);
});

test('present empty feedback arrays remain distinct from missing data', () => {
  const html = render({ review_topics: [], return_topics: [] });
  assert.equal(occurrences(html, '本次结果未提供'), 0);
  assert.equal(occurrences(html, '0 条'), 4);
  assert.match(html, /本次未列出主题/);
});

test('negative-only feedback preserves original text and parent ASIN scope', () => {
  const html = render({ review_topics: [topic('原文负面一', 'negative'), topic('原文负面二', 'negative', 'parent_asin', 'B000000001')] });
  assert.match(html, /负向评价 · 2 条/);
  assert.match(html, /正向评价 · 0 条/);
  assert.match(html, /退货主题 · 本次结果未提供/);
  assert.match(html, /原文负面一/);
  assert.match(html, /父 ASIN · B000000001/);
});

test('return-only feedback preserves category and child ASIN scopes', () => {
  const html = render({ return_topics: [topic('退货原文一', 'return', 'browse_node', '123'), topic('退货原文二', 'return', 'child_asin', 'B000000002')] });
  assert.match(html, /退货主题 · 2 条/);
  assert.match(html, /正向评价 · 本次结果未提供/);
  assert.match(html, /类目节点 · 123/);
  assert.match(html, /子 ASIN · B000000002/);
});

test('partial empty results do not hide their coverage limitation', () => {
  const html = render({ review_topics: [], return_topics: [], status: 'partial' }, 'partial');
  assert.match(html, /部分组件未取得结果；各组计数仅代表本次已返回的主题/);
  assert.equal(occurrences(html, '0 条'), 4);
});

test('all 36 topics remain available beyond the first three representatives', () => {
  const positives = Array.from({ length: 16 }, (_, i) => topic(`正向原文${i + 1}`, 'positive'));
  const negatives = Array.from({ length: 10 }, (_, i) => topic(`负向原文${i + 1}`, 'negative'));
  const returns = Array.from({ length: 10 }, (_, i) => topic(`退货原文${i + 1}`, 'return', 'browse_node', '123'));
  const payload = { review_topics: [...positives, ...negatives], return_topics: returns };
  const html = render(payload);
  for (const item of [...positives, ...negatives, ...returns]) assert.ok(html.includes(item.topic), `Missing ${item.topic}`);
  for (const count of ['正向评价 · 16 条', '负向评价 · 10 条', '倾向未知的评价 · 0 条', '退货主题 · 10 条']) assert.ok(html.includes(count), count);
  for (const label of ['展开其余 13 条正向评价', '展开其余 7 条负向评价', '展开其余 7 条退货主题']) assert.ok(html.includes(label));
  assert.deepEqual(groupOfficialTopics(payload).map((group) => group.items.length), [16, 10, 0, 10]);
});

test('unknown sentiment and same-name topics from different scopes are not discarded or merged', () => {
  const same = [topic('同名主题', 'positive'), topic('同名主题', 'negative', 'browse_node', '123')];
  const payload = { review_topics: [...same, topic('未知倾向原文', 'neutral'), topic('没有倾向字段')], return_topics: [] };
  assert.deepEqual(groupOfficialTopics(payload).map((group) => group.items.length), [1, 1, 2, 0]);
  const html = render(payload);
  assert.equal(occurrences(html, '>同名主题<'), 2);
  assert.match(html, /倾向未知的评价 · 2 条/);
  assert.match(html, /ASIN · B012345678/);
  assert.match(html, /类目节点 · 123/);
  assert.match(html, /未知倾向原文/);
  assert.match(html, /没有倾向字段/);
});

test('a current archived partial result permits selecting its valid topic without a complete bundle', () => {
  const item = topic('可核对的局部主题', 'negative');
  const payload = { review_topics: [item], return_topics: [], components: {
    item_review_topics: { status: 'available', entity_type: item.entity_type, entity_id: item.entity_id,
      last_success: { source_evidence_id: item.source_evidence_id } },
  }};
  const html = render(payload, 'partial', { canSelectTopics: true });
  const button = html.match(/<button\b[^>]*>加入当前方案草稿<\/button>/)?.[0];
  assert.ok(button, 'A valid partial-result topic should have an explicit selection action');
  assert.doesNotMatch(button, /\sdisabled(?:=|\s|>)/, 'An unrelated missing component must not disable this valid topic');
  assert.match(html, /部分组件未取得结果/);
  const unarchived = render(payload, 'partial');
  const unarchivedButton = unarchived.match(/<button\b[^>]*>加入当前方案草稿<\/button>/)?.[0];
  assert.match(unarchivedButton || '', /\sdisabled(?:=|\s|>)/);
  const wrongEntity = render({ ...payload, components: { item_review_topics: {
    ...payload.components.item_review_topics, entity_id: 'B099999999',
  }}}, 'partial', { canSelectTopics: true });
  const wrongEntityButton = wrongEntity.match(/<button\b[^>]*>加入当前方案草稿<\/button>/)?.[0];
  assert.match(wrongEntityButton || '', /\sdisabled(?:=|\s|>)/);
  const unselectedReference = render(payload, 'partial', { canSelectTopics: true, selectedReferenceIds: [] });
  const unselectedButton = unselectedReference.match(/<button\b[^>]*>加入当前方案草稿<\/button>/)?.[0];
  assert.match(unselectedButton || '', /\sdisabled(?:=|\s|>)/);
});

test('a selected topic is identified in the draft instead of offering the same add action again', () => {
  const item = topic('已选择主题', 'negative');
  const html = render({ review_topics: [item], return_topics: [] }, 'partial', {
    canSelectTopics: true,
    topicSelections: [{ snapshot_id: 'fixture-snapshot', component_key: 'reference_B012345678', collection: 'review_topics', index: 0, topic_id: item.topic_id }],
  });
  assert.match(html, /已加入当前方案草稿/);
  assert.equal(occurrences(html, '>加入当前方案草稿</button>'), 0);
});

test('nested pricing shows selected-ASIN offers and explicit zero shipping while preserving the whole original', () => {
  const primary = 'B012345678';
  const other = 'B000000002';
  const payload = { responses: [
    { body: { asin: primary,
      featuredBuyingOptions: [{ buyingOptionType: 'NEW', segmentedFeaturedOffers: [{
        listingPrice: { amount: 14.99, currencyCode: 'USD' },
        shippingOptions: [{ shippingOptionType: 'DEFAULT', price: { amount: 0, currencyCode: 'USD' } }],
      }] }],
      lowestPricedOffers: [{ lowestPricedOffersInput: { itemCondition: 'New' }, offers: [{
        listingPrice: { amount: 13.5, currencyCode: 'USD' },
      }] }], referencePrices: [{ name: 'WasPrice', price: { amount: 20, currencyCode: 'USD' } }],
    } },
    { body: { asin: other, featuredBuyingOptions: [{ segmentedFeaturedOffers: [{ listingPrice: { amount: 99.99, currencyCode: 'USD' } }] }] } },
  ] };
  const refs = [{ operation: 'pricing', component_key: 'competitive_summary', snapshot_id: 'pricing-fixture',
    status: 'available', asin: primary, marketplace: 'US', inputs: { asins: [primary, other] }, payload,
    interpretation: 'REFERENCE_ONLY', is_cost_fact: false, is_risk_clearance: false }];
  const before = JSON.stringify(refs);
  const html = renderRefs(refs);
  const lines = displayedReferenceLines(html).join('\n');
  assert.match(lines, /14\.99/);
  assert.match(lines, /13\.5/);
  assert.match(lines, /20/);
  assert.match(lines, /运费[^\n]*\b0(?:\.0)?\b/);
  assert.ok(!lines.includes(other) && !lines.includes('99.99'), 'Another ASIN must not enter this derived summary');
  assert.match(html, /研究原始回包与来源摘要/);
  assert.ok(JSON.stringify(refs).includes(other) && JSON.stringify(refs).includes('99.99'), 'The lazy disclosure must retain the complete original payload');
  assert.equal(JSON.stringify(refs), before);
});

test('fee summary uses only the selected ASIN and retains explicit zero fees', () => {
  const primary = 'B012345678';
  const other = 'B000000002';
  const payload = [
    { Status: 'Success', FeesEstimateIdentifier: { IdValue: primary, SellerId: 'fixture-seller-primary' }, FeesEstimate: {
      TotalFeesEstimate: { Amount: 6.5, CurrencyCode: 'USD' },
      FeeDetailList: [{ FeeType: 'ReferralFee', FinalFee: { Amount: 0, CurrencyCode: 'USD' } }],
    } },
    { Status: 'Success', FeesEstimateIdentifier: { IdValue: other, SellerId: 'fixture-seller-other' }, FeesEstimate: { TotalFeesEstimate: { Amount: 88.8, CurrencyCode: 'USD' } } },
  ];
  const html = renderRefs([{ operation: 'fees', component_key: 'product_fees', snapshot_id: 'fee-fixture', status: 'available',
    asin: primary, marketplace: 'US', payload, inputs: { quotes: [
      { asin: primary, selling_price: 19.9, shipping_price: 0, fulfillment: 'FBA' },
      { asin: other, selling_price: 99, shipping_price: 3, fulfillment: 'FBM' },
    ] } }]);
  const lines = displayedReferenceLines(html).join('\n');
  assert.match(lines, /6\.5/);
  assert.match(lines, /\b0(?:\.0)?\b/);
  assert.ok(!lines.includes(other) && !lines.includes('88.8'));
  assert.match(html, /研究原始回包与来源摘要/);
  assert.ok(JSON.stringify(payload).includes(other) && JSON.stringify(payload).includes('88.8'));
  assert.match(html, /不作为本商品的确认成本/);
  assert.match(html, /费用回包卖家标识/);
  assert.ok(html.includes('fixture-seller-primary'));
  assert.ok(!html.includes('fixture-seller-other'), 'A different ASIN seller must not enter the default fee context');
});

test('approval-required and missing research records remain distinct from risk clearance', () => {
  const html = renderRefs([{ operation: 'restrictions', component_key: 'restrictions_B012345678',
    snapshot_id: 'restriction-fixture', status: 'available', asin: 'B012345678', marketplace: 'US',
    account_scope: 'fixture-seller', payload: { restrictions: [{ reasons: [{
      reasonCode: 'APPROVAL_REQUIRED', message: 'Fixture approval condition',
    }] }] } }], { missingSnapshotIds: ['missing-fixture'] });
  assert.match(html, /需要审批/);
  assert.match(html, /原始研究快照缺失/);
  assert.match(html, /不代表本方案已经受限或获准/);
  const empty = renderRefs([]);
  assert.match(empty, /未知不表示零费用或已放行/);
  const failed = renderRefs([], { status: 'error' });
  assert.match(failed, /读取失败/);
  assert.ok(!failed.includes('来源机会没有'));
});
