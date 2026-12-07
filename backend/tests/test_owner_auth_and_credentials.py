"""Owner boundary tests use real ASGI + SQLite, isolated signing files and synthetic secrets."""
import asyncio
import json
import os
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from jose import jwt
from sqlalchemy import select,text
from sqlalchemy.ext.asyncio import create_async_engine,async_sessionmaker
from app.main import app
from app.core.database import Base,get_db,_migrate_users
from app.core import security
from app.models.user import User
from app.api.v1 import auth,settings as settings_api
from app.services import credential_store

pytestmark = pytest.mark.owner_auth_boundary


@pytest.fixture
async def owner_http(tmp_path,monkeypatch):
    engine=create_async_engine('sqlite+aiosqlite:///'+str(tmp_path/'auth.sqlite3'))
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions=async_sessionmaker(engine,expire_on_commit=False)
    async def database():
        async with sessions() as session:
            try:
                yield session
                await session.commit()
            except BaseException:
                await session.rollback();raise
    monkeypatch.setattr(security.settings,'JWT_SECRET_PATH',str(tmp_path/'private/jwt_secret'))
    monkeypatch.setattr(security.settings,'JWT_SECRET',None)
    monkeypatch.setattr(settings_api,'SETTINGS_FILE',tmp_path/'private/api_keys.json')
    monkeypatch.setattr(credential_store.settings,'CREDENTIAL_STORE_PATH',str(tmp_path/'private/api_keys.json'))
    monkeypatch.setattr(settings_api,'_reload_provider',lambda provider:None)
    app.dependency_overrides[get_db]=database
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as http:
            yield http,sessions,tmp_path
    finally:
        app.dependency_overrides.pop(get_db,None)
        await engine.dispose()


async def register(http,email='owner@example.com'):
    result=await http.post('/api/v1/auth/register',json={'email':email,'password':'Owner-synthetic-strong123'})
    assert result.status_code==200,result.text
    return result.json()['data']


async def test_runtime_monitoring_settings_require_owner(owner_http, monkeypatch):
    client, _, tmp_path = owner_http
    auth = {"Authorization": "Bearer " + (await register(client))["access_token"]}
    monkeypatch.setattr(settings_api, "workspace_scope", lambda: "test")
    monkeypatch.setenv("SCOUT_CONTROL", str(tmp_path))
    monkeypatch.setattr(settings_api, "external_calls_disabled", lambda: False)
    path = "/api/v1/settings/runtime-monitoring"
    assert (await client.get(path)).status_code == 401
    assert (await client.put(path, json={"enabled": False, "interval_seconds": 180})).status_code == 401
    initial = (await client.get(path, headers=auth)).json()["data"]
    assert initial["available"] and initial["enabled"] and initial["interval_seconds"] == 30
    assert (await client.put(path, headers=auth, json={"enabled": True, "interval_seconds": 15})).status_code == 422
    saved = (await client.put(path, headers=auth, json={"enabled": False, "interval_seconds": 180})).json()["data"]
    assert not saved["enabled"] and saved["interval_seconds"] == 180
    assert (await client.get(path, headers=auth)).json()["data"] == saved
    monkeypatch.setattr(settings_api, "external_calls_disabled", lambda: True)
    assert (await client.get(path, headers=auth)).json()["data"] == {"available": False}
    assert (await client.put(path, headers=auth, json={"enabled": True, "interval_seconds": 30})).status_code == 503


