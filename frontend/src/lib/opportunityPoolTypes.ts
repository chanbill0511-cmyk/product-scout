import type { PoolPrice } from "@/lib/opportunityPool";
import type { ResultRow } from "@/lib/useDiscoveryJob";

export type PoolSpec = {
  classification_id: string | null; classification: string | null; style: string | null;
  package_quantity: number | null; item_dimensions_cm: Partial<Record<"length" | "width" | "height", number>>;
};
export type PoolReference = ResultRow & {
  observed_at: string; source_evidence_id: string; price: PoolPrice;
  family_key: string; is_parent: boolean; spec: PoolSpec;
};
export type PoolGroup = {
  id: string; kind: "form" | "family" | "asin"; title: string; lead_asin: string; reason: string;
  independent_samples: number; references: PoolReference[]; missing: string[];
};
export type PoolDemand = {
  evidence_id: string; metric: string; value: number; period: string; captured_at: string; data_cutoff: string;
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
    sample_count: number; page_size: number; has_next_page: boolean; cache_hit: boolean;
  };
  groups: PoolGroup[];
  demand: PoolDemand[];
  opportunity: PoolOpportunity | null;
};
