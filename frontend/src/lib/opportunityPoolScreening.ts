import { currentPrice, matchesPrice, priceBounds, priceSpecKey } from "./opportunityPool";
import type { PoolFilters } from "./opportunityPool";
import type { PoolDemand, PoolGroup } from "./opportunityPoolTypes";

type State = "match" | "pending" | "excluded";
const compare = <T>(value: T | null | undefined, rule: (value: T) => boolean): State =>
  value === null || value === undefined || value === "" ? "pending" : rule(value) ? "match" : "excluded";
const known = (filter: string | undefined, value: string | null | undefined): State =>
  filter ? compare(value, actual => actual.toLowerCase() === filter.toLowerCase()) : "match";
const maximum = (filter: string | undefined, value: number | undefined): State =>
  filter ? compare(value, actual => actual <= Number(filter)) : "match";
export const advancedNumbers = [
  "packageCount", "maxLength", "maxWidth", "maxHeight", "maxWeight", "maxPackageLength", "maxPackageWidth", "maxPackageHeight", "maxPackageWeight",
  "sampleCount", "pricedCount", "demandMin", "demandPeriods", "maxFee",
] as const;

export function validScreeningFilters(filters: PoolFilters) {
  return advancedNumbers.every(key => !filters[key] || (
    Number.isFinite(Number(filters[key])) && Number(filters[key]) >= 0 && Number(filters[key]) <= 1e12
    && (!["packageCount", "sampleCount", "pricedCount", "demandPeriods"].includes(key) || Number.isInteger(Number(filters[key])))
    && (key !== "demandMin" || filters.demandMetric !== "CONVERSION_RATE" || Number(filters[key]) <= 100)
  ));
}

function demandStatus(observations: PoolDemand[], filters: PoolFilters, time: number): State {
  if (!(filters.recentDemand || filters.demandMin || filters.demandPeriods)) return "match";
  const target = filters.demandMetric || "SEARCH_VOLUME";
  const eligible = observations.filter(item => item.metric === target && (
    !filters.recentDemand || (item.state !== "historical" && time - Date.parse(item.data_cutoff) <= 30 * 86400_000)
  ));
  if (!eligible.length) return "pending";
  const min = Number(filters.demandMin || 0) / (target === "CONVERSION_RATE" ? 100 : 1);
  return eligible.some(item => item.value >= min && item.consecutive_periods >= Number(filters.demandPeriods || 1))
    ? "match" : "excluded";
}

function specialStatus(group: PoolGroup, filters: PoolFilters, overall: PoolDemand[], time: number): State[] {
  const topic = (filters.reviewTopic || "").trim().toLowerCase();
  const returns = (filters.returnTopic || "").trim().toLowerCase();
  const feedback = group.feedback;
  const state = [demandStatus(filters.demandScope === "keyword" ? overall : group.demand, filters, time)];
  if (topic || filters.recurringTopic || filters.reviewSentiment) {
    const sentiment = filters.recurringTopic ? "negative" : filters.reviewSentiment;
    const matched = feedback.review_topics.some(row => (!sentiment || row.sentiment === sentiment)
      && row.topic.toLowerCase().includes(topic)
      && row.samples.filter(item => (!filters.recurringTopic || item.confirmed_family)
        && time - Date.parse(item.observed_at) < 7 * 86400_000).length >= (filters.recurringTopic ? 2 : 1));
    state.push(matched ? "match" : "pending");
  }
  if (returns) {
    state.push(feedback.return_topics.some(row => row.topic.toLowerCase().includes(returns)
      && time - Date.parse(row.observed_at) < 7 * 86400_000) ? "match" : "pending");
  }
  return state;
}

