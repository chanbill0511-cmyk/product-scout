const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');

const source = fs.readFileSync(path.join(__dirname, '../src/lib/productImageUrl.ts'), 'utf8');
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const helper = { exports: {} };
new Function('exports', compiled)(helper.exports);
const { productImageUrl, candidateImage } = helper.exports;

const amazon = 'https://m.media-amazon.com/images/I/example.jpg';
const supplier = 'https://cbu01.alicdn.com/img/example.jpg';

test('product images only use the approved source and the existing authenticated 1688 proxy', () => {
  assert.deepEqual(productImageUrl(amazon, 'amazon'), { src: amazon, original: amazon });
  const resolved = productImageUrl('//cbu01.alicdn.com/img/example.jpg', '1688');
  assert.equal(resolved.original, supplier);
  assert.equal(new URL(resolved.src, 'https://productscout.invalid').searchParams.get('url'), supplier);
  assert.deepEqual(productImageUrl(resolved.src, '1688'), resolved);
  for (const unsafe of [supplier, 'javascript:void(0)', 'https://unrecognized.example/image.jpg', 'https://m.media-amazon.com@unrecognized.example/image.jpg']) {
    assert.equal(productImageUrl(unsafe, 'amazon'), null);
  }
});

test('candidate image selection follows the current ASIN and separates the archived 1688 source', () => {
  const reference = { asin: 'B000000001', marketplace: 'US', source_type: 'OBSERVED', main_image_url: amazon };
  const base = { asin: reference.asin, target_market: 'US', opportunity_origin: { primary_reference_snapshot: reference } };
  assert.deepEqual(candidateImage(base), { source: 'amazon', url: amazon });
  assert.equal(candidateImage({ ...base, asin: 'B000000002' }).url, null);
  assert.deepEqual(candidateImage({ ...base, source: { kind: 'CAPTURE', image_url: supplier } }), { source: '1688', url: supplier, fallbackAmazon: amazon });
  assert.equal(candidateImage({ ...base, asin: 'B000000002', source: { kind: 'CAPTURE', image_url: supplier } }).fallbackAmazon, null);
  assert.deepEqual(candidateImage({ ...base, source: { kind: 'OFFER_URL', image_url: supplier } }), { source: 'amazon', url: amazon });
});
