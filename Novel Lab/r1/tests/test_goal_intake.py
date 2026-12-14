import json

from novel_r1 import creative, workflow
from test_r1 import get, post, setup


def test_goal_intake_reveals_defaults_requires_approval_and_locks_preview_scope(setup,monkeypatch):
    db,client=setup
    assert client.put("/api/v1/models/profile",json={"model":"fixture","max_output":1600}).is_success
    request={"request_key":"goal-test-request-01","description":"写悬疑短篇，自动发布到外站，不出现超自然设定。"}
    response=post(client,"/creative/goal-intake",**request)
    assert response.is_success,response.text
    key=response.json()["id"]
    assert post(client,"/creative/goal-intake",**request).json()=={"id":key}
    assert post(client,"/creative/goal-intake",**dict(request,description="改做另一种小说")).status_code==409
    route="/creative/"+key
    final={"title":"停站","objective":"失去列车线索后重新调查","platform":"外站",
           "genre":"悬疑","target":1800,"chapters":2,"mode":"仅预览候选",
           "constraints":"不出现超自然设定","local_only":True}
    assert post(client,route+"/accept-goal",**final).status_code==409
    reading={"title":None,"objective":"写悬疑短篇","platform":None,"genre":"悬疑","target":None,
             "chapters":None,"mode":"全自动","constraints":"不出现超自然设定","external_request":"向外站发布"}
    items=[{"title":f"候选 {i}","hook":f"钩子 {i}","protagonist":"夜班站员","conflict":"车次消失",
            "ending":"找到记录","rationale":"写日常悬疑","evidence_ranks":[]} for i in range(3)]
    def provider(_,messages,schema):
        return json.dumps(reading if "objective" in schema["properties"] else {"candidates":items}),{"elapsed_ms":4}
    monkeypatch.setattr(creative,"generate",provider)
    post(client,route+"/actions",action="confirm")
    workflow.execute_next(db)
    result=get(client,route)
    assert result["state"]=="review"
    preview=result["output"]["data"]["goal_preview"]
    assert preview["target"]==20000 and preview["genre"]=="悬疑"
    assert set(preview["default_fields"])=={"title","platform","target","chapters"}
    assert preview["requested_mode"]=="全自动" and preview["external_request"]=="向外站发布"
    assert post(client,route+"/apply").status_code==422
    assert post(client,route+"/accept-goal",**dict(final,local_only=False)).status_code==422
    assert post(client,route+"/accept-goal",**dict(final,target=30000,chapters=2)).status_code==422
    approval=post(client,route+"/accept-goal",**final)
    assert approval.is_success,approval.text
    idea="/creative/"+approval.json()["id"]
    assert post(client,route+"/accept-goal",**final).json()==approval.json()
    assert post(client,route+"/accept-goal",**dict(final,chapters=3)).status_code==409
    idea_job=get(client,idea)
    assert idea_job["state"]=="plan"
    assert idea_job["snapshot"]["data"]["confirmed_goal"]==final
    post(client,idea+"/actions",action="confirm")
    workflow.execute_next(db)
    assert get(client,idea)["state"]=="done"
    assert post(client,idea+"/choose",candidate=1).status_code==409
    assert get(client,"/projects")==[]
