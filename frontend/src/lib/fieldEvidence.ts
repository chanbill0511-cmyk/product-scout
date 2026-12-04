export type FieldEvidence = {
  value?: unknown;
  source_type?: string | null;
  is_scoring_eligible?: boolean;
  missing_reason?: string | null;
};

const labels: Record<string, string> = {
  OBSERVED: "已观察", DERIVED: "计算所得", INFERRED: "估算", SIMULATED: "模拟", UNKNOWN: "未知",
};

export function evidenceLabel(evidence?: FieldEvidence | null): string {
  if (!evidence?.source_type) return "来源未标注";
  return labels[evidence.source_type] || evidence.source_type;
}
