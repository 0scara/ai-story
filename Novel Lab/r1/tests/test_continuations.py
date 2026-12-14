import json

from novel_r1 import creative, workflow
from test_r1 import get, post, setup
from test_milestones import book, chapter, formal


def configure(client):
    assert client.put("/api/v1/models/profile", json={"model":"fixture","context":12288,"max_output":1200}).is_success


def audit_response(quote):
    return {"summary":"存在待修改的问题","issues":[{"severity":"阻断","issue":"叙事与合同不一致",
            "evidence":quote,"fix":"改为人物主动记录时间"}],"facts":[]}


def test_linked_repair_respects_budget_and_rechecks_working_version(setup,monkeypatch):
    db,client=setup
    configure(client)
    project=book(client)
    chapter_id,original=chapter(client,project,"车站","车站里，林青把挂钟扔了。\n还有一行不应改动。")
    audits=iter([audit_response("把挂钟扔了"),audit_response("把时间写错了"),audit_response("忘了填写时间")])
    drafts=iter(["车站里，林青把时间写错了。","车站里，林青忘了填写时间。"])
    monkeypatch.setattr(creative,"generate",lambda *_:(json.dumps(next(audits)),{"model":"fixture","elapsed_ms":12}))
    monkeypatch.setattr(workflow,"generate",lambda *_:(json.dumps({"replacement":next(drafts),"reason":"保留段落外文本"}),
                                                          {"model":"fixture","elapsed_ms":2}))
    initial=post(client,f"/creative/chapters/{chapter_id}/audit",request_key="initial-audit-0001").json()["id"]
    post(client,f"/creative/{initial}/actions",action="confirm")
    workflow.execute_next(db)
    repair=f"/chapters/{chapter_id}/audit-repair"
    for i in range(2):
        params={"audit_id":initial,"issue_index":0,"request_key":f"audit-repair-0000{i}"}
        response=post(client,repair,**params)
        assert response.is_success,response.text
        task=response.json()["id"]
        assert post(client,repair,**params).json()["id"]==task
        path="/tasks/"+task
        assert get(client,path)["repair"]["round"]==i+1
        post(client,path+"/actions",action="confirm")
        workflow.execute_next(db)
        assert get(client,path)["state"]=="review"
        approved=post(client,path+"/decision",accept=True)
        assert approved.is_success,approved.text
        assert post(client,path+"/decision",accept=True).json()==approved.json()
        initial=get(client,path)["repair"]["post_audit_id"]
        assert get(client,f"/creative/{initial}")["state"]=="queued"
        before=get(client,f"/chapters/{chapter_id}")
        assert before["current"]["body"].endswith("还有一行不应改动。")
        assert before["head_id"]!=original
        workflow.execute_next(db)
        assert get(client,f"/chapters/{chapter_id}/publication")["audit"]["job_id"]==initial
    limit=post(client,repair,audit_id=initial,issue_index=0,request_key="audit-repair-third")
    assert limit.status_code==409 and "两轮" in limit.text
    assert get(client,f"/chapters/{chapter_id}/publication")["official"] is None


def test_roll_appends_only_after_a_matching_formal_baseline(setup,monkeypatch):
    db,client=setup
    configure(client)
    project=book(client,"旧车站")
    chapter_id,original=chapter(client,project,"已完成","车站里，时钟指向零点。")
    path=f"/creative/projects/{project}/roll"
    args={"goal":"延续已经停摆的夜班叙事","target":1600,"chapters":2}
    assert post(client,path,**args,request_key="rolling-test-0001").status_code==409
    assert formal(client,chapter_id,original,"formal-rolling-00001",
                  facts=[{"key":"站钟","value":"停在零点","evidence":"时钟指向零点"}]).is_success
    output={"title":"新故事弧","premise":"转向车站的第二个秘密","chapters":[
        {"title":f"新章 {i}","pov":"第三人称","setting":"深夜","goal":"继续追查",
         "emotion":"悬疑","ending":"找到线索"} for i in range(2)]}
    monkeypatch.setattr(creative,"generate",lambda *_:(json.dumps(output),{"model":"fixture","elapsed_ms":2}))
    key=post(client,path,**args,request_key="rolling-test-0001").json()["id"]
    current=get(client,"/creative/"+key)
    assert current["snapshot"]["data"]["rolling"]["facts"][0]["value"]=="停在零点"
    post(client,f"/creative/{key}/actions",action="confirm")
    workflow.execute_next(db)
    assert client.put("/api/v1/projects/"+project,json={"base":1,"title":"原作新标题"}).is_success
    assert post(client,f"/creative/{key}/apply").status_code==409
    assert len(get(client,f"/projects/{project}/chapters"))==1
    new=post(client,path,**args,request_key="rolling-test-0002").json()["id"]
    post(client,f"/creative/{new}/actions",action="confirm")
    workflow.execute_next(db)
    assert post(client,f"/creative/{new}/apply").json()["project"]==project
    assert post(client,f"/creative/{new}/apply").json()["project"]==project
    chapters=get(client,f"/projects/{project}/chapters")
    assert chapters[0]["id"]==chapter_id and chapters[0]["head_id"]==original
    assert [row["planned_characters"] for row in chapters[1:]]==[800,800]
    assert get(client,f"/projects/{project}")["title"]=="原作新标题"
    arc=get(client,f"/creative/projects/{project}/arcs")[0]
    assert (arc["start_position"],arc["end_position"])==(2,3)


