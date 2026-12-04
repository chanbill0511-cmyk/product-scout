import type { PoolGroup, PoolReference, PoolSpec } from "@/lib/opportunityPoolTypes";

export type PoolFilters = {
  min: string; max: string; repeat: boolean;
  category?: string; productType?: string; style?: string; brand?: string; material?: string; feature?: string; packageCount?: string;
  maxLength?: string; maxWidth?: string; maxHeight?: string; maxWeight?: string; maxPackageLength?: string; maxPackageWidth?: string; maxPackageHeight?: string;
  maxPackageWeight?: string; sampleCount?: string; pricedCount?: string; confirmedFamily?: boolean;
  quoteState?: string; priceUnit?: string; comparableOnly?: boolean; hideUnknown?: boolean;
  demandScope?: string; demandMetric?: string; demandMin?: string; demandPeriods?: string; recentDemand?: boolean;
  reviewTopic?: string; reviewSentiment?: string; recurringTopic?: boolean; returnTopic?: string; maxFee?: string; listingStatus?: string;
};
export const emptyPoolFilters: PoolFilters = { min: "", max: "", repeat: false };

export type PoolPrice = {
  state: "unqueried" | "observed" | "historical" | "no_price" | "unavailable";
  offer_points_usd?: number[];
  price_min_usd?: number | null;
  price_max_usd?: number | null;
  offer_count?: number;
  observed_at?: string;
  expires_at?: string;
  source_evidence_id?: string;
  pricing_job_id?: string;
  error_code?: string;
};

export function priceBounds(filters: PoolFilters) {
  const min = filters.min === "" ? null : Number(filters.min);
  const max = filters.max === "" ? null : Number(filters.max);
  const valid = [min, max].every(value => value === null || (Number.isFinite(value) && value >= 0 && value <= 1e7))
    && (min === null || max === null || min <= max);
  return { min, max, valid, active: min !== null || max !== null };
}

export function currentPrice(price: PoolPrice, time: number): PoolPrice {
  if (price.state === "observed" && !(Date.parse(price.expires_at || "") > time)) {
    return { ...price, state: "historical" };
  }
  return price;
}

export function matchesPrice(points: number[], { min, max }: ReturnType<typeof priceBounds>) {
  return points.some(point => (min === null || point >= min) && (max === null || point <= max));
}

export function filterPool<T extends { references: { price: PoolPrice }[] }>(groups: T[], filters: PoolFilters, time: number) {
  const bounds = priceBounds(filters);
  const summary = { matching: 0, pending: 0, excluded: 0 };
  const visible = groups.flatMap(group => {
    const references = group.references.filter(item => {
      const price = currentPrice(item.price, time);
      if (price.state !== "observed" || !price.offer_points_usd?.length) {
        summary.pending += 1;
        return true;
      }
      const found = matchesPrice(price.offer_points_usd, bounds);
      if (found) summary.matching += 1;
      else summary.excluded += 1;
      return !bounds.active || found;
    });
    return references.length ? [{ ...group, references: references as T["references"] }] : [];
  });
  return { groups: visible, summary };
}

export function priceSpecKey(spec: PoolSpec) {
  const { package_quantity: count, item_dimensions_cm: { length, width, height } } = spec;
  return count && length && width && height ? [count, length, width, height].join(":") : null;
}

export function representativeReferences(group: PoolGroup, limit: number) {
  const families = new Set<string>();
  return group.references.filter(item => !item.is_parent)
    .sort((a, b) => Number(!!priceSpecKey(b.spec)) - Number(!!priceSpecKey(a.spec)))
    .filter(item => {
      if (families.has(item.family_key)) return false;
      families.add(item.family_key);
      return true;
    }).slice(0, limit);
}

export function comparableQuotes(groups: PoolGroup[], time: number) {
  const bySpec = new Map<string, { group: PoolGroup; reference: PoolReference }[]>();
  for (const group of groups) {
    for (const reference of group.references) {
      const key = priceSpecKey(reference.spec);
      const price = currentPrice(reference.price, time);
      if (!key || reference.is_parent || price.state !== "observed" || !price.offer_points_usd?.length) continue;
      const rows = bySpec.get(key) || [];
      if (rows.some(row => row.reference.family_key === reference.family_key)) continue;
      rows.push({ group, reference });
      bySpec.set(key, rows);
    }
  }
  return [...bySpec.values()].filter(rows => new Set(rows.map(row => row.group.id)).size > 1);
}
