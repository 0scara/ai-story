import json

from novel_r1 import creative, workflow
from test_milestones import book, chapter, formal
from test_r1 import get, post, setup


def test_story_knowledge_scopes_history_and_protects_early_manuscript(setup):
    _,client=setup
    project=post(client,"/projects",title="站钟",brief="门后的真相是旧钟实际是电台。").json()["id"]
    a,base=chapter(client,project,"门","车站里只有灯光。")
    b,_=chapter(client,project,"旧钟","车站里他们打开钟壳。")
    other,_=chapter(client,book(client),"别作","车站。")
    path=f"/projects/{project}/story-knowledge"
    secret={"title":"站钟的用途","truth":"秘密原稿：旧钟实际是电台；收信的是林青","reveal_at":b,
            "public_fact":"他们发现钟壳连接旧电台","reader_evidence":"他们打开钟壳","terms":["旧钟实际是电台"],
            "beliefs":[{"character":"林青","chapter_id":a,"state":"误解","perception":"钟走慢是因为天气"},
                       {"character":"林青","chapter_id":b,"state":"知道","perception":"钟壳连接旧电台"}]}
    assert client.put("/api/v1"+path,json={"base":0,"secrets":[dict(secret,reveal_at=other)]}).status_code==422
    assert client.put("/api/v1"+path,json={"base":0,"secrets":[secret]}).json()=={"revision":1}
    assert client.put("/api/v1"+path,json={"base":0,"secrets":[]}).status_code==409
    assert client.put("/api/v1/models/profile",json={"model":"fixture","max_output":1600}).is_success
    def plan(ch,key):
        response=post(client,f"/creative/chapters/{ch}/draft",target=200,request_key=key)
        assert response.is_success,response.text
        return json.loads(get(client,"/creative/"+response.json()["id"])["snapshot"]["messages"][1]["content"])
    early=plan(a,"knowledge-early-00001")
    assert "旧钟实际是电台" not in json.dumps(early,ensure_ascii=False)
    assert "秘密原稿" not in json.dumps(early,ensure_ascii=False)
    assert early["知情范围"]["读者在本章可知"]==[]
    assert early["知情范围"]["人物本章的认知"][0]["状态"]=="误解"
    early_bad=client.put("/api/v1/chapters/"+a,json={"base":base,"body":"车站里，旧钟实际是电台。"}).json()["id"]
    blocked=formal(client,a,early_bad,"knowledge-leak-00001")
    assert blocked.status_code==422 and "计划揭露前" in blocked.text
    safe=client.put("/api/v1/chapters/"+a,json={"base":early_bad,"body":"车站里只有灯光。"}).json()["id"]
    assert formal(client,a,safe,"knowledge-formal-00001").is_success
    later=plan(b,"knowledge-later-00001")
    assert later["知情范围"]["读者在本章可知"]==[{"信息":"他们发现钟壳连接旧电台","本章计划揭露":True,"前文已有正式原文证据":False}]
    assert later["知情范围"]["人物本章的认知"][0]["状态"]=="知道"
    assert "秘密原稿" not in json.dumps(later,ensure_ascii=False)
    assert "旧钟实际是电台" not in json.dumps(later,ensure_ascii=False)
    assert get(client,path)["verified"]==[]
    b_head=get(client,"/chapters/"+b)["head_id"]
    assert formal(client,b,b_head,"verify-reader-evidence-1").is_success
    assert get(client,path)["verified"]==[secret["title"]]
    assert client.put("/api/v1"+path,json={"base":1,"secrets":[]}).json()=={"revision":2}
    assert get(client,path+"?revision=1")["secrets"][0]["truth"]==secret["truth"]
    assert get(client,path)["secrets"]==[]


def test_knowledge_changes_invalidate_pending_drafts(setup,monkeypatch):
    db,client=setup
    project=book(client)
    key,_=chapter(client,project,"旧钟","车站里，钟停在了零点。")
    assert client.put("/api/v1/models/profile",json={"model":"fixture","max_output":1600}).is_success
    result=post(client,f"/creative/chapters/{key}/draft",target=80,request_key="knowledge-stale-001")
    job="/creative/"+result.json()["id"]
    post(client,job+"/actions",action="confirm")
    monkeypatch.setattr(creative,"generate",lambda *_:(json.dumps({"body":"车站里的钟没有再响。"*8}),{"elapsed_ms":1}))
    workflow.execute_next(db)
    assert get(client,job)["state"]=="review"
    path=f"/api/v1/projects/{project}/story-knowledge"
    assert client.put(path,json={"base":0,"secrets":[{"title":"钟声","truth":"钟被人取走了"}]}).is_success
    assert post(client,job+"/apply").status_code==409


def test_new_reveal_plan_flags_formal_chapter_and_blocks_export(setup):
    _,client=setup
    project=book(client)
    a,base=chapter(client,project,"一","车站里，旧钟实际是电台。")
    b,_=chapter(client,project,"二","车站的灯灭了。")
    assert formal(client,a,base,"formal-early-knowledge-001").is_success
    path=f"/api/v1/projects/{project}/story-knowledge"
    change={"title":"旧钟","truth":"旧钟实际是电台","reveal_at":b,
            "public_fact":"他们找到一台电台","terms":["旧钟实际是电台"]}
    assert client.put(path,json={"base":0,"secrets":[change]}).is_success
    assert get(client,f"/chapters/{a}/publication")["official"]["needs_review"]==1
    assert client.get(f"/api/v1/projects/{project}/export/txt").status_code==409


def test_long_draft_does_not_checkpoint_protected_text(setup,monkeypatch):
    from novel_r1 import long_draft

    db,client=setup
    project=book(client)
    key,_=chapter(client,project,"前夜","车站里只有灯光。")
    assert client.put(f"/api/v1/projects/{project}/story-knowledge",json={"base":0,"secrets":[
        {"title":"消息","truth":"天线藏在屋顶","terms":["天线藏在屋顶"]}
    ]}).is_success
    assert client.put("/api/v1/models/profile",json={"model":"fixture","max_output":1600}).is_success
    result=post(client,f"/creative/chapters/{key}/draft",target=900,request_key="knowledge-long-0001")
    job=result.json()["id"]
    assert post(client,f"/creative/{job}/actions",action="confirm").is_success
    calls=[]
    def generate(config,messages,schema):
        calls.append(messages)
        return json.dumps({"body":"他从车站的门边走过。"*24+"天线藏在屋顶。"}),{"elapsed_ms":4}
    monkeypatch.setattr(long_draft,"generate",generate)
    workflow.execute_next(db)
    workflow.execute_next(db)
    assert len(calls)==2 and all("天线藏在屋顶" not in str(call) for call in calls)
    with db.engine.connect() as connection:
        segment=connection.exec_driver_sql("SELECT body,overflow,error FROM draft_segments WHERE job_id=?",(job,)).one()
    assert segment[0] is None and segment[1] is None and "提前揭露" in segment[2]
