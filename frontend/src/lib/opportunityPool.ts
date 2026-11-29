export type PoolFilters = { min: string; max: string; repeat: boolean };
export const emptyPoolFilters: PoolFilters = { min: "", max: "", repeat: false };

export type PoolPrice = {
  state: "unqueried" | "observed" | "historical" | "no_price" | "unavailable";
  offer_points_usd?: number[];
  observed_at?: string;
  expires_at?: string;
  source_evidence_id?: string;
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
