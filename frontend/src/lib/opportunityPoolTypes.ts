import type { PoolPrice } from "@/lib/opportunityPool";
import type { ResultRow } from "@/lib/useDiscoveryJob";

export type PoolDimensions = Partial<Record<"length" | "width" | "height" | "weight_g", number>>;
export type PoolFee = {
  state: "unqueried" | "observed" | "historical" | "unavailable";
  amount_usd?: number; selling_price_usd?: number; customer_shipping_usd?: number; fulfillment?: string;
  observed_at?: string; expires_at?: string; source_evidence_id?: string;
};
export type PoolRestriction = {
  state: "unqueried" | "restricted" | "no_reported_restriction" | "historical" | "unavailable";
  observed_at?: string; evidence_id?: string; expires_at?: string;
};
export type PoolFeedback = {
  review_topics: { topic: string; sentiment: "positive" | "negative"; family_count: number; samples: { asin: string; evidence_id: string; observed_at: string; confirmed_family: boolean }[] }[];
  return_topics: { topic: string; browse_node_id: string; evidence_id: string; observed_at: string }[];
  verified_asins: string[]; attempted_asins: string[];
};
export type PoolOperation = "reference_enrichment" | "fees" | "restrictions";
export type PoolSpec = {
  classification_id: string | null; classification: string | null; style: string | null;
  package_quantity: number | null; item_dimensions_cm: PoolDimensions; package_dimensions_cm?: PoolDimensions; materials?: string[]; features?: string[];
};
export type PoolReference = ResultRow & {
  observed_at: string; source_evidence_id: string; price: PoolPrice;
  family_key: string; is_parent: boolean; spec: PoolSpec; product_type: string | null;
  confirmed_sales_unit?: { count: number; concept_versions: string[] } | null;
  fee: PoolFee; restriction: PoolRestriction; screening_pending?: boolean;
};
export type PoolGroup = {
  id: string; kind: "form" | "family" | "asin"; title: string; lead_asin: string; reason: string;
  independent_samples: number; references: PoolReference[]; missing: string[]; demand: PoolDemand[]; feedback: PoolFeedback;
};
export type PoolDemand = {
  evidence_id: string; asin?: string; consecutive_periods: number; metric: string; value: number; period: string; captured_at: string; data_cutoff: string;
  source_reference: string; source_declaration: string; state: "positive" | "zero" | "historical";
};
export type PoolOpportunity = {
  opportunity_id: string; keyword: string; revision: number;
  status: "active" | "watch" | "archived"; matches_query: boolean;
};
export type PoolResult = {
  job_id: string;
  pricing_job_id: string | null;
  query: { marketplace: "US"; keyword: string };
  search_state: "candidates" | "catalog_empty";
  catalog_snapshot: {
    result_id: string | null; observed_at: string; source_evidence_id: string;
    sample_count: number; page_size: number; pages: number; root_job_id: string;
    page_observations: { page: number; observed_at: string; evidence_id: string; raw_count: number; cache_hit: boolean }[];
    has_next_page: boolean; cache_hit: boolean;
  };
  groups: PoolGroup[];
  research_status?: Partial<Record<PoolOperation, { job_id: string; status: string }>>;
  demand: PoolDemand[];
  opportunity: PoolOpportunity | null;
};