async def test_deepseek_model_settings_drive_new_ai_requests(owner_http, monkeypatch):
    from app.services.ai_enrichment import ai_enrichment
    from app.services.ai_task_service import ai_task_service

    http, _, tmp_path = owner_http
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setattr(credential_store.settings, "DEEPSEEK_API_KEY", None)
    credential_store.write_credentials({
        "claude": {"key": "SYNTHETIC_LEGACY_CLAUDE"},
        "openai": {"key": "SYNTHETIC_LEGACY_OPENAI"},
        "ollama": {"key": ""},
        "deepseek": {"models": ["deepseek-chat", "deepseek-reasoner"]},
    })
    headers = {"Authorization": "Bearer " + (await register(http))["access_token"]}
    settings_url = "/api/v1/settings"
    advisor_url = "/api/v1/advisor"
    flash, pro = "deepseek-flash", "deepseek-v4-pro"
    synthetic_key = "SYNTHETIC_DEEPSEEK_KEY"

    async def update(**values):
        return await http.post(f"{settings_url}/update", headers=headers, json={"provider": "deepseek", **values})

    initial = (await http.get(settings_url, headers=headers)).json()["data"]
    assert not {"claude", "openai", "ollama"} & initial.keys()
    assert initial["deepseek"]["models"] == [flash, pro]
    assert initial["deepseek"]["effective_model"] == flash
    assert not initial["deepseek"]["configured"]
    assert (await update(model="invalid model")).status_code == 422
    assert (await update(api_key=synthetic_key, model=f"  {pro}  ")).status_code == 200

    requests = []
    async_client = httpx.AsyncClient

    def deepseek_response(request):
        assert request.url.host == "api.deepseek.com"
        assert request.headers["Authorization"] == f"Bearer {synthetic_key}"
        if request.url.path == "/v1/models":
            return httpx.Response(401)
        assert request.url.path == "/v1/chat/completions"
        payload = json.loads(request.content)
        requests.append(payload["model"])
        if payload.get("stream"):
            return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"DeepSeek replies"}}]}\n\ndata: [DONE]\n\n')
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"data_confidence":"high"}'}}]})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: async_client(transport=httpx.MockTransport(deepseek_response), **kwargs))
    assert (await http.post(f"{settings_url}/test/deepseek", headers=headers)).json()["data"]["valid"] is False
    stream = await http.post(f"{advisor_url}/chat/stream", headers=headers, json={"message": "Synthetic prompt"})
    assert "DeepSeek replies" in stream.text
    assert requests == [pro]

    custom = "deepseek-custom"
    assert (await update(model=custom)).status_code == 200
    assert (await http.get(f"{advisor_url}/models", headers=headers)).json()["data"]["current_model"] == custom
    assert ai_enrichment._get_provider().model_name == custom
    result = await ai_task_service.run_json_task("fixture", "Synthetic instructions", "Synthetic prompt", {})
    assert result["source"] == "ai" and result["model"] == custom
    assert requests[-1] == custom

    assert (await http.post(f"{advisor_url}/models/switch", headers=headers, json={"model": "gpt-4.1"})).status_code == 422
    assert (await http.post(f"{advisor_url}/models/switch", headers=headers, json={"model": pro})).status_code == 200
    assert (await http.get(settings_url, headers=headers)).json()["data"]["deepseek"]["model"] == pro
    assert (await update(model="")).status_code == 200
    saved = (await http.get(settings_url, headers=headers)).json()["data"]["deepseek"]
    assert saved["model"] == "" and saved["effective_model"] == flash
    assert saved["configured"] and synthetic_key not in json.dumps(saved)
    stored = json.loads((tmp_path / "private/api_keys.json").read_text())
    assert stored["deepseek"]["key"] == synthetic_key
    assert stored["openai"]["key"] == "SYNTHETIC_LEGACY_OPENAI"


async def test_first_owner_authenticates_all_business_and_initial_registration_closes(owner_http):
    http,_,tmp_path=owner_http
    assert (await http.get('/health')).status_code==200
    assert (await http.get('/api/v1/auth/status')).json()['data']=={'initialized':False,'registration_allowed':True}
    for path in ('/api/v1/settings','/api/v1/candidates','/api/v1/dashboard/today','/api/v1/sp-api/status','/api/v1/settings/runtime','/api/v1/import/market'):
        assert (await http.get(path)).status_code==401,path
    data=await register(http)
    assert data['token_type']=='bearer' and data['setup_required'] is False and data['user']['is_owner'] is True
    headers={'Authorization':'Bearer '+data['access_token']}
    assert (await http.get('/api/v1/auth/me',headers=headers)).status_code==200
    assert (await http.get('/api/v1/settings',headers=headers)).status_code==200
    assert (await http.post('/api/v1/auth/register',json={'email':'other@example.com','password':'Other-synthetic-strong123'})).status_code==409
    assert (await http.get('/api/v1/auth/status')).json()['data']['registration_allowed'] is False
    path=tmp_path/'private/jwt_secret'
    assert path.exists() and path.stat().st_mode&0o777==0o600 and path.parent.stat().st_mode&0o777==0o700
    assert len(path.read_text().strip())>=32


