import { officialEntityLabel } from "@/lib/officialTopicGroups";

const US = "ATVPDKIKX0DER";
const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const measure = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2, useGrouping: false });
type RecordValue = Record<string, any>;
export type DigestRow = { key: string; title: string; asin?: string; value: string; details: string[]; evidence: string };
export type ResearchDigest = { headline: string; scope?: string; next: string; rows: DigestRow[] };

const list = (value: unknown): RecordValue[] => Array.isArray(value)
  ? value.filter(item => item && typeof item === "object" && !Array.isArray(item)) : [];
const string = (value: unknown) => typeof value === "string" ? value.trim() : "";
const asinOf = (value: unknown) => /^[A-Z0-9]{10}$/i.test(string(value)) ? string(value).toUpperCase() : "";
const asinList = (value: unknown) => Array.isArray(value) ? [...new Set(value.map(asinOf).filter(Boolean))] : [];
const hasResult = (component?: RecordValue) => ["available", "partial", "empty"].includes(component?.status);
const values = (input: unknown[]): string[] => input.map(string).filter(Boolean);
const timeLabel = (value: unknown) => typeof value === "string" && Number.isFinite(Date.parse(value))
  ? `${value.slice(0, 16).replace("T", " ")} UTC` : "";

function money(value: any, currency = "USD", allowZero = false): number | null {
  const amount = value?.amount ?? value?.Amount;
  const unit = value?.currencyCode ?? value?.CurrencyCode;
  return unit === currency && typeof amount === "number" && Number.isFinite(amount)
    && (allowZero ? amount >= 0 : amount > 0) ? amount : null;
}

function range(numbers: number[]) {
  const low = usd.format(Math.min(...numbers));
  const high = usd.format(Math.max(...numbers));
  return low === high ? low : `${low}–${high}`;
}

function validIndices(component: RecordValue) {
  const indices = component.last_success?.valid_result_indices ?? component.valid_result_indices;
  return Array.isArray(indices) ? new Set(indices) : null;
}

function statusText(component?: RecordValue, status?: number): string {
  const code = component?.last_attempt?.error_code;
  if (component?.status === "not_attempted") return "未查询";
  if (status === 403 || code === "HTTP_403" || component?.status === "forbidden") return "访问受限";
  if (status === 429 || code === "HTTP_429" || component?.status === "rate_limited") return "请求受限";
  if (code === "SELLER_ID_REQUIRED") return "待配置卖家 ID";
  if (component?.status === "blocked") return "查询被阻止";
  if (status === 404) return "Amazon 未返回该商品";
  return "本次未取得";
}

function marketScope(result: RecordValue) {
  return result.scope?.marketplace === "US" ? "Amazon 美国站" : "";
}

function pricingAsin(row: RecordValue) {
  const request = asinOf(row.request?.asin);
  const response = asinOf(row.body?.asin);
  const market = row.body?.marketplaceId || row.request?.marketplaceId;
  return (request && response && request !== response) || market !== US
    || (row.request?.marketplaceId && row.request.marketplaceId !== US) ? "" : response || request;
}

export function researchEvidenceAsinExcerpt(key: string, payload: any, asin?: string): RecordValue[] {
  if (!asin) return [];
  if (key === "competitive_summary") return list(payload?.responses).filter(row => pricingAsin(row) === asin);
  if (key === "product_fees") return list(Array.isArray(payload) ? payload : payload?.feesEstimate).filter(row => {
    const estimate = row.FeesEstimateResult ?? row;
    const identity = estimate.FeesEstimateIdentifier ?? estimate.feesEstimateIdentifier;
    return identity?.IdType === "ASIN" && identity.MarketplaceId === US && asinOf(identity.IdValue) === asin;
  });
  return [];
}

