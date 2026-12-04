"""Seller identity metadata never revives or mixes credential sources."""
import json

import httpx
import pytest

from app.services import credential_store


def test_seller_identity_uses_the_same_credential_source(tmp_path, monkeypatch):
    path = tmp_path / 'private/keys.json'
    monkeypatch.setattr(credential_store.settings, 'SP_API_SELLER_ID', 'ENVSELLER123')
    assert credential_store.load_sp_account_settings(path)['seller_id'] == 'ENVSELLER123'
    credential_store.write_credentials({'amazon_sp': {'client_id': 'partial'}}, path)
    assert credential_store.load_sp_account_settings(path)['seller_id'] is None
    credential_store.write_credentials({'amazon_sp': {'seller_id': 'FILESELLER123'}}, path)
    assert credential_store.load_sp_account_settings(path)['seller_id'] == 'FILESELLER123'
    credential_store.write_credentials({'amazon_sp': {'seller_id': 'FILESELLER123', 'disabled': True}}, path)
    assert credential_store.load_sp_account_settings(path)['seller_id'] is None


async def test_seller_metadata_update_preserves_secrets_and_clear_is_explicit(tmp_path, monkeypatch):
    from app.main import app
    from app.api.v1 import settings as api
    path = tmp_path / 'private/keys.json'
    record = {'client_id': 'fixture-id', 'client_secret': 'fixture-secret', 'refresh_token': 'fixture-refresh'}
    credential_store.write_credentials({'amazon_sp': record}, path)
    monkeypatch.setattr(api, 'SETTINGS_FILE', path)
    monkeypatch.setattr(api, '_reload_provider', lambda provider: None)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
        saved = await client.post('/api/v1/settings/update', json={'provider': 'amazon_sp', 'seller_id': 'SELLER123'})
        assert saved.status_code == 200
        local = json.loads(path.read_text())['amazon_sp']
        assert all(local[key] == value for key, value in record.items())
        safe = (await client.get('/api/v1/settings')).json()['data']['amazon_sp']
        assert safe['seller_id'] == 'SELLER123'
        assert 'fixture-secret' not in json.dumps(safe)
        await client.post('/api/v1/settings/update', json={'provider': 'amazon_sp'})
        assert json.loads(path.read_text())['amazon_sp']['seller_id'] == 'SELLER123'
        cleared = await client.post('/api/v1/settings/update', json={'provider': 'amazon_sp', 'seller_id': ''})
        assert cleared.status_code == 200
        assert credential_store.load_sp_account_settings(path)['seller_id'] is None
    assert path.stat().st_mode & 0o777 == 0o600


async def test_env_seller_cannot_be_silently_shadowed_by_metadata_only_file(tmp_path, monkeypatch):
    from app.main import app
    from app.api.v1 import settings as api
    path = tmp_path / 'absent.json'
    monkeypatch.setattr(api, 'SETTINGS_FILE', path)
    monkeypatch.setattr(api, '_reload_provider', lambda provider: None)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
        saved = await client.post('/api/v1/settings/update', json={'provider': 'amazon_sp', 'seller_id': 'SELLER123'})
        assert saved.status_code == 422 and saved.json()['detail']['code'] == 'SP_ACCOUNT_ENV_MANAGED'
        assert not path.exists()