async def test_legacy_default_password_cannot_read_settings_or_write_business_until_rotated(owner_http):
    http,sessions,_=owner_http
    async with sessions() as session:
        session.add(User(email='admin@productscout.com',password_hash=security.hash_password('admin123'),is_owner=True,token_version=0))
        await session.commit()
    login=await http.post('/api/v1/auth/login',json={'email':'admin@productscout.com','password':'admin123'})
    data=login.json()['data'];headers={'Authorization':'Bearer '+data['access_token']}
    assert data['setup_required'] is True
    assert (await http.get('/api/v1/auth/me',headers=headers)).json()['data']['setup_required'] is True
    denied=await http.get('/api/v1/settings',headers=headers)
    assert denied.status_code==403 and denied.json()['detail']['code']=='PASSWORD_CHANGE_REQUIRED'
    assert (await http.post('/api/v1/candidates',headers=headers,json={})).status_code==403
    wrong=await http.post('/api/v1/auth/change-password',headers=headers,json={'current_password':'wrong','new_password':'New-owner-synthetic123'})
    assert wrong.status_code==401
    changed=await http.post('/api/v1/auth/change-password',headers=headers,json={'current_password':'admin123','new_password':'New-owner-synthetic123'})
    assert changed.status_code==200,changed.text
    assert changed.json()['data']['setup_required'] is False
    assert (await http.get('/api/v1/auth/me',headers=headers)).status_code==401
    new_headers={'Authorization':'Bearer '+changed.json()['data']['access_token']}
    assert (await http.get('/api/v1/settings',headers=new_headers)).status_code==200
    assert (await http.post('/api/v1/auth/login',json={'email':'admin@productscout.com','password':'admin123'})).status_code==401


async def test_nonowner_inactive_and_unsigned_legacy_claims_cannot_access_business(owner_http):
    http,sessions,_=owner_http
    async with sessions() as session:
        user=User(email='reader@example.com',password_hash=security.hash_password('Reader-synthetic123'),is_owner=False,token_version=0)
        session.add(user);await session.commit();uid=user.id
    login=(await http.post('/api/v1/auth/login',json={'email':'reader@example.com','password':'Reader-synthetic123'})).json()['data']
    assert (await http.get('/api/v1/settings',headers={'Authorization':'Bearer '+login['access_token']})).status_code==403
    legacy=jwt.encode({'sub':uid},security.get_jwt_secret(),algorithm='HS256')
    forged=jwt.encode({'sub':uid,'ver':0},security.LEGACY_SECRET,algorithm='HS256')
    for token in (legacy,forged,'bad-token'):
        assert (await http.get('/api/v1/auth/me',headers={'Authorization':'Bearer '+token})).status_code==401
    async with sessions() as session:
        user=await session.get(User,uid);user.is_active=False;await session.commit()
    assert (await http.get('/api/v1/auth/me',headers={'Authorization':'Bearer '+login['access_token']})).status_code==401


@pytest.mark.parametrize('password',['short','密'*25])
async def test_initial_password_length_and_bcrypt_bytes_are_checked(owner_http,password):
    http,_,_=owner_http
    response=await http.post('/api/v1/auth/register',json={'email':'owner@example.com','password':password})
    assert response.status_code==422


async def test_initial_registration_is_serialized(owner_http):
    http,sessions,_=owner_http
    results=await asyncio.gather(*(http.post('/api/v1/auth/register',json={'email':f'owner{i}@example.com','password':'Owner-synthetic-strong123'}) for i in range(2)))
    assert sorted(x.status_code for x in results)==[200,409]
    async with sessions() as session:
        users=(await session.execute(select(User))).scalars().all()
    assert len(users)==1 and users[0].is_owner


async def test_existing_user_migration_preserves_hash_and_designates_earliest(tmp_path):
    engine=create_async_engine('sqlite+aiosqlite:///'+str(tmp_path/'legacy.sqlite3'))
    original=security.hash_password('admin123')
    async with engine.begin() as conn:
        await conn.execute(text('CREATE TABLE users(id TEXT PRIMARY KEY,email TEXT,password_hash TEXT,created_at TEXT)'))
        await conn.execute(text('INSERT INTO users VALUES(:id,:email,:hash,:date)'),[{'id':'a','email':'a@example.com','hash':original,'date':'2026-01-01'},{'id':'b','email':'b@example.com','hash':original,'date':'2026-02-01'}])
        await _migrate_users(conn)
        await _migrate_users(conn)
        rows=(await conn.execute(text('SELECT id,password_hash,is_owner,token_version FROM users ORDER BY id'))).all()
        assert rows==[('a',original,1,0),('b',original,0,0)]
    await engine.dispose()


def test_jwt_secret_is_random_persistent_and_never_uses_legacy_literal(tmp_path,monkeypatch):
    path=tmp_path/'private/jwt_secret'
    monkeypatch.setattr(security.settings,'JWT_SECRET_PATH',str(path))
    monkeypatch.setattr(security.settings,'JWT_SECRET',security.LEGACY_SECRET)
    first=security.get_jwt_secret();second=security.get_jwt_secret()
    assert first==second and first!=security.LEGACY_SECRET
    assert path.stat().st_mode&0o777==0o600