function buildPricing(result: RecordValue, component: RecordValue, requested: RecordValue): ResearchDigest {
  const evidence = "competitive_summary";
  const accepted = component.last_success?.payload?.responses;
  const attempts = list(component.last_response?.payload?.responses ?? accepted);
  const exactScope = asinList(result.reference_asins);
  const asins = exactScope.length ? exactScope : asinList(component.inputs?.asins ?? requested.asins);
  const ids = asins.length ? asins : [...new Set(attempts.map(pricingAsin).filter(Boolean))];
  const matched = new Map<string, RecordValue>();
  if (hasResult(component) && Array.isArray(accepted)) {
    const verified = validIndices(component);
    accepted.forEach((item, index) => {
      if (!item || (verified && !verified.has(index)) || item.status?.statusCode !== 200) return;
      const asin = pricingAsin(item);
      if (asin && !matched.has(asin)) matched.set(asin, item.body || {});
    });
  }
  const samples: number[] = [];
  let coverage = 0;
  const rows = ids.map(asin => {
    const body = matched.get(asin);
    const prices: number[] = [];
    const shipping: number[] = [];
    let missingShipping = 0;
    for (const group of list(body?.lowestPricedOffers)) {
      if (group.lowestPricedOffersInput?.itemCondition !== "New" || group.lowestPricedOffersInput?.offerType !== "Consumer") continue;
      for (const offer of list(group.offers)) {
        if (offer.condition && offer.condition !== "New") continue;
        const price = money(offer.listingPrice ?? offer.ListingPrice);
        if (price === null) continue;
        prices.push(price);
        const options = list(offer.shippingOptions).filter(entry => entry.shippingOptionType === "DEFAULT");
        const amount = money(options.length === 1 ? options[0].price
          : !offer.shippingOptions?.length ? offer.shippingPrice ?? offer.shipping ?? offer.Shipping : null, "USD", true);
        if (amount === null) missingShipping++;
        else shipping.push(amount);
      }
    }
    const reference = list(body?.referencePrices).flatMap(item => {
      const price = money(item.price ?? item.listingPrice, "USD");
      return price === null ? [] : [`${string(item.name) || "参考价格"} ${usd.format(price)}`];
    });
    const failure = attempts.find(item => pricingAsin(item) === asin && item.status?.statusCode !== 200)?.status?.statusCode;
    if (prices.length) {
      coverage++;
      samples.push(...prices);
    }
    return {
      key: asin, title: asin, asin, evidence,
      value: prices.length ? range(prices) : body ? "响应无符合口径的新品报价" : statusText(component, failure),
      details: values([
        prices.length ? `${prices.length} 个报价样本` : "",
        prices.length ? `标准运费 ${shipping.length ? range(shipping) : "未提供"}${shipping.length && missingShipping ? "（部分报价未提供）" : ""}` : "",
        reference.length ? `参考价 ${[...new Set(reference)].slice(0, 3).join("、")}` : "",
      ]),
    };
  });
  return {
    headline: coverage ? `${coverage}/${ids.length} 个 ASIN 有可用报价 · 样本区间 ${range(samples)}`
      : ids.length ? `本次核对 ${ids.length} 个 ASIN，暂无符合口径的新品报价` : "暂无可核对的报价记录",
    scope: values([marketScope(result), "新品消费者报价 · 商品价未含运费", timeLabel(component.last_success?.observed_at)]).join(" · "),
    next: coverage ? "先核对规格和套装件数，再比较整套报价及折合单件价。" : "先查看各 ASIN 的响应状态，再针对缺失项补查。",
    rows,
  };
}

const feeNames: Record<string, string> = { ReferralFee: "销售佣金", FBAFees: "FBA 费用", FBAFee: "FBA 费用",
  FulfillmentFee: "配送费用", VariableClosingFee: "可变成交费", ClosingFee: "成交费" };

