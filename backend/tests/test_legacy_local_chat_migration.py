"""Known legacy local FK repair never rewrites chat facts or claims ownership."""
import hashlib
import json
import pytest
import httpx
from sqlalchemy import text,select
from sqlalchemy.ext.asyncio import create_async_engine,async_sessionmaker
from app.main import app
from app.core import database,security
from app.core.database import Base,get_db
from app.models.user import User

pytestmark=pytest.mark.owner_auth_boundary

@pytest.fixture
async def archive_db(tmp_path,monkeypatch):
    engine=create_async_engine('sqlite+aiosqlite:///'+str(tmp_path/'archive.sqlite3'))
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions=async_sessionmaker(engine,expire_on_commit=False)
    async def dependency():
        async with sessions() as session:
            try:yield session;await session.commit()
            except BaseException:await session.rollback();raise
    monkeypatch.setattr(security.settings,'JWT_SECRET_PATH',str(tmp_path/'private/jwt_secret'))
    monkeypatch.setattr(security.settings,'JWT_SECRET',None)
    app.dependency_overrides[get_db]=dependency
    try:yield engine,sessions
    finally:app.dependency_overrides.pop(get_db,None);await engine.dispose()

async def legacy_chat(conn,user_id='local',conversation='old'):
    await conn.execute(text('INSERT INTO chat_history(id,user_id,conversation_id,title,model,messages,created_at,updated_at) VALUES(:id,:user,:conversation,:title,:model,:messages,:created,:updated)'),dict(id=conversation,user=user_id,conversation=conversation,title='Original title',model='original-model',messages='[ {"role":"user", "content":"synthetic preserved text"} ]',created='2025-01-01 01:02:03.000000',updated='2025-02-01 04:05:06.000000'))

async def original_rows(conn):
    rows=(await conn.execute(text('SELECT * FROM chat_history ORDER BY id'))).all()
    encoded=json.dumps([list(row) for row in rows],ensure_ascii=False,separators=(',',':'))
    return encoded,hashlib.sha256(encoded.encode()).hexdigest()

async def test_known_local_orphans_repair_fk_without_rewriting_originals(archive_db):
    engine,sessions=archive_db
    async with sessions() as session:
        session.add(User(id='owner',email='owner@example.com',password_hash=security.hash_password('Owner-synthetic123'),is_owner=False,token_version=0));await session.commit()
    async with engine.begin() as conn:
        await legacy_chat(conn,conversation='old-1');await legacy_chat(conn,conversation='old-2')
        before=await original_rows(conn)
        assert len((await conn.execute(text('PRAGMA foreign_key_check'))).all())==2
        await database._migrate_users(conn)
        await database._migrate_legacy_local_chats(conn)
        first_hash=(await conn.execute(text("SELECT password_hash FROM users WHERE id='local'"))).scalar_one()
        await database._migrate_users(conn);await database._migrate_legacy_local_chats(conn)
        assert await original_rows(conn)==before
        assert (await conn.execute(text('PRAGMA foreign_key_check'))).all()==[]
        principal=(await conn.execute(text("SELECT is_owner,is_active,password_hash,email FROM users WHERE id='local'"))).one()
        assert principal==(0,0,first_hash,'legacy-local@productscout.invalid')
        assert (await conn.execute(text("SELECT is_owner FROM users WHERE id='owner'"))).scalar_one()==1
        assert not security.verify_password('admin123',first_hash)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as http:
        token=security.create_access_token('local',token_version=0)
        assert (await http.get('/api/v1/auth/me',headers={'Authorization':'Bearer '+token})).status_code==401
        login=await http.post('/api/v1/auth/login',json={'email':'owner@example.com','password':'Owner-synthetic123'})
        headers={'Authorization':'Bearer '+login.json()['data']['access_token']}
        response=await http.post('/api/v1/chat-history/save',headers=headers,json={'messages':[{'role':'user','content':'new synthetic'}]})
        assert response.status_code==200,response.text
        conversation=response.json()['data']['conversation_id']
        async with sessions() as session:
            row=(await session.execute(text('SELECT user_id FROM chat_history WHERE conversation_id=:id'),{'id':conversation})).scalar_one()
            assert row=='owner'
        archived=await http.get('/api/v1/chat-history/old-1',headers=headers)
        assert archived.status_code==200 and archived.json()['data']['read_only'] is True
        assert (await http.post('/api/v1/chat-history/save',headers=headers,json={'conversation_id':'old-1','messages':[]})).status_code==409
        assert (await http.delete('/api/v1/chat-history/old-1',headers=headers)).status_code==409
        assert (await http.post('/api/v1/chat-history/save',json={'messages':[]})).status_code==401
    async with engine.connect() as conn:
        retained=(await conn.execute(text("SELECT * FROM chat_history WHERE conversation_id LIKE 'old-%' ORDER BY id"))).all()
        assert hashlib.sha256(json.dumps([list(row) for row in retained],ensure_ascii=False,separators=(',',':')).encode()).hexdigest()==before[1]

async def test_empty_database_stays_empty_and_unknown_orphan_is_not_repaired(archive_db):
    engine,_=archive_db
    async with engine.begin() as conn:
        await database._migrate_users(conn);await database._migrate_legacy_local_chats(conn)
        assert (await conn.execute(text('SELECT COUNT(*) FROM users'))).scalar_one()==0
        await legacy_chat(conn,user_id='unknown-owner')
        await database._migrate_legacy_local_chats(conn)
        assert (await conn.execute(text('SELECT COUNT(*) FROM users'))).scalar_one()==0
        assert len((await conn.execute(text('PRAGMA foreign_key_check'))).all())==1

async def test_archive_only_allows_first_real_owner_but_real_local_user_closes_bootstrap(archive_db):
    engine,_=archive_db
    async with engine.begin() as conn:
        await legacy_chat(conn);await database._migrate_legacy_local_chats(conn);await database._migrate_users(conn)
        assert (await conn.execute(text("SELECT is_owner FROM users WHERE id='local'"))).scalar_one()==0
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as http:
        assert (await http.get('/api/v1/auth/status')).json()['data']['registration_allowed'] is True
        response=await http.post('/api/v1/auth/register',json={'email':'first@example.com','password':'First-owner-synthetic123'})
        assert response.status_code==200,response.text
        assert response.json()['data']['user']['is_owner'] is True
        assert (await http.get('/api/v1/auth/status')).json()['data']['registration_allowed'] is False

async def test_existing_real_local_id_is_not_reclassified_or_excluded(archive_db):
    engine,sessions=archive_db
    async with sessions() as session:
        session.add(User(id='local',email='real@example.com',password_hash=security.hash_password('Real-owner-synthetic123'),is_active=True,is_owner=False,token_version=0));await session.commit()
    async with engine.begin() as conn:
        await database._migrate_users(conn);await database._migrate_legacy_local_chats(conn)
        assert (await conn.execute(text("SELECT email,is_active,is_owner FROM users WHERE id='local'"))).one()==('real@example.com',1,1)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as http:
        assert (await http.get('/api/v1/auth/status')).json()['data']['registration_allowed'] is False
        response=await http.post('/api/v1/auth/register',json={'email':'other@example.com','password':'Other-owner-synthetic123'})
        assert response.status_code==409