async def test_sp_credentials_are_one_group_and_disabled_cannot_revive_env(owner_http,monkeypatch):
    http,_,tmp_path=owner_http
    for field,value in [('SP_API_CLIENT_ID','ENV_ID'),('SP_API_CLIENT_SECRET','ENV_SECRET'),('SP_API_REFRESH_TOKEN','ENV_REFRESH')]:monkeypatch.setattr(credential_store.settings,field,value)
    assert credential_store.load_sp_credentials()==('ENV_ID','ENV_SECRET','ENV_REFRESH')
    credential_store.write_credentials({'amazon_sp':{'client_id':'FILE_ID'}})
    assert credential_store.load_sp_credentials()==('FILE_ID','','')
    assert credential_store.sp_credentials_status()['source']=='file'
    data=await register(http);headers={'Authorization':'Bearer '+data['access_token']}
    assert (await http.delete('/api/v1/settings/amazon_sp',headers=headers)).status_code==200
    assert credential_store.load_sp_credentials()==('','','')
    assert credential_store.sp_credentials_status()['source']=='disabled'
    saved=json.loads((tmp_path/'private/api_keys.json').read_text())
    assert saved['amazon_sp']['disabled'] is True
    assert (tmp_path/'private/api_keys.json').stat().st_mode&0o777==0o600


async def test_other_provider_save_does_not_copy_or_shadow_environment_sp_group(owner_http,monkeypatch):
    http,_,tmp_path=owner_http
    for field,value in [('SP_API_CLIENT_ID','ENV_ID'),('SP_API_CLIENT_SECRET','ENV_SECRET'),('SP_API_REFRESH_TOKEN','ENV_REFRESH')]:monkeypatch.setattr(credential_store.settings,field,value)
    data=await register(http);headers={'Authorization':'Bearer '+data['access_token']}
    response=await http.post('/api/v1/settings/update',headers=headers,json={'provider':'openai','api_key':'SYNTHETIC_OPENAI'})
    assert response.status_code==200
    saved=json.loads((tmp_path/'private/api_keys.json').read_text())
    assert 'amazon_sp' not in saved and 'ENV_SECRET' not in json.dumps(saved)
    result=(await http.get('/api/v1/settings',headers=headers)).json()['data']['amazon_sp']
    assert result['source']=='environment' and result['configured'] is True
    assert 'ENV_SECRET' not in json.dumps(result) and 'ENV_REFRESH' not in json.dumps(result)
    rejected=await http.post('/api/v1/settings/update',headers=headers,json={'provider':'amazon_sp','client_id':'new-id'})
    assert rejected.status_code==422


def test_all_provider_loaders_use_private_store_without_copying_sp_env(tmp_path,monkeypatch):
    from app.integrations import ai_provider,uspto_design_fetcher,auxiliary_design_fetchers,google_trends
    from app.services import design_patent_service
    path=tmp_path/'private/api_keys.json'
    monkeypatch.setattr(credential_store.settings,'CREDENTIAL_STORE_PATH',str(path))
    monkeypatch.setattr(credential_store.settings,'PATENTSVIEW_API_KEY',None)
    monkeypatch.setattr(google_trends,'SETTINGS_FILE',None)
    providers={'openai':{'key':'SYNTHETIC_AI'},'patentsview':{'key':'SYNTHETIC_PATENT'},'euipo':{'key':'SYNTHETIC_EUIPO'},'google_trends':{'proxy':'http://127.0.0.1:8999','timeout':17}}
    credential_store.write_credentials(providers)
    assert ai_provider._load_api_key_from_settings('openai')=='SYNTHETIC_AI'
    assert uspto_design_fetcher._patentsview_api_key()=='SYNTHETIC_PATENT'
    assert auxiliary_design_fetchers._local_provider_key('euipo')=='SYNTHETIC_EUIPO'
    assert design_patent_service._local_provider_key('euipo')=='SYNTHETIC_EUIPO'
    assert google_trends._load_proxy_config()==('http://127.0.0.1:8999',17)
    assert json.loads(path.read_text())==providers


async def test_real_init_db_does_not_seed_known_default_account(tmp_path,monkeypatch):
    from app.core import database, workspace
    monkeypatch.setattr(workspace, "_active", None)
    monkeypatch.setattr(workspace, "_state", "test")
    monkeypatch.setenv("SELECTION_DB_PATH", str(tmp_path / "selection.sqlite3"))
    engine=create_async_engine('sqlite+aiosqlite:///'+str(tmp_path/'fresh.sqlite3'))
    monkeypatch.setattr(database,'engine',engine)
    monkeypatch.setattr(security.settings,'JWT_SECRET_PATH',str(tmp_path/'private/jwt_secret'))
    monkeypatch.setattr(security.settings,'JWT_SECRET',None)
    try:
        await database.init_db()
        async with engine.connect() as conn:
            assert (await conn.execute(text('SELECT COUNT(*) FROM users'))).scalar_one()==0
    finally:await engine.dispose()
