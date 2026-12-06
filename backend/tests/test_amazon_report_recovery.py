import httpx
import pytest

from app.core.selection_db import SelectionDB
from app.services import amazon_report_inbox as inbox
from app.services.amazon_report_parser import ReportFormatError


class Client:
    credential_scope = 'scope-one'
    is_configured = True

    async def _official_request(self, method, path, **kwargs):
        response = httpx.Response(403, request=httpx.Request(method, 'https://sellingpartnerapi-na.amazon.com'+path),
                                  json={'errors': [{'code': 'Unauthorized', 'message': 'private value'}]})
        response.raise_for_status()


def setup(tmp_path):
    service = inbox.ReportInbox(SelectionDB(tmp_path/'test.sqlite3'), tmp_path, client=Client())
    job = service.enqueue_week('owner', inbox.latest_ready_week()[1])
    return service, job


async def test_denial_recovery_and_scope_change(tmp_path):
    service, job = setup(tmp_path)
    await service.run_once()
    [blocked] = service.status('owner')['jobs']
    assert blocked['action'] == 'check_permission'
    assert blocked['failed_stage'] == 'create'
    assert 'private value' not in str(blocked) and 'scope-one' not in str(blocked)
    service.client.credential_scope = 'scope-two'
    assert service.status('owner')['jobs'][0]['action'] == 'reapply'
    with pytest.raises(ReportFormatError):
        service.retry('owner', job['job_id'])
    new = service.enqueue_week('owner', job['period_end'])
    assert new['job_id'] != job['job_id']
    assert service.enqueue_week('owner', job['period_end']) == new


def test_legacy_archive_and_explicit_resume(tmp_path):
    service, job = setup(tmp_path)
    with pytest.raises(ReportFormatError):
        service.archive_job('owner', job['job_id'])
    service.update(job, status='blocked', error='Amazon 周报 API 授权失败（HTTP 403）', create_started=True)
    assert service.status('owner')['jobs'][0]['action'] == 'check_permission'
    with pytest.raises(ReportFormatError):
        service.archive_job('another', job['job_id'])
    service.archive_job('owner', job['job_id'])
    assert not service.status('owner')['jobs'] and not service._next_due()
    resumed = service.enqueue_week('owner', job['period_end'])
    assert resumed['status'] == 'queued' and service._next_due()['create_started']


async def test_permission_does_not_create_jobs_or_cross_scopes(tmp_path, monkeypatch):
    service = inbox.ReportInbox(SelectionDB(tmp_path/'test.sqlite3'), tmp_path, client=Client())
    monkeypatch.setattr(inbox, 'external_calls_disabled', lambda: False)
    result = await service.probe_permission('owner')
    assert result['status'] == 'denied'
    assert not service.status('owner')['jobs']
    assert service.status('owner')['permission'] == result
    assert service.status('another')['permission'] is None
    service.client.credential_scope = 'new'
    assert service.status('owner')['permission'] is None


@pytest.mark.owner_auth_boundary
async def test_owner_required_for_diagnostic_and_archive():
    from app.main import app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
        for path in ('permissions', 'jobs/id/archive'):
            assert (await client.post('/api/v1/amazon-reports/'+path)).status_code == 401


async def test_permission_denial_blocks_new_and_retried_jobs_until_rechecked(tmp_path, monkeypatch):
    service, job = setup(tmp_path)
    await service.run_once()
    probe = await service.probe_permission("owner")
    assert probe["status"] == "denied"
    with pytest.raises(ReportFormatError, match="网页|筛选"):
        service.enqueue_week("owner", job["period_end"])
    with pytest.raises(ReportFormatError):
        service.retry("owner", job["job_id"])
    assert service.enqueue_browser("owner", inbox.SEARCH_TERMS, scope="under_desk_drawers")[0]["focus"] == ["under desk drawer"]
    async def allowed(*args, **kwargs):
        return {"reports": []}
    monkeypatch.setattr(service.client, "_official_request", allowed)
    assert (await service.probe_permission("owner"))["status"] == "ok"
    prior = next(j for j in service.status("owner")["jobs"] if j["channel"] == "api")
    assert prior["action"] == "retry"
    assert service.retry("owner", job["job_id"])["status"] == "queued"
