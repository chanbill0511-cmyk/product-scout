from app.schemas.evidence import DataPoint, SourceType, normalize_source_type
from app.services.evidence_service import EvidenceStore, save_evidence_record, summarize_evidence_records


def test_legacy_source_types_are_normalized():
    assert normalize_source_type("real_csv") == SourceType.OBSERVED
    assert normalize_source_type("ai") == SourceType.INFERRED
    assert normalize_source_type("mock") == SourceType.SIMULATED


def test_inferred_confidence_is_capped_and_simulated_never_scores():
    inferred = DataPoint(
        value=1200,
        source_type=SourceType.INFERRED,
        source_name="rule_estimate",
        confidence=0.92,
    )
    simulated = DataPoint(
        value=1200,
        source_type=SourceType.SIMULATED,
        source_name="demo",
        confidence=1,
    )
    assert inferred.confidence == 0.55
    assert inferred.is_scoring_eligible is True
    assert simulated.is_scoring_eligible is False


async def test_evidence_store_excludes_simulated_from_scoring(tmp_path):
    store = EvidenceStore(tmp_path / "evidence.jsonl")
    observed = await save_evidence_record(
        entity_type="keyword",
        entity_id="neck fan",
        source="import.csv",
        source_type="real_csv",
        confidence=0.9,
        store=store,
    )
    simulated = await save_evidence_record(
        entity_type="keyword",
        entity_id="neck fan",
        source="demo",
        source_type="mock",
        confidence=1,
        store=store,
    )
    summary = summarize_evidence_records([observed, simulated])
    assert observed["source_type"] == "OBSERVED"
    assert simulated["source_type"] == "SIMULATED"
    assert simulated["is_scoring_eligible"] is False
    assert summary["real_record_count"] == 1
    assert summary["scoring_eligible_count"] == 1
    assert summary["simulated_count"] == 1