function buildFees(result: RecordValue, component: RecordValue, requested: RecordValue): ResearchDigest {
  const payload = component.last_success?.payload;
  const received = Array.isArray(payload) ? payload : payload?.feesEstimate;
  const verified = validIndices(component);
  const estimates = Array.isArray(received) && hasResult(component) ? received.flatMap((item, index) => {
    const estimate = item?.FeesEstimateResult ?? item;
    return estimate && (!verified || verified.has(index)) && (estimate.Status ?? estimate.status) === "Success" ? [estimate] : [];
  }) : [];
  let coverage = 0;
  const rows = list(component.inputs?.quotes ?? requested.quotes).flatMap(quote => {
    const asin = asinOf(quote.asin);
    const quoteId = string(quote.quote_id);
    if (!asin || !quoteId) return [];
    const matching = estimates.filter(item => {
      const identifier = item.FeesEstimateIdentifier ?? item.feesEstimateIdentifier;
      const inputs = identifier?.PriceToEstimateFees;
      return identifier?.IdType === "ASIN" && asinOf(identifier.IdValue) === asin
        && identifier.SellerInputIdentifier === quoteId && identifier.MarketplaceId === US
        && (identifier.IsAmazonFulfilled == null || identifier.IsAmazonFulfilled === (quote.fulfillment === "FBA"))
        && (inputs?.ListingPrice == null || money(inputs.ListingPrice) === quote.selling_price)
        && (inputs?.Shipping == null || money(inputs.Shipping, "USD", true) === quote.shipping_price);
    });
    const estimate = matching.length === 1 ? matching[0].FeesEstimate ?? matching[0].feesEstimate : null;
    const amount = money(estimate?.TotalFeesEstimate, "USD", true);
    if (amount !== null) coverage++;
    const details = list(estimate?.FeeDetailList).flatMap(item => {
      const charge = money(item.FinalFee ?? item.FeeAmount, "USD", true);
      return charge === null ? [] : [{ label: feeNames[item.FeeType] || string(item.FeeType) || "费用项", charge }];
    }).sort((a, b) => b.charge - a.charge).slice(0, 3);
    const sale = money({ amount: quote.selling_price, currencyCode: quote.currency });
    const freight = money({ amount: quote.shipping_price, currencyCode: quote.currency }, "USD", true);
    return [{
      key: quoteId, title: asin, asin, evidence: "product_fees",
      value: amount === null ? hasResult(component) ? "该情景未取得可核对估算" : statusText(component) : `估算总费用 ${usd.format(amount)}`,
      details: values([sale !== null ? `输入售价 ${usd.format(sale)}` : "", freight !== null ? `输入运费 ${usd.format(freight)}` : "",
        string(quote.fulfillment), ...details.map(item => `${item.label} ${usd.format(item.charge)}`)]),
    }];
  });
  return { headline: coverage ? `取得 ${coverage}/${rows.length} 个报价情景的费用估算` : "暂无可核对的费用估算",
    scope: values([marketScope(result), timeLabel(component.last_success?.observed_at)]).join(" · "),
    next: "按实际售价、运费和履约方式核对费用情景，确认后再用于利润试算。", rows };
}

function buildRestrictions(result: RecordValue, requested: RecordValue): ResearchDigest {
  const components = result.components || {};
  const blocked = components.listings_restrictions;
  const keys = Object.keys(components).filter(key => key.startsWith("restrictions_"));
  const asins = asinList(requested.asins);
  const ids = asins.length ? asins : keys.map(key => asinOf(key.slice("restrictions_".length))).filter(Boolean);
  let approvedRequired = 0, listed = 0, checked = 0;
  const rows = ids.map(asin => {
    const key = `restrictions_${asin}`;
    const component = components[key] || blocked;
    const seller = string(component?.inputs?.seller_id);
    const data = component?.last_success?.payload?.restrictions;
    const entries = list(data).filter(item => (!item.marketplaceId || item.marketplaceId === US)
      && (!item.conditionType || item.conditionType === "new_new"));
    const reasons = entries.flatMap(item => list(item.reasons));
    const codes = [...new Set(reasons.map(item => string(item.reasonCode ?? item.code)).filter(Boolean))];
    const evidence = components[key] ? key : "listings_restrictions";
    const scope = values([marketScope(result), seller ? `卖家 …${seller.slice(-4)}` : "", "新品", timeLabel(component?.last_success?.observed_at)]);
    if (!hasResult(component) || !Array.isArray(data) || (data.length && !entries.length)) {
      return { key, title: asin, asin, value: hasResult(component) ? "未取得美国站新品限制状态" : statusText(component), details: scope, evidence };
    }
    checked++;
    if (entries.length) listed++;
    if (codes.includes("APPROVAL_REQUIRED")) approvedRequired++;
    return { key, title: asin, asin, evidence, details: [...scope, ...codes.filter(code => code !== "APPROVAL_REQUIRED").slice(0, 2)],
      value: codes.includes("APPROVAL_REQUIRED") ? "需要审批" : entries.length ? `本次列出 ${entries.length} 项限制` : "本次响应未列出限制" };
  });
  const headline = checked ? `取得 ${checked}/${rows.length} 个 ASIN 的响应 · ${approvedRequired} 个需要审批${listed > approvedRequired ? ` · ${listed - approvedRequired} 个列有其他限制` : ""}`
    : "暂无可核对的上架限制响应";
  return { headline, scope: marketScope(result), next: "以当前卖家、美国站和新品条件逐项核对，再确认目标商品的上架与合规要求。", rows };
}

