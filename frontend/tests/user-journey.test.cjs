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
const { buildOfficialResearchDigest, researchEvidenceAsinExcerpt } = loadSource('lib/officialResearchDigest.ts');
const CatalogPreview = loadSource('components/candidate/CatalogPreview.tsx').default;
const { discoveryBatches, keywordList, packageTier, priceScreen } = loadSource('lib/multiKeywordScreen.ts');

test('inspiration carries the single catalog job into the multi query and preserves resumable pricing', () => {
  const seed = {keyword: 'Under Desk Tray', catalogId: 'single-catalog'};
  const existing = [{keyword: 'No-Drill Tray', catalogId: 'multi-catalog', pricingIds: ['pricing-job']}];
  const result = discoveryBatches(['under  desk tray', 'no-drill tray', 'Cable Rack'], existing, seed);
  assert.deepEqual(result, [
    {keyword: 'under  desk tray', catalogId: 'single-catalog'}, existing[0], {keyword: 'Cable Rack'},
  ]);
  assert.equal(result[1], existing[0]);
  assert.deepEqual(discoveryBatches(['no-drill tray'], [], seed), [{keyword: 'no-drill tray'}]);
});
const { priceBounds } = loadSource('lib/opportunityPool.ts');

const US = 'ATVPDKIKX0DER';
const digestAsins = ['B012345678', 'B012345679', 'B012345670', 'B012345671'];
const amount = (value, currencyCode = 'USD') => ({ amount: value, currencyCode });
const observedAt = '2026-12-03T06:40:00+00:00';
const digestStudy = (operation, components, fields = {}) => ({ operation, scope: { marketplace: 'US' }, observed_at: observedAt, components, ...fields });
const success = (payload, extra = {}) => ({ status: 'available', last_success: { payload, observed_at: observedAt, ...extra } });

test('cross-keyword screening keeps rounded limits, stale prices, and missing packages distinct', () => {
  assert.deepEqual(keywordList('Cable bag\n cable  BAG，Cup holder'), ['Cable bag', 'Cup holder']);
  assert.equal(packageTier({length: 20.32, width: 45.72, height: 35.56, weight_g: 9071.85}), 'standard_large');
  assert.equal(packageTier({length: 45.73, width: 8, height: 2, weight_g: 300}), 'oversize');
  assert.equal(packageTier({length: 10, width: 8, height: 2}), 'unknown');
  const bounds = priceBounds({min: '19.90', max: '30.00', repeat: false});
  const now = Date.parse('2026-12-03T09:00:00Z');
  const observed = (price, expires_at = '2026-12-03T10:00:00Z') => ({price: {state: 'observed', offer_points_usd: [price], expires_at}});
  assert.equal(priceScreen(observed(19.90), bounds, now), 'included');
  assert.equal(priceScreen(observed(19.89), bounds, now), 'excluded');
  assert.equal(priceScreen(observed(26, '2026-12-03T09:00:00Z'), bounds, now), 'pending');
});

