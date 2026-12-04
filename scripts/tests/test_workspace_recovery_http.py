"""Replay a complete synthetic restore through the real owner and raw APIs.

The application runs in subprocesses over copied source with networking denied.
No live database, private config, .env, or application service is used.
"""
import importlib.util
import json
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).parents[2]
SPEC = importlib.util.spec_from_file_location("workspace_backup", ROOT / "scripts/workspace_backup.py")
backup = importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(backup)

PROGRAM = r'''
import asyncio,base64,json,os,sys,socket
from pathlib import Path
from datetime import datetime,timezone,timedelta
work=Path(sys.argv[1]); mode=sys.argv[2]; state_file=Path(sys.argv[3])
os.chdir(work/'backend');sys.path.insert(0,str(work/'backend'))
original_connect=socket.socket.connect
def denied(self,address):
    if self.family in (socket.AF_INET,socket.AF_INET6): raise OSError('Offline restore verification')
    return original_connect(self,address)
socket.socket.connect=denied
socket.getaddrinfo=lambda *args,**kwargs: (_ for _ in ()).throw(OSError('Offline DNS disabled'))
import httpx
from app.main import app
from app.core.database import init_db,engine
from app.services.candidate_project_service import candidate_project_store
from app.services.market_import_service import market_import_store
from app.services.opportunity_explorer_service import parse_opportunity_explorer_report
from app.services.amazon_official_evidence_service import amazon_official_evidence_service

async def main():
    await init_db()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
        if mode=='create':
            response=await client.post('/api/v1/auth/register',json={'email':'restore@example.com','password':'RestoreTest-Only-93!','display_name':'Synthetic owner'})
            assert response.status_code==200,response.status_code
            token=response.json()['data']['access_token']
            project=candidate_project_store.create({'keyword':'water bottle','target_market':'US','name':'Restore fixture'})
            csv=b'keyword,search_volume,period\nwater bottle,10,2026-10\n'
            market=market_import_store.commit(csv,filename='traffic.csv',import_type='traffic_keywords',keyword='water bottle',report_date=datetime.now(timezone.utc).isoformat(),data_mode='observed',source_reference='synthetic recovery fixture')['record']
            oe=(b'Niche ID,Niche Name,Search Term,Search Volume,Search Volume Growth,Conversion Rate,Product Count,Competition Saturation,Unmet Demand,AI Summary,Report Date,ASIN,Browse Node ID\n'
                b'N-1,Insulated Bottle,water bottle,12000,18%,8%,420,62%,leak proof lid,fixture,2026-07-20,B012345678,12345\n')
            parsed=parse_opportunity_explorer_report(oe,filename='opportunity.csv',project_id=project['project_id'],marketplace='US')
            project=candidate_project_store.add_opportunity_explorer_snapshot(project['project_id'],parsed,expected_revision=project['revision'])
            now=datetime.now(timezone.utc)
            amazon_official_evidence_service._set_cache('catalog|default|US|fixture|synthetic',{'value':{'synthetic':True},'cached_at':now.isoformat(),'cache_expires_at':(now+timedelta(days=1)).isoformat()})
            state={'project_id':project['project_id'],'snapshot_id':parsed['snapshot_id'],'import_id':market['import_id'],
                   'token':token,'market_bytes':base64.b64encode(csv).decode(),'oe_bytes':base64.b64encode(oe).decode()}
            state_file.write_text(json.dumps(state));os.chmod(state_file,0o600)
            print(json.dumps({'created':True,'real_owner':True}))
        else:
            state=json.loads(state_file.read_text()); headers={'Authorization':'Bearer '+state['token']}
            assert (await client.get('/api/v1/auth/me',headers=headers)).status_code==200
            assert amazon_official_evidence_service._get_cache('catalog|default|US|fixture|synthetic')=={'synthetic':True}
            login=await client.post('/api/v1/auth/login',json={'email':'restore@example.com','password':'RestoreTest-Only-93!'})
            assert login.status_code==200
            paths=[('/api/v1/import/market/'+state['import_id']+'/raw','market_bytes'),
                   ('/api/v1/candidates/'+state['project_id']+'/opportunity-explorer/'+state['snapshot_id']+'/raw','oe_bytes')]
            for path,key in paths:
                assert (await client.get(path)).status_code==401
                response=await client.get(path,headers=headers)
                assert response.status_code==200,(path,response.status_code)
                assert response.content==base64.b64decode(state[key])
            print(json.dumps({'restored_owner_login':True,'previous_jwt_still_valid':True,'official_cache_preserved':True,'market_original_200':True,'oe_original_200':True,'anonymous_401':True,'external_requests':0}))
    await engine.dispose()
asyncio.run(main())
'''


class WorkspaceRecoveryHTTPTests(unittest.TestCase):
    def test_restored_owner_jwt_and_original_downloads_use_isolated_copies(self):
        with tempfile.TemporaryDirectory(prefix="productscout-recovery-http-") as directory:
            tmp = Path(directory); source = tmp / "source"; state = tmp / "fixture-state.json"
            verifier = runpy.run_path(str(ROOT / "scripts/verify_local.py"))
            verifier["copy_item"](ROOT / "backend/app", source / "backend/app")
            verifier["copy_item"](ROOT / "VERSION", source / "VERSION")
            private = source / "backend/data/private"; private.mkdir(parents=True, mode=0o700)
            keys = private / "api_keys.json"; keys.write_text('{"amazon_sp":{"disabled":true}}'); keys.chmod(0o600)
            env = verifier["environment"](tmp)
            env.update({"SELECTION_DB_PATH": str(source / "backend/data/selection.sqlite3"),
                        "DATABASE_URL": "sqlite+aiosqlite:///" + str(source / "backend/product_scout.db"),
                        "CREDENTIAL_STORE_PATH": str(keys), "JWT_SECRET_PATH": str(private / "jwt_secret")})
            runner = tmp / "runner.py"; runner.write_text(PROGRAM)
            command = [verifier["python_for"](ROOT, backend=True), str(runner), str(source)]
            created = subprocess.run(command + ["create", str(state)], env=env, capture_output=True, text=True)
            self.assertEqual(created.returncode, 0, created.stderr[-3000:])
            package = tmp / "backup"; restored = tmp / "restored"
            backup.create_workspace_backup(source, package)
            outcome = backup.restore_workspace_backup(package, restored)
            for folder in (source / "data/market_imports", source / "data/opportunity_explorer"):
                for path in folder.rglob("*"):
                    if path.is_file(): path.unlink()
            (source / "data/amazon_official_cache.db").unlink()
            # Code is supplied separately, as in a disaster restore. Defaults
            # now point at restored/data and restored/backend/data as well.
            verifier["copy_item"](source / "backend/app", restored / "backend/app")
            verifier["copy_item"](source / "VERSION", restored / "VERSION")
            env.update(outcome["environment"])
            replay = subprocess.run([command[0], str(runner), str(restored), "read", str(state)], env=env, capture_output=True, text=True)
            self.assertEqual(replay.returncode, 0, replay.stderr[-3000:])
            self.assertIn('"market_original_200": true', replay.stdout)
            self.assertIn('"oe_original_200": true', replay.stdout)


if __name__ == "__main__": unittest.main()