function specDetails(reference?: RecordValue) {
  if (!reference) return [];
  const dimensions = list(reference.dimensions).find(item => item.marketplaceId === US)?.item;
  const metrics = values(["length", "width", "height"].map(key => {
    const value = dimensions?.[key]?.value;
    const unit = string(dimensions?.[key]?.unit);
    const abbreviation: Record<string, string> = { inches: "in", centimeters: "cm" };
    return typeof value === "number" && Number.isFinite(value) && value > 0 && unit
      ? `${value < 0.005 ? "<0.01" : measure.format(value)} ${abbreviation[unit] || unit}` : "";
  }));
  return values([Number.isSafeInteger(reference.item_count) && reference.item_count > 0 ? `内含 ${reference.item_count} 件` : "",
    Number.isSafeInteger(reference.package_quantity) && reference.package_quantity > 0 ? `${reference.package_quantity} 包` : "",
    metrics.length === 3 ? `长宽高 ${metrics.join(" × ")}` : ""]);
}

function buildReferences(result: RecordValue, requested: RecordValue): ResearchDigest {
  const components = result.components || {};
  const ids = asinList(requested.asins);
  const keys = ids.length ? ids.map(asin => `reference_${asin}`) : Object.keys(components).filter(key => key.startsWith("reference_"));
  const references = new Map(list(result.references).map(item => [asinOf(item.asin), item]));
  let available = 0;
  let withTopics = 0;
  const rows = keys.map(evidence => {
    const asin = asinOf(evidence.slice("reference_".length));
    const component = components[evidence];
    const sourceBundle = component?.last_success?.payload || component?.checkpoint;
    const bundle = sourceBundle?.asin && asinOf(sourceBundle.asin) !== asin ? null : sourceBundle;
    const refs = references.get(asin);
    const specs = specDetails(refs);
    const groups = [["好评", "review_topics", "positive"], ["差评", "review_topics", "negative"], ["退货", "return_topics", ""]] as const;
    const topics = groups.flatMap(([label, name, sentiment]) => {
      const topic = list(bundle?.[name]).find(item => {
        const source = bundle?.components?.[item.endpoint];
        return string(item.topic) && (!sentiment || item.sentiment === sentiment) && hasResult(source)
          && source?.entity_id === item.entity_id && source?.entity_type === item.entity_type
          && (item.entity_type !== "asin" || asinOf(item.entity_id) === asin)
          && string(item.source_evidence_id) && source.last_success?.source_evidence_id === item.source_evidence_id
          && (!item.payload_hash || source.last_success.payload_hash === item.payload_hash);
      });
      return topic ? [`${label} · ${officialEntityLabel(topic.entity_type)}：${string(topic.topic)}`] : [];
    });
    const catalog = bundle?.components?.catalog;
    const obtained = hasResult(component) || hasResult(catalog) || topics.length > 0;
    if (obtained) available++;
    if (topics.length) withTopics++;
    return { key: evidence, title: string(refs?.title) || asin, asin, evidence,
      value: obtained ? topics.length ? `有规格或主题线索 · ${topics.length} 类主题摘录` : "已取得部分资料 · 暂无可核对主题" : statusText(component),
      details: [...specs, ...topics],
    };
  });
  return { headline: available ? `${available}/${rows.length} 个 ASIN 取得资料 · ${withTopics} 个有可核对的评价或退货主题` : "暂无可核对的参考商品资料",
    scope: marketScope(result), next: "把商品级的规格与问题用于竞品对照，把类目级主题作为进一步验样的线索。", rows };
}