test('the catalog shows the exact Amazon link, distinct review counts, and observed-only category trends', () => {
  const [asin] = digestAsins;
  const url = `https://www.amazon.com/dp/${asin}`;
  const metrics = { observations: { data: {
    review: { rating: 4.7, rating_count: null, review_count: 0, scope: 'variation', observed_at: observedAt, source_url: url },
    tracking: { enabled: true, status: 'partial', last_checked_at: observedAt },
    window_start: '2026-09-05', window_end: '2026-12-03',
    days: [{ day: '2026-11-30', quote: null, ranks: [
      { category_id: 'category:2', category: 'Storage', rank: 128 },
      { category_id: 'department:home', category: 'Storage', rank: 4000 },
    ] }, { day: '2026-12-03', quote: { price_min_usd: 19.99, price_max_usd: 24.99 }, ranks: [] }],
  } } };
  const html = ReactDOMServer.renderToStaticMarkup(React.createElement(CatalogPreview, {
    row: { asin, title: 'Desk drawer organizer', variation_role: 'child' }, metrics, observedAt,
  }));
  assert.ok(html.includes('查看 Amazon 价格历史') && html.includes(`href="${url}"`));
  assert.match(html, /评分数<\/dt><dd[^>]+>未记录/);
  assert.match(html, /文字评论数<\/dt><dd[^>]+>0/);
  assert.match(html, /变体共享/);
  assert.match(html, /近 90 天本机报价与 BSR · 2 个观测日/);
  assert.ok(html.includes('value="category:2"') && html.includes('value="department:home"'));
  assert.ok(html.includes('$19.99') && html.includes('#128'));
  assert.doesNotMatch(html, /#4,000|2026-12-01|Keepa|卖家精灵/);
});

test('catalog previews can display a batch quote and keep the Amazon link inside the overview', () => {
  const [asin] = digestAsins;
  const html = ReactDOMServer.renderToStaticMarkup(React.createElement(CatalogPreview, {
    row: { asin, title: 'Decoration organizer', item_count: 2 },
    observedAt,
    batchQuote: {state: 'historical', price_min_usd: 20, price_max_usd: 24, offer_count: 3, observed_at: observedAt},
  }));
  assert.match(html, /历史新品报价/);
  assert.match(html, /\$20\.00–\$24\.00/);
  assert.match(html, /3 个报价样本/);
  assert.match(html, /每件 \$10\.00–\$12\.00/);
  assert.ok(html.includes(`href="https://www.amazon.com/dp/${asin}"`));
  assert.doesNotMatch(html, /正在查询 Amazon 报价|选入机会/);
});

test('the pricing digest separates verified comparable offers, shipping, reference prices, and missed ASINs', () => {
  const [first, second, third, fourth] = digestAsins;
  const offers = (items, condition = 'New') => ({ lowestPricedOffersInput: { itemCondition: condition, offerType: 'Consumer' }, offers: items });
  const response = (asin, body = {}, statusCode = 200, marketplaceId = US) =>
    ({ request: { asin, marketplaceId }, status: { statusCode }, body: { asin, marketplaceId, ...body } });
  const payload = { responses: [
    response(first, { lowestPricedOffers: [
      offers([{ listingPrice: amount(19.99), shippingOptions: [{ shippingOptionType: 'DEFAULT', price: amount(0) }] },
        { listingPrice: amount(21.99) }, { listingPrice: amount(100, 'CAD') }]),
      offers([{ listingPrice: amount(1) }], 'Used'),
    ], referencePrices: [{ name: 'WasPrice', price: amount(400) }] }),
    response(second, { lowestPricedOffers: [offers([{ listingPrice: amount(9.98) }])] }),
    response(third, {}, 403),
    response(fourth, { lowestPricedOffers: [offers([{ listingPrice: amount(3) }])] }, 200, 'CA'),
  ] };
  const result = digestStudy('pricing', {
    competitive_summary: { ...success(payload, { valid_result_indices: [0, 1] }), status: 'partial', inputs: { asins: digestAsins } },
  });
  const digest = buildOfficialResearchDigest(result);
  assert.match(digest.headline, /2\/4.*\$9\.98–\$21\.99/);
  assert.equal(digest.rows[0].value, '$19.99–$21.99');
  assert.ok(digest.rows[0].details.includes('标准运费 $0.00（部分报价未提供）'));
  assert.ok(digest.rows[0].details.includes('参考价 WasPrice $400.00'));
  assert.equal(digest.rows[2].value, '访问受限');
  assert.equal(digest.rows[3].value, '本次未取得');
  assert.deepEqual(researchEvidenceAsinExcerpt('competitive_summary', payload, first), [payload.responses[0]]);
  assert.deepEqual(researchEvidenceAsinExcerpt('competitive_summary', payload, fourth), []);
});

test('the fee digest matches the ASIN, original scenario and quote identifier in wrapped Amazon results', () => {
  const [asin] = digestAsins;
  const quote = { asin, quote_id: 'quote-a', selling_price: 20, shipping_price: 0, currency: 'USD', fulfillment: 'FBA' };
  const fee = value => ({ CurrencyCode: 'USD', Amount: value });
  const identifier = { IdType: 'ASIN', IdValue: asin, MarketplaceId: US, SellerInputIdentifier: 'quote-a',
    IsAmazonFulfilled: true, PriceToEstimateFees: { ListingPrice: fee(20), Shipping: fee(0) } };
  const wrap = (identity, total, status = 'Success') => ({ FeesEstimateResult: {
    Status: status, FeesEstimateIdentifier: identity,
    FeesEstimate: { TotalFeesEstimate: fee(total), FeeDetailList: [{ FeeType: 'ReferralFee', FinalFee: fee(0) }] },
  } });
  const result = digestStudy('fees', { product_fees: { ...success([
    wrap({ ...identifier, SellerInputIdentifier: 'different' }, 70),
    wrap({ ...identifier, IsAmazonFulfilled: false }, 98),
    wrap(identifier, 4.5),
  ]), inputs: { quotes: [quote] } } });
  const row = buildOfficialResearchDigest(result).rows[0];
  assert.equal(row.value, '估算总费用 $4.50');
  assert.deepEqual(row.details, ['输入售价 $20.00', '输入运费 $0.00', 'FBA', '销售佣金 $0.00']);
});

test('the restriction digest distinguishes approval, checked empty, and unsuccessful requests', () => {
  const [first, second, third] = digestAsins;
  const result = digestStudy('restrictions', {
    ['restrictions_' + first]: { ...success({ restrictions: [{ marketplaceId: US, conditionType: 'new_new',
      reasons: [{ reasonCode: 'APPROVAL_REQUIRED' }] }] }), inputs: { seller_id: 'ACCOUNT1234' } },
    ['restrictions_' + second]: success({ restrictions: [] }),
    ['restrictions_' + third]: { status: 'forbidden', last_attempt: { error_code: 'HTTP_403' } },
  });
  const digest = buildOfficialResearchDigest(result, { asins: [first, second, third] });
  assert.match(digest.headline, /2\/3.*1 个需要审批/);
  assert.deepEqual(digest.rows.map(row => row.value), ['需要审批', '本次响应未列出限制', '访问受限']);
  assert.ok(digest.rows[0].details.includes('卖家 …1234'));
});

test('reference digests distinguish observed product facts and node feedback, including partial results', () => {
  const [first, second] = digestAsins;
  const topic = (content, endpoint, entity, isReturn = false) => ({ topic: content, endpoint, entity_type: entity,
    entity_id: entity === 'asin' ? first : '42', source_evidence_id: endpoint, sentiment: isReturn ? undefined : 'negative' });
  const item = topic('Cover slips', 'item_review_topics', 'asin');
  const wrong = { ...item, topic: 'Wrong source', source_evidence_id: 'mismatched' };
  const node = topic('Damaged on arrival', 'browse_node_return_topics', 'browse_node', true);
  const source = item => ({ status: 'available', entity_type: item.entity_type,
    entity_id: item.entity_id, last_success: { source_evidence_id: item.endpoint } });
  const bundle = { asin: first, review_topics: [wrong, item], return_topics: [node],
    components: { [item.endpoint]: source(item), [node.endpoint]: source(node) } };
  const result = digestStudy('reference_enrichment', {
    ['reference_' + first]: { status: 'partial', checkpoint: bundle },
    ['reference_' + second]: { status: 'not_attempted' },
  }, { references: [{ asin: first, title: 'Storage set', item_count: 6 }] });
  const digest = buildOfficialResearchDigest(result);
  assert.match(digest.headline, /1\/2.*1 个有可核对/);
  assert.equal(digest.rows[0].title, 'Storage set');
  assert.deepEqual(digest.rows[0].details, ['内含 6 件', '差评 · 参考 ASIN：Cover slips', '退货 · 类目节点：Damaged on arrival']);
  assert.equal(digest.rows[1].value, '未查询');
});

test('the directory digest deduplicates multiple pages and respects a saved single-ASIN scope', () => {
  const [first, second, third] = digestAsins;
  const item = (asin, category) => ({ asin, summaries: [{ marketplaceId: US, itemName: asin, browseClassification: { displayName: category } }] });
  const result = digestStudy('catalog_search', {
    catalog_search: success({ items: [item(first, 'Storage Bins'), item(second, 'Storage Bins')] }),
    catalog_search_page_2: success({ items: [item(first, 'Storage Bins'), item(third, 'Bags')] }),
  }, { references: [{ asin: first, item_count: 6 }, { asin: second, item_count: 6 }] });
  const digest = buildOfficialResearchDigest(result);
  assert.match(digest.headline, /3 件目录商品/);
  assert.equal(digest.rows[0].title, 'Storage Bins');
  assert.match(digest.rows[0].details[0], /2 款.*内含 6 件/);
  assert.match(buildOfficialResearchDigest({ ...result, reference_asins: [third] }).headline, /1 件目录商品/);
});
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
