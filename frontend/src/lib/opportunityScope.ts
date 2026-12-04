/** Scope identity is independent of JSON object key ordering. */
export function sameOpportunityScope(left: unknown, right: unknown): boolean {
  if (!left || !right || typeof left !== "object" || typeof right !== "object")
    return false;
  const a = left as Record<string, unknown>,
    b = right as Record<string, unknown>;
  return [
    "opportunity_id",
    "marketplace",
    "keyword",
    "category",
    "scope_version",
  ].every((key) => a[key] != null && a[key] === b[key]);
}
