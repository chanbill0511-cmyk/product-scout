type Summary = { lines: string[]; warnings: string[]; unidentified: number; sellers?: string[] };

export function formatOfficialMoney(value: unknown): string | null {
  if (typeof value === "number" && Number.isFinite(value)) return `币种未知 ${value}`;
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const record = value as Record<string, unknown>;
  const amount = record.Amount ?? record.amount;
  const currency = record.CurrencyCode ?? record.currencyCode ?? record.currency;
  if (typeof amount !== "number" || !Number.isFinite(amount)) return null;
  return `${typeof currency === "string" && currency ? currency : "币种未知"} ${amount}`;
}

function priceFrom(value: any): string | null {
  return formatOfficialMoney(value?.listingPrice ?? value?.ListingPrice ?? value?.price?.listingPrice ?? value?.price ?? value);
}

function hasShippingOptions(value: any): boolean {
  return Array.isArray(value?.shippingOptions) && value.shippingOptions.length > 0;
}

function shippingLines(asin: string, label: string, offer: any): string[] {
  if (Array.isArray(offer?.shippingOptions)) {
    return offer.shippingOptions.flatMap((option: any) => {
      const price = formatOfficialMoney(option?.price);
      return price ? [`${asin} · ${label}运费 ${option?.shippingOptionType || "配送选项"} ${price}`] : [];
    });
  }
  const legacy = formatOfficialMoney(offer?.shippingPrice ?? offer?.shipping ?? offer?.Shipping);
  return legacy ? [`${asin} · ${label}运费 ${legacy}`] : [];
}

/** Summarize known price fields while preserving the full raw response for inspection. */
export function formatOfficialPricingSummary(payload: any, targetAsin?: string): Summary {
  const lines: string[] = [];
  const warnings: string[] = [];
  let unidentified = 0;
  for (const response of payload?.responses || []) {
    const body = response?.body || {};
    const asin = body.asin || response?.request?.asin || "";
    if (targetAsin && !asin) { unidentified++; continue; }
    if (targetAsin && asin !== targetAsin) continue;
    const labelAsin = asin || "ASIN 未提供";

    const featured = Array.isArray(body.featuredBuyingOptions) ? body.featuredBuyingOptions : [];
    for (const option of featured) {
      const segments = Array.isArray(option?.segmentedFeaturedOffers) ? option.segmentedFeaturedOffers : [];
      for (const segment of segments) {
        const price = priceFrom(segment);
        if (price) lines.push(`${labelAsin} · 精选报价 ${price}`);
        const shipping = shippingLines(labelAsin, "精选报价", segment);
        lines.push(...shipping);
        if (hasShippingOptions(segment) && shipping.length === 0) warnings.push(`${labelAsin} · 精选报价配送选项金额结构未识别；运费未推断，请核对原件。`);
        if (!hasShippingOptions(segment) && segment?.shippingPrice == null && segment?.shipping == null && segment?.Shipping == null) warnings.push(`${labelAsin} · 精选报价运费未提供，保持未知。`);
      }
      if (!segments.length) {
        const price = priceFrom(option);
        if (price) lines.push(`${labelAsin} · 精选报价 ${price}`);
        const shipping = shippingLines(labelAsin, "精选报价", option);
        lines.push(...shipping);
        if (hasShippingOptions(option) && shipping.length === 0) warnings.push(`${labelAsin} · 精选报价配送选项金额结构未识别；运费未推断，请核对原件。`);
        if (!hasShippingOptions(option) && option?.shippingPrice == null && option?.shipping == null && option?.Shipping == null) warnings.push(`${labelAsin} · 精选报价运费未提供，保持未知。`);
      }
    }

    const lowest = Array.isArray(body.lowestPricedOffers) ? body.lowestPricedOffers : [];
    for (const option of lowest) {
      const offers = Array.isArray(option?.offers) ? option.offers : [];
      for (const offer of offers) {
        const price = priceFrom(offer);
        if (price) lines.push(`${labelAsin} · 最低报价 ${price}`);
        const shipping = shippingLines(labelAsin, "最低报价", offer);
        lines.push(...shipping);
        if (hasShippingOptions(offer) && shipping.length === 0) warnings.push(`${labelAsin} · 最低报价配送选项金额结构未识别；运费未推断，请核对原件。`);
        if (!hasShippingOptions(offer) && offer?.shippingPrice == null && offer?.shipping == null && offer?.Shipping == null) warnings.push(`${labelAsin} · 最低报价运费未提供，保持未知。`);
      }
      if (!offers.length) {
        const price = priceFrom(option);
        if (price) lines.push(`${labelAsin} · 最低报价 ${price}`);
        const shipping = shippingLines(labelAsin, "最低报价", option);
        lines.push(...shipping);
        if (hasShippingOptions(option) && shipping.length === 0) warnings.push(`${labelAsin} · 最低报价配送选项金额结构未识别；运费未推断，请核对原件。`);
        if (!hasShippingOptions(option) && option?.shippingPrice == null && option?.shipping == null && option?.Shipping == null) warnings.push(`${labelAsin} · 最低报价运费未提供，保持未知。`);
      }
    }

    for (const reference of Array.isArray(body.referencePrices) ? body.referencePrices : []) {
      const price = formatOfficialMoney(reference?.price ?? reference?.listingPrice ?? reference);
      if (price) lines.push(`${labelAsin} · ${reference?.name || "参考价格"} ${price}`);
    }

  }
  return { lines, warnings, unidentified };
}

/** Scope fee estimates to the ASIN identified by the original estimate envelope. */
export function formatOfficialFeeSummary(payload: any, targetAsin: string): Summary {
  const lines: string[] = [];
  const sellers = new Set<string>();
  let unidentified = 0;
  const items = Array.isArray(payload) ? payload : Array.isArray(payload?.feesEstimate) ? payload.feesEstimate : [];
  for (const item of items) {
    const estimate = item?.FeesEstimate ?? item?.feesEstimate ?? item;
    const identifier = item?.FeesEstimateIdentifier ?? item?.feesEstimateIdentifier ?? {};
    const idType = identifier.IdType ?? identifier.idType;
    const asin = idType && idType !== "ASIN" ? "" : identifier.IdValue ?? identifier.idValue ?? item?.asin ?? item?.ASIN ?? "";
    if (!asin) { unidentified++; continue; }
    if (asin !== targetAsin) continue;
    const sellerId = identifier.SellerId ?? identifier.sellerId;
    if (typeof sellerId === "string" && sellerId.trim()) sellers.add(sellerId.trim());
    const total = formatOfficialMoney(estimate?.TotalFeesEstimate ?? estimate?.totalFeesEstimate);
    if (total) lines.push(`${asin} · 预计总费用 ${total}`);
    for (const fee of estimate?.FeeDetailList ?? estimate?.feeDetailList ?? []) {
      const amount = formatOfficialMoney(fee?.FinalFee ?? fee?.FeeAmount ?? fee?.finalFee ?? fee?.feeAmount);
      if (amount) lines.push(`${asin} · ${fee?.FeeType ?? fee?.feeType ?? "费用明细"} ${amount}`);
    }
  }
  return { lines, warnings: [], unidentified, sellers: [...sellers] };
}
