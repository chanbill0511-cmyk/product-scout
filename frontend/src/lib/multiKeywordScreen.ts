import { currentPrice, matchesPrice, type priceBounds } from "@/lib/opportunityPool";
import type { PoolDimensions, PoolReference } from "@/lib/opportunityPoolTypes";
import type { ResultRow } from "@/lib/useDiscoveryJob";

export function keywordList(input: string) {
  const keywords = input.normalize("NFKC").split(/[\n,，;；]+/)
    .map(value => value.trim().replace(/\s+/g, " ")).filter(Boolean);
  const unique = new Map<string, string>();
  for (const keyword of keywords) {
    const key = keyword.toLowerCase();
    if (!unique.has(key)) unique.set(key, keyword);
  }
  return [...unique.values()];
}

export function packageTier(pack?: PoolDimensions) {
  const sides = [pack?.length, pack?.width, pack?.height];
  const weight = pack?.weight_g;
  if (sides.some(side => side == null || !Number.isFinite(side) || side <= 0)
      || weight == null || !Number.isFinite(weight) || weight <= 0) return "unknown";
  const [longest, middle, shortest] = (sides as number[]).sort((a, b) => b - a);
  if (longest > 45.72 || middle > 35.56 || shortest > 20.32 || weight > 9071.85) return "oversize";
  return longest <= 38.1 && middle <= 30.48 && shortest <= 1.91 && weight <= 453.6 ? "standard_small" : "standard_large";
}

export function referencePackage(row?: ResultRow) {
  const raw = row?.dimensions?.find(item => item.marketplaceId === "ATVPDKIKX0DER")?.package;
  if (!raw) return undefined;
  const lengthFactors: Record<string, number> = { inches: 2.54, inch: 2.54, centimeters: 1, centimeter: 1, millimeters: 0.1 };
  const massFactors: Record<string, number> = { pounds: 453.59237, pound: 453.59237, ounces: 28.349523, grams: 1, kilograms: 1000 };
  function measure(entry: NonNullable<typeof raw>["length"], factors: Record<string, number>) {
    const factor = factors[entry?.unit?.toLowerCase() || ""];
    return factor && entry?.value && Number.isFinite(entry.value) && entry.value > 0 ? entry.value * factor : undefined;
  }
  const length = measure(raw.length, lengthFactors), width = measure(raw.width, lengthFactors), height = measure(raw.height, lengthFactors);
  const weight = measure(raw.weight, massFactors);
  if (length == null || width == null || height == null || weight == null) return undefined;
  const tier = packageTier({length, width, height, weight_g:weight});
  const sides = [length, width, height].map(side => side / 2.54);
  const [longest, middle, shortest] = [...sides].sort((a, b) => b - a);
  const volumetric = (tier === "oversize" ? longest * Math.max(2, middle) * Math.max(2, shortest) : longest * middle * shortest) / 139;
  const ratedWeight = tier === "standard_small" ? weight / 453.59237 : Math.max(weight / 453.59237, volumetric);
  return { tier, weight: Math.ceil(ratedWeight * 100) / 100, label: `${sides.map(side => side.toFixed(2)).join(" × ")} in · 参考 ${row?.asin}` };
}

export function priceScreen(item: PoolReference, bounds: ReturnType<typeof priceBounds>, now: number) {
  const price = currentPrice(item.price, now);
  if (!bounds.active) return "included";
  if (price.state !== "observed" || !price.offer_points_usd?.length) return "pending";
  return matchesPrice(price.offer_points_usd, bounds) ? "included" : "excluded";
}

export function discoveryBatches<T extends { keyword: string; catalogId?: string }>(
  keywords: string[], existing: T[], seed?: { keyword: string; catalogId: string },
): (T | { keyword: string; catalogId?: string })[] {
  const key = (word: string) => keywordList(word)[0]?.toLowerCase();
  const previous = new Map(existing.map(batch => [key(batch.keyword), batch]));
  return keywords.map(keyword => {
    const normalized = key(keyword);
    const batch = previous.get(normalized);
    if (seed && normalized === key(seed.keyword) && !batch?.catalogId) {
      return { keyword, catalogId: seed.catalogId };
    }
    return batch || { keyword };
  });
}