export function screenPool(groups: PoolGroup[], filters: PoolFilters, time: number, overall: PoolDemand[]) {
  const bounds = priceBounds(filters);
  const summary = { matching: 0, pending: 0, excluded: 0 };
  const pricingActive = bounds.active || !!filters.quoteState;
  const evaluatedGroups = groups.map(group => {
    const groupChecks = specialStatus(group, filters, overall, time);
    const evaluated = group.references.map(item => {
      const spec = item.spec;
      const box = spec.package_dimensions_cm || {};
      const price = currentPrice(item.price, time);
      const freshQuote = price.state === "observed" && !!price.offer_points_usd?.length;
      const freshFee = item.fee?.state === "observed" && Date.parse(item.fee.expires_at || "") > time;
      const listing = item.restriction;
      const listingFresh = Date.parse(listing?.expires_at || "") > time;
      const checks = [known(filters.category, spec.classification_id), known(filters.productType, item.product_type),
        known(filters.style, spec.style), known(filters.brand, item.brand),
        filters.material ? compare(spec.materials?.length ? spec.materials : undefined, values =>
          values.some(value => value.toLowerCase() === filters.material!.toLowerCase())) : "match",
        filters.feature ? compare(spec.features?.length ? spec.features : undefined, values =>
          values.some(value => value.toLowerCase() === filters.feature!.toLowerCase())) : "match",
        filters.packageCount ? compare(spec.package_quantity, count => count === Number(filters.packageCount)) : "match",
        maximum(filters.maxLength, spec.item_dimensions_cm.length), maximum(filters.maxWidth, spec.item_dimensions_cm.width),
        maximum(filters.maxHeight, spec.item_dimensions_cm.height), maximum(filters.maxWeight, spec.item_dimensions_cm.weight_g),
        maximum(filters.maxPackageLength, box.length), maximum(filters.maxPackageWidth, box.width),
        maximum(filters.maxPackageHeight, box.height), maximum(filters.maxPackageWeight, box.weight_g),
      ];
      if (filters.confirmedFamily && !item.family_key.startsWith("family:")) checks.push("pending");
      if (pricingActive) {
        const units = filters.priceUnit === "each" ? item.confirmed_sales_unit?.count : 1;
        const comparablePrice = freshQuote && (!bounds.active || !!units);
        const points = units ? (price.offer_points_usd || []).map(value => value / units) : [];
        checks.push(filters.quoteState === "pending" ? comparablePrice ? "excluded" : "match"
          : comparablePrice ? matchesPrice(points, bounds) || !bounds.active ? "match" : "excluded" : "pending");
      }
      if (filters.maxFee) checks.push(maximum(filters.maxFee, freshFee ? item.fee.amount_usd : undefined));
      if (filters.listingStatus) {
        const read = listingFresh && ["restricted", "no_reported_restriction"].includes(listing?.state);
        checks.push(filters.listingStatus === "pending" ? read ? "excluded" : "match"
          : read ? compare(listing.state, value => value === filters.listingStatus) : "pending");
      }
      return { item, freshQuote, checks };
    });
    const possible = evaluated.filter(row => !row.checks.includes("excluded"));
    const families = new Set(possible.filter(row => !row.item.is_parent).map(row => row.item.family_key));
    const quoted = new Set(possible.filter(row => !row.item.is_parent && row.freshQuote).map(row => row.item.family_key));
    if (filters.sampleCount && families.size < Number(filters.sampleCount)) groupChecks.push("excluded");
    if (filters.pricedCount && quoted.size < Number(filters.pricedCount)) {
      groupChecks.push(families.size < Number(filters.pricedCount) ? "excluded" : "pending");
    }
    return { group, groupChecks, evaluated, possible };
  });
  const comparable = new Map<string, Set<string>>();
  if (filters.comparableOnly) {
    for (const { possible, groupChecks } of evaluatedGroups) {
      if (groupChecks.includes("excluded")) continue;
      for (const row of possible) {
        const key = priceSpecKey(row.item.spec);
        if (!key || !row.freshQuote || row.item.is_parent) continue;
        const cohort = comparable.get(key) || new Set<string>();
        cohort.add(row.item.family_key);
        comparable.set(key, cohort);
      }
    }
  }
  const visible = evaluatedGroups.flatMap(({ group, groupChecks, evaluated }) => {
    const references = evaluated.flatMap(row => {
      const checks = [...row.checks, ...groupChecks];
      if (filters.comparableOnly) {
        const key = priceSpecKey(row.item.spec);
        if (!key || !row.freshQuote || (comparable.get(key)?.size || 0) < 2) checks.push("pending");
      }
      const status: State = checks.includes("excluded") ? "excluded"
        : checks.includes("pending") ? "pending" : "match";
      summary[status === "match" ? "matching" : status] += 1;
      return status === "excluded" || (filters.hideUnknown && status === "pending")
        ? [] : [{ ...row.item, screening_pending: status === "pending" }];
    });
    return references.length ? [{ ...group, references }] : [];
  });
  return { groups: visible, summary };
}