function buildCatalog(result: RecordValue, components: RecordValue): ResearchDigest {
  const primary = components.catalog_search;
  const pages = Object.entries(components).filter(([key, component]) => /^catalog_search(?:_page_\d+)?$/.test(key)
    && hasResult(component) && Array.isArray(component.last_success?.payload?.items));
  const scope = values([marketScope(result), string(primary?.inputs?.keyword), timeLabel(result.observed_at ?? primary?.last_success?.observed_at)]).join(" · ");
  if (!pages.length) return { headline: statusText(primary), scope,
    next: "展开接口明细核对查询状态，再决定是否补查目录。", rows: [] };
  const referenceByAsin = new Map(list(result.references).map(item => [asinOf(item.asin), item]));
  const allowed = new Set(asinList(result.reference_asins));
  const groups = new Map<string, RecordValue[]>();
  const seen = new Set<string>();
  for (const [evidence, page] of pages) for (const item of list(page.last_success.payload.items)) {
    const asin = asinOf(item.asin);
    if (!asin || seen.has(asin) || (allowed.size && !allowed.has(asin))) continue;
    seen.add(asin);
    const summary = list(item.summaries).find(entry => entry.marketplaceId === US);
    const ref = referenceByAsin.get(asin);
    const category = string(ref?.catalog_classification?.displayName ?? summary?.browseClassification?.displayName)
      || string(list(ref?.browse_nodes).find(group => group.marketplaceId === US)?.classifications?.[0]?.displayName) || "目录类目未提供";
    const members = groups.get(category) || [];
    members.push({ ...ref, asin, title: ref?.title ?? summary?.itemName, evidence });
    groups.set(category, members);
  }
  const rows = [...groups.entries()].sort((a, b) => b[1].length - a[1].length).slice(0, 3).map(([title, members]) => {
    const examples = members.slice(0, 2);
    const sizes = new Map<number, number>();
    for (const item of members) {
      if (Number.isSafeInteger(item.item_count) && item.item_count > 0) sizes.set(item.item_count, (sizes.get(item.item_count) || 0) + 1);
    }
    const common = [...sizes].sort((a, b) => b[1] - a[1]).find(([, count]) => count >= 2);
    const evidence = members.every(item => item.evidence === members[0].evidence) ? members[0].evidence : "";
    return { key: title, title, value: `${members.length} 件目录商品`, evidence,
      details: values([common ? `${common[1]} 款目录商品标注内含 ${common[0]} 件` : "",
        ...examples.map(item => values([item.title || item.asin, item.title ? item.asin : "", ...specDetails(item)]).join(" · "))]),
    };
  });
  return {
    headline: seen.size ? `本批取得 ${seen.size} 件目录商品${groups.size > 3 ? `，列出商品数最多的 3 个类目组` : ""}` : "本批目录未返回商品",
    scope, next: seen.size ? "先在同类目内核对规格、套装件数和变体，再选择相近的参考商品。" : "调整关键词，或按已知 ASIN 核对目录。", rows,
  };
}

export function buildOfficialResearchDigest(result: RecordValue, requested: RecordValue = {}): ResearchDigest | null {
  const components = result?.components || {};
  switch (result?.operation) {
    case "pricing": return buildPricing(result, components.competitive_summary || {}, requested);
    case "fees": return buildFees(result, components.product_fees || {}, requested);
    case "restrictions": return buildRestrictions(result, requested);
    case "reference_enrichment": return buildReferences(result, requested);
    case "catalog_search": return buildCatalog(result, components);
    default: return null;
  }
}
