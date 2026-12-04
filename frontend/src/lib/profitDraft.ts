/** Local input drafts are never calculation results, approvals, or evidence. */
export type ProfitDraftValues = {
  form: Record<string, string>; category: string; sizeTier: string;
  fees: Record<string, string>; quoteId: string; evidenceIds: string[];
  fx: { rate: string; source_reference: string; captured_at: string };
};
export type ProfitDraft = {
  schema: "profit-draft.v1"; ownerId: string; candidateId: string;
  context: string; savedAt: string; values: ProfitDraftValues;
};
const FORM_KEYS = "product_cost selling_price monthly_units shipping_cost packaging_cost labeling_qc_cost domestic_shipping_cost inbound_cost ad_spend_ratio return_rate return_loss_ratio duty_tax_ratio loss_ratio promotion_ratio capital_cost_ratio clearance_loss_ratio inspection_cost_total customs_clearance_cost_total sample_cost_total startup_cost_total cash_reserve_total budget order_units moq sample_units weight_lb".split(" ");
const FEE_KEYS = "fba_per_unit storage_per_unit referral_rate referral_minimum_per_unit other_per_unit source source_reference verified_at".split(" ");
const string = (v: unknown, limit = 4000) => typeof v === "string" ? v.slice(0, limit) : "";
const strings = (value: unknown, keys: string[]) => Object.fromEntries(keys.map(key => [key, string(value && typeof value === "object" ? (value as Record<string, unknown>)[key] : null)]));
function cleanValues(value: any): ProfitDraftValues {
  return {
    form: strings(value?.form, FORM_KEYS), category: string(value?.category, 200), sizeTier: string(value?.sizeTier, 200),
    fees: strings(value?.fees, FEE_KEYS), quoteId: string(value?.quoteId, 200),
    evidenceIds: Array.isArray(value?.evidenceIds) ? [...new Set(value.evidenceIds.filter((id: unknown): id is string => typeof id === "string" && id.length <= 200))].slice(0, 100) as string[] : [],
    fx: {rate:string(value?.fx?.rate, 200), source_reference:string(value?.fx?.source_reference), captured_at:string(value?.fx?.captured_at, 200)},
  };
}
export function stableIdentity(value: unknown): string {
  const canonical = (item: any): any => Array.isArray(item) ? item.map(canonical) : item && typeof item === "object"
    ? Object.fromEntries(Object.keys(item).sort().map(key => [key, canonical(item[key])])) : item ?? null;
  return JSON.stringify(canonical(value));
}
/** Ordinary task/revision changes deliberately do not change this identity. */
export function profitDraftContext(project: any): string {
  return stableIdentity({
    scope: project?.system_assessment?.evaluation_context?.candidate_scope || {
      marketplace: project?.target_market, keyword: project?.keyword, asin: project?.asin,
      category: project?.category, source: project?.source, source_generation: project?.source_generation,
      variant: project?.variant, sales_unit: project?.sales_unit,
    },
    quote_selection_generation: project?.quote_selection_generation ?? 0,
    seller_account_alias: project?.seller_account_alias ?? null,
    physical: {offer_id:project?.source?.offer_id,offer_url:project?.source_1688_url,
      variant:project?.variant,sales_unit:project?.sales_unit,source_generation:project?.source_generation},
  });
}
export function profitDraftKey(ownerId: string, candidateId: string): string {
  return `productscout:profit-draft:v1:${encodeURIComponent(ownerId)}:${encodeURIComponent(candidateId)}`;
}
export function encodeProfitDraft(ownerId: string, candidateId: string, context: string, values: ProfitDraftValues): string {
  const record: ProfitDraft = {schema:"profit-draft.v1",ownerId,candidateId,context,savedAt:new Date().toISOString(),values:cleanValues(values)};
  return JSON.stringify(record);
}
export function decodeProfitDraft(text: string | null, ownerId: string, candidateId: string): ProfitDraft | null {
  if (!text || text.length > 100000) return null;
  try {
    const value = JSON.parse(text);
    if (value?.schema !== "profit-draft.v1" || value.ownerId !== ownerId || value.candidateId !== candidateId || typeof value.context !== "string" || !value.values?.form) return null;
    return {schema:"profit-draft.v1",ownerId,candidateId,context:value.context,savedAt:string(value.savedAt,200),values:cleanValues(value.values)};
  } catch { return null; }
}
export function restoreProfitDraft(draft: ProfitDraft, context: string, quoteIds: string[], evidenceIds: string[], category: string) {
  const changed = draft.context !== context;
  const value = cleanValues(draft.values);
  const quoteValid = !changed && (!value.quoteId || quoteIds.includes(value.quoteId));
  const retained = changed ? [] : value.evidenceIds.filter(id => evidenceIds.includes(id));
  const invalidated = changed || !quoteValid || retained.length !== value.evidenceIds.length;
  return { changed, invalidated, values: {
    ...value, category:changed ? category : value.category || category,
    sizeTier:changed ? "" : value.sizeTier, quoteId:quoteValid ? value.quoteId : "",
    evidenceIds:retained, fx:invalidated ? {rate:"",source_reference:"",captured_at:""} : value.fx,
    fees:invalidated ? {...value.fees,verified_at:""} : value.fees,
  } };
}
