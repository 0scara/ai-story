import json

from novel_r1 import creative, workflow
from test_milestones import book
from test_r1 import get, post, setup

CANDIDATE={"pov":"第三人称，靠近林青","setting":"旧站的候车室","goal":"把废弃车票递给巡夜人",
           "information":"票面时间是午夜","emotion":"不安","foreshadowing":"站钟停止","ending":"林青看清票面的字",
           "required":["凭空生成的词"],"forbidden":[]}


def test_generate_then_edit_contract_without_mutating_manuscript(setup,monkeypatch):
    db,client=setup
    project=book(client)
    first=post(client,f"/projects/{project}/chapters",title="旧站").json()["id"]
    second=post(client,f"/projects/{project}/chapters",title="车票").json()["id"]
    first_path="/chapters/"+first
    base=get(client,first_path)["head_id"]
    stored=client.put("/api/v1"+first_path,json={"base":base,"body":"林青站在车站，望着手里的旧车票。"}).json()["id"]
    profile={"model":"fixture","max_output":1600}
    assert client.put("/api/v1/models/bindings",json={"project_id":project,"role":"主笔","config":profile}).is_success
    monkeypatch.setattr(creative,"generate",lambda *args:(json.dumps(CANDIDATE),{"elapsed_ms":3}))
    path=f"/creative{first_path}/contract-plan"
    row=post(client,path,request_key="contract-extract-001")
    assert row.is_success,row.text
    job="/creative/"+row.json()["id"]
    assert post(client,path,request_key="contract-extract-001").json()==row.json()
    assert get(client,job)["snapshot"]["data"]["chapter_contract"]["body"].startswith("林青")
    assert post(client,job+"/accept-contract",base=0,**CANDIDATE).status_code==409
    assert get(client,first_path+"/publication")["contract"] is None
    post(client,job+"/actions",action="confirm")
    workflow.execute_next(db)
    report=get(client,job)
    assert report["state"]=="review"
    assert report["output"]["data"]["contract_preview"]["required"]==[]
    assert get(client,first_path+"/publication")["contract"] is None
    confirmed={**report["output"]["data"]["contract_preview"],"goal":"核对票面文字","base":0}
    assert post(client,job+"/accept-contract",**confirmed).json()=={"revision":1}
    assert post(client,job+"/accept-contract",**confirmed).json()=={"revision":1}
    publication=get(client,first_path+"/publication")
    assert publication["contract"]["content"]["goal"]=="核对票面文字"
    assert publication["official"] is None and publication["head"]==stored
    nxt=post(client,f"/creative/chapters/{second}/contract-plan",request_key="contract-blank-001",hint="追查车票来源")
    assert nxt.is_success,nxt.text
    job="/creative/"+nxt.json()["id"]
    snapshot=get(client,job)["snapshot"]["data"]["chapter_contract"]
    assert snapshot["body"]=="" and snapshot["signature"]["previous"]["status"]=="未定稿工作稿"
    assert "旧车票" in snapshot["previous_ending"] and snapshot["hint"]=="追查车票来源"
    post(client,job+"/actions",action="confirm")
    workflow.execute_next(db)
    assert client.put("/api/v1"+first_path,json={"base":stored,"body":"她整理了车站里的散页。"}).is_success
    assert post(client,job+"/accept-contract",**confirmed).status_code==409
    assert get(client,f"/chapters/{second}/publication")["contract"] is None


def test_working_context_supports_draft_but_preserves_formal_gate(setup,monkeypatch):
    from test_milestones import chapter, formal

    db,client=setup
    project=book(client)
    previous,head=chapter(client,project,"前文","车站只剩一盏灯。")
    following,_=chapter(client,project,"后文","")
    route=f"/creative/chapters/{following}/draft"
    data={"target":180,"request_key":"working-context-001","local_model":"fixture"}
    assert post(client,route,**data).status_code==409
    monkeypatch.setattr(creative,"generate",lambda *_:(json.dumps({"body":"车站里的灯突然暗了。"*12}),{"elapsed_ms":3}))
    def generate(key):
        response=post(client,route,**dict(data,request_key=key,use_working_context=True))
        assert response.is_success,response.text
        path="/creative/"+response.json()["id"]
        assert get(client,path)["snapshot"]["data"]["working_context"][0]["status"]=="工作稿"
        assert post(client,path+"/actions",action="confirm").is_success
        workflow.execute_next(db)
        return path
    first=generate("working-context-001")
    assert client.put(f"/api/v1/chapters/{previous}",json={"base":head,"body":"车站里的灯还亮着。"}).is_success
    assert post(client,first+"/apply").status_code==409
    second=generate("working-context-002")
    saved=post(client,second+"/apply")
    assert saved.is_success,saved.text
    assert formal(client,following,saved.json()["version"],"working-formal-001").status_code==422
