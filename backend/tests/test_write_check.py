from test_candidate_decision_gate import client, post, create_project
import pytest


@pytest.mark.parametrize("kind,values,change", [
    ("tasks", {"title":"核对报价"}, {"title":"修改后"}),
    ("execution-records", {"type":"SAMPLE","notes":"测试","data":{"step":"SAMPLE","reference":"S1","result":"passed"}}, {"notes":"不同"}),
])
async def test_lookup_does_not_mutate_and_checks_body_and_revision(client,kind,values,change):
    path,p=await create_project(client)
    body=dict(values,request_id="receipt-1")
    async def check(payload):
        response=await client.post(path+"/write-check",json=dict(kind=kind,original_revision=p["revision"],payload=payload))
        assert response.status_code==200
        return response.json()["data"]["status"]
    assert await check(body)=="absent"
    saved=await post(client,path+"/"+kind,body)
    assert await check(body)=="committed"
    assert await check(dict(body,**change))=="conflict"
    assert await check(dict(body,request_id="unknown"))=="changed"
    stale=await client.post(path+"/"+kind,json=body,headers={"If-Match":str(p["revision"])})
    assert stale.status_code==409
    assert (await client.get(path)).json()["data"]["revision"]==saved["revision"]==p["revision"]+1


async def test_existing_task_does_not_invite_a_repeat(client):
    path,_ = await create_project(client)
    body = {"request_id":"first","action_key":"gate:supply","title":"quote"}
    p = await post(client,path+"/tasks",body)
    r = await client.post(path+"/write-check",json={"kind":"tasks","original_revision":p["revision"],
                                                   "payload":dict(body,request_id="new")})
    assert r.json()["data"]["status"]=="existing"
    assert r.json()["data"]["record_id"]==p["tasks"][0]["task_id"]
