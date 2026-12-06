"""Real domain/queue/conversion documents must pass the independent stdlib verifier."""
import importlib.util
from pathlib import Path
import pytest
from test_amazon_market_research import research
from test_opportunity_candidates import work,with_source,source_selection
from app.services.opportunity_candidate_service import OpportunityCandidateStore


def backup_module():
    backend=Path(__file__).parents[1]
    source=backend/'support_scripts/workbench_backup.py'
    if not source.exists():source=backend.parent/'scripts/workbench_backup.py'
    spec=importlib.util.spec_from_file_location('real_opportunity_backup',source)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


async def test_real_research_alias_reference_concept_quote_conversion_roundtrip(research,tmp_path):
    client,runtime,calls,store,op,service,jobs,account=research
    original=jobs.submit(op['opportunity_id'],1,'catalog_search',{},request_id='backup-first')
    assert jobs.submit(op['opportunity_id'],1,'catalog_search',{'keyword':'Desk Fan'},request_id='backup-alias')['job_id']==original['job_id']
    await jobs.run_one(original['job_id'])
    record=jobs.result(op['opportunity_id'],original['job_id']);op=store.get(op['opportunity_id'])
    op=store.add_reference(op['opportunity_id'],dict(asin='B012345678',research_result_id=record['snapshot_id']),expected_revision=op['revision'],request_id='backup-reference')['opportunity']
    op=store.add_concept(op['opportunity_id'],dict(name='Synthetic pair',differentiation='Synthetic design',reference_ids=[op['references'][0]['reference_id']],variant={'name':'Clear','attributes':{'size':'500ml'}},sales_unit={'label':'pair','units_per_sale':2}),expected_revision=op['revision'],request_id='backup-concept')['opportunity']
    op=with_source(store,op)
    conversion=OpportunityCandidateStore(jobs.db.path).convert(op['opportunity_id'],source_selection(op),request_id='backup-convert',expected_revision=op['revision'])
    module=backup_module();metadata=module.inspect_database(jobs.db.path)
    assert metadata['namespace_counts']['opportunity_research_jobs']==1
    assert metadata['namespace_counts']['opportunity_candidate_requests']==1
    target=tmp_path/'backup.sqlite3';module.create_backup(jobs.db.path,target)
    restored=tmp_path/'restored.sqlite3';result=module.restore_backup(target,restored)
    assert result['environment']['PRODUCTSCOUT_DISABLE_EXTERNAL_CALLS']=='1'
    assert result['namespace_counts']==metadata['namespace_counts']
    assert len(calls)==2


def test_real_manual_domain_conversion_ledger_passes_verifier(work):
    store,converter,op=work
    op=with_source(store,op)
    converter.convert(op['opportunity_id'],source_selection(op),request_id='manual-convert',expected_revision=op['revision'])
    metadata=backup_module().inspect_database(store.db.path)
    assert metadata['namespace_counts']['opportunity_candidate_requests']==1


def test_real_market_import_public_snapshot_validates_without_private_path_equality(work,tmp_path):
    from datetime import datetime,timezone,timedelta
    from app.services.market_import_service import MarketImportStore
    store,_,op=work
    imported=MarketImportStore(store.db.path,tmp_path/'originals').commit(
        b'keyword,search_volume,period\nstorage bags,120,2026-10\n',filename='observed.csv',import_type='traffic_keywords',
        keyword='storage bags',report_date=(datetime.now(timezone.utc)-timedelta(days=1)).isoformat(),
        data_mode='observed',source_reference='Synthetic preserved source report')['record']
    metric=imported['available_metrics'][0]
    result=store.add_demand_evidence(op['opportunity_id'],{'source':'market_import','import_id':imported['import_id'],'metric_id':metric['metric_id']},expected_revision=op['revision'],request_id='imported-demand')['opportunity']
    assert 'raw_archive_path' not in result['demand_evidence'][0]['import_snapshot']
    metadata = backup_module().inspect_database(store.db.path)
    assert metadata['namespace_counts']['market_imports'] == 1
    assert not any(ref['kind'] == 'evidence_reference' for ref in metadata['external_references'])


@pytest.mark.parametrize("kind", ["candidates", "opportunities"])
def test_trash_restore_and_purge_keep_the_surviving_conversion_valid(work, kind):
    from app.services.candidate_project_service import CandidateProjectStore
    from app.services.selection_trash import SelectionTrash, TrashError
    store, converter, opportunity = work
    opportunity = with_source(store, opportunity)
    selection = source_selection(opportunity)
    converted = converter.convert(opportunity["opportunity_id"], selection, request_id="trash-test", expected_revision=opportunity["revision"])
    opportunity, project = converted["opportunity"], converted["project"]
    candidates = CandidateProjectStore(store.db.path)
    bin = SelectionTrash(store.db.path)
    keeper, hidden = (
        ((store, opportunity["opportunity_id"]), (candidates, project["project_id"], project["revision"]))
        if kind == "candidates" else
        ((candidates, project["project_id"]), (store, opportunity["opportunity_id"], opportunity["revision"]))
    )
    trash_store, identity, revision = hidden
    original = trash_store.get(identity)
    bin.move(kind, identity, revision)
    assert trash_store.get(identity) is None
    assert keeper[0].get(keeper[1]) is not None
    view = bin.list()
    entry = view["records"][0]
    assert entry["id"] == identity
    backup_module().inspect_database(store.db.path)
    bin.move(kind, identity, entry["revision"], restore=True)
    assert trash_store.get(identity)["created_at"] == original["created_at"]
    with pytest.raises(TrashError) as exc:
        bin.empty(view["token"])
    assert exc.value.code == "TRASH_CHANGED"
    bin.move(kind, identity, trash_store.get(identity)["revision"])
    assert bin.empty(bin.list()["token"]) == 1
    assert not bin.list()["records"] and trash_store.get(identity) is None
    with store.db.read() as tx:
        assert tx.get("candidates" if kind == "candidates" else "market_opportunities", identity, include_trashed=True) is None
    backup_module().inspect_database(store.db.path)
    if kind == "candidates":
        active = store.get(opportunity["opportunity_id"])
        assert active["unavailable_candidate_ids"] == [identity]
        recreated = converter.convert(active["opportunity_id"], selection, request_id="new-candidate", expected_revision=active["revision"])
        assert recreated["project"]["project_id"] != identity
        backup_module().inspect_database(store.db.path)
    else:
        assert candidates.get(project["project_id"])["origin_available"] is False