def test_cancelled_unexecuted_repair_leaves_budget_and_recheck_blocks_commit(setup,monkeypatch):
    from novel_r1.db import Problem

    db,client=setup
    configure(client)
    project=book(client)
    chapter_id,base=chapter(client,project,"保留版本","林青在车站误扔了挂钟。\n另一段保持原样。")
    monkeypatch.setattr(creative,"generate",lambda *_:(json.dumps(audit_response("误扔了挂钟")),{"elapsed_ms":2}))
    initial=post(client,f"/creative/chapters/{chapter_id}/audit",request_key="audit-recheck-over").json()["id"]
    post(client,f"/creative/{initial}/actions",action="confirm")
    workflow.execute_next(db)
    repair_path=f"/chapters/{chapter_id}/audit-repair"
    for i in range(3):
        row=post(client,repair_path,audit_id=initial,issue_index=0,request_key=f"repair-unexecuted-{i}")
        assert row.is_success,row.text
        path="/tasks/"+row.json()["id"]
        assert get(client,path)["repair"]["round"]==1
        if i<2:
            post(client,path+"/actions",action="cancel")
    monkeypatch.setattr(workflow,"generate",lambda *_:(json.dumps({"replacement":"林青将车站的挂钟搬到窗边。",
        "reason":"保留旧物"}),{"elapsed_ms":2}))
    post(client,path+"/actions",action="confirm")
    workflow.execute_next(db)
    with monkeypatch.context() as patch:
        def over_budget(*_):
            raise Problem(422,"审稿超出上下文预算")
        patch.setattr(creative,"new_audit",over_budget)
        reply=post(client,path+"/decision",accept=True)
    assert reply.is_success and reply.json()["version"]!=base
    publication=get(client,f"/chapters/{chapter_id}/publication")
    assert publication["issues"]==["定向修订后的工作稿需完成复审"]
    assert get(client,path)["state"]=="done"
    assert get(client,f"/chapters/{chapter_id}")["current"]["body"].endswith("另一段保持原样。")


def test_author_guidance_is_scoped_and_pinned(setup):
    _,client=setup
    configure(client)
    project=book(client)
    chapter_id,base=chapter(client,project,"夜车","雨下了很久。")
    profile="/api/v1/author/profile"
    global_={"base":0,"mode":"apply","guidance":"少写副词","source":"作者确认"}
    assert client.put(profile,json=global_).json()=={"revision":1}
    assert client.put(profile,json=global_).status_code==409
    assert get(client,"/author/profile?project_id="+project)["active"]["scope"]=="global"
    local={**global_,"project_id":project,"guidance":"保留雨声"}
    assert client.put(profile,json=local).json()=={"revision":1}
    draft=post(client,f"/creative/chapters/{chapter_id}/draft",target=120,request_key="author-draft-pin").json()["id"]
    assert client.put(profile,json={**local,"base":1,"mode":"off","guidance":""}).is_success
    assert get(client,"/author/profile?project_id="+project)["active"] is None
    assert get(client,"/creative/"+draft)["snapshot"]["data"]["author_profile"]["guidance"]=="保留雨声"
    assert client.put(profile,json={**local,"base":2,"mode":"inherit","guidance":""}).is_success
    assert get(client,"/author/profile?project_id="+project)["active"]["guidance"]=="少写副词"


def test_sandbox_can_select_or_restart_independent_branches(setup,monkeypatch):
    db,client=setup
    configure(client)
    project=book(client,"停摆之夜")
    chapter_id,base=chapter(client,project,"旧钟","车站里，钟指向零点。")
    assert formal(client,chapter_id,base,"formal-sandbox-0001").is_success
    endpoint=f"/creative/projects/{project}/sandbox"
    plan=post(client,endpoint,goal="模拟三种后续",target=1200,chapters=2,request_key="sandbox-branch-test-0001")
    assert plan.is_success,plan.text
    sandbox="/creative/"+plan.json()["id"]
    items=[{"title":f"后续{i}","hook":f"钩子{i}","protagonist":"原人物","conflict":"找到旧线索",
        "ending":"解释钟声","rationale":"延续前文","evidence_ranks":[]} for i in range(1,4)]
    monkeypatch.setattr(creative,"generate",lambda *_:(json.dumps({"candidates":items}),{"elapsed_ms":2}))
    assert post(client,sandbox+"/actions",action="confirm").is_success
    workflow.execute_next(db)
    first=post(client,sandbox+"/choose",candidate=1).json()["id"]
    second=post(client,sandbox+"/choose",candidate=2).json()["id"]
    assert first!=second
    assert post(client,sandbox+"/choose",candidate=1).json()["id"]==first
    assert post(client,f"/creative/{first}/actions",action="cancel").is_success
    restarted=post(client,sandbox+"/choose",candidate=1).json()["id"]
    assert restarted not in (first,second)
    assert get(client,sandbox)["state"]=="review"
    assert get(client,f"/projects/{project}/chapters")[0]["head_id"]==base
