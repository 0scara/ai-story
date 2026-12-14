import json

from novel_r1 import research, workflow
from test_r1 import get, post, setup


def profile(client):
    assert client.put("/api/v1/models/profile", json={"model":"mock-local","max_output":1600}).is_success


def market_fixture(client):
    source = post(client,"/market/sources",platform="合成测试来源",chart="测试榜单",methodology="同口径排名",
                  url="https://example.com/books",license="测试集").json()["id"]
    entry = {"rank":3,"title":"潮汐","author":"测试作者","url":"https://example.com/book/tide","genre":"悬疑"}
    path = f"/market/sources/{source}/snapshots"
    assert post(client,path,captured="2025-01-01T10:00:00+08:00",entries=[entry]).is_success
    latest = post(client,path,captured="2025-01-02T10:00:00+08:00",entries=[{**entry,"rank":1}]).json()["id"]
    return source,latest


def test_market_report_uses_immutable_ranks_and_checks_model_evidence(setup,monkeypatch):
    db,client=setup
    profile(client)
    source,snapshot=market_fixture(client)
    payload={"source_id":source,"snapshot_id":snapshot,"question":"能验证哪些读者假设？","request_key":"research-market-001"}
    creation=post(client,"/research/market",**payload)
    assert creation.is_success,creation.text
    job=creation.json()["id"]
    assert post(client,"/research/market",**payload).json()["id"]==job
    assert post(client,"/research/market",**{**payload,"question":"换个问题"}).status_code==409
    path="/research/"+job
    locked=get(client,path)
    assert locked["market"]["count"]==1 and locked["market"]["compared"]==1
    assert locked["market"]["evidence"][0]["change"]==2
    assert post(client,path+"/actions",action="accept").status_code==409
    values=[]
    def read(config,msg,_schema):
        values.append(json.loads(msg[1]["content"]))
        evidence=[999] if len(values)==1 else [1]
        return json.dumps({"hypotheses":[{"kind":"读者需求","title":"待验证",
            "inference":"潮汐场景可能有吸引力","validation":"比较带有不同开场的两版试读","evidence":evidence}],
            "limitations":["只有一项作品可比较"]}),{"model":config.model,"elapsed_ms":13}
    monkeypatch.setattr(research,"generate",read)
    post(client,path+"/actions",action="confirm")
    workflow.execute_next(db)
    rejected=get(client,path)
    assert rejected["state"]=="queued" and "范围外" in rejected["steps"][0]["error"]
    workflow.execute_next(db)
    report=get(client,path)
    assert report["state"]=="review" and report["steps"][0]["attempts"]==2
    assert report["steps"][0]["output"]["data"]["hypotheses"][0]["evidence"]==[1]
    assert values[0]==values[1]
    assert post(client,path+"/actions",action="accept").json()["state"]=="done"


ORIGINAL="她接过那封未投递的信，把咖啡杯移到窗边。信封上没有收件人，只有站钟停摆的时间。巡夜的人在门口停了三秒，随后慢慢下楼。"


def sample(label,chapters=None):
    return {"title":label,"origin":"作者提供的原创测试文字", "permission":"原创或自有权利",
            "permission_note":"由测试作者原创", "genre":"悬疑",
            "chapters":chapters or [{"title":"第一章","body":ORIGINAL}]}


def test_corpus_dedup_partial_failure_and_reviewed_reusable_artifact(setup,monkeypatch):
    db,client=setup
    profile(client)
    other=sample("另一篇",[{"title":"另一章","body":"城里已经开始下雨，他用透明胶覆盖玻璃上的裂痕，但雨水仍在窗框里绕过一道木纹。屋檐下面的路灯慢慢亮了。"}])
    res=post(client,"/research/corpus",request_key="research-corpus-00001",title="同批次研究",
             sources=[sample("第一篇"),sample("重复篇"),other])
    assert res.is_success,res.text
    path="/research/"+res.json()["id"]
    assert post(client,path+"/methods",position=1,choice=0).status_code==409
    planned=get(client,path)
    assert planned["duplicates"]==["重复篇"] and len(planned["steps"])==2
    assert "body" not in planned["sources"][0]["chapters"][0]
    assert post(client,path+"/actions",action="confirm").is_success
    assert post(client,path+"/actions",action="pause").json()["state"]=="paused"
    assert post(client,path+"/actions",action="resume").json()["state"]=="queued"
    counts=[]
    def analyze(_,messages,__):
        references=json.loads(messages[1]["content"])["evidence"]
        text="".join(item["text"] for item in references)
        counts.append(text)
        evidence_id=2 if text==ORIGINAL else 60
        return json.dumps({"findings":[{"kind":"钩子","analysis":"借由信息缺口形成悬念","evidence_id":evidence_id}],
            "methods":[{"title":"反常物件设问","technique":"先设置日常物件，再让读者发现该物件缺失了一项应该存在的关键属性",
                       "conditions":"用于开头的行动场景","limitation":"不要连用多个相同设问","evidence_id":evidence_id}]}),{"elapsed_ms":18}
    monkeypatch.setattr(research,"generate",analyze)
    for _ in range(3):
        workflow.execute_next(db)
    result=get(client,path)
    assert result["state"]=="review" and result["coverage"]=={"done":1,"queued":0,"running":0,"failed":1}
    assert counts.count(ORIGINAL)==1
    asset=post(client,path+"/methods",position=1,choice=0).json()["id"]
    assert post(client,path+"/methods",position=1,choice=0).json()["id"]==asset
    candidate=get(client,"/knowledge/assets/"+asset)["current"]
    assert candidate["enabled"]==0
    assert "没有收件人" not in candidate["template"]
    assert "由测试作者原创" in candidate["license"]
    assert result["steps"][1]["output"] is None


def test_recovery_resumes_only_the_interrupted_section(setup,monkeypatch):
    db,client=setup
    profile(client)
    response=post(client,"/research/corpus",request_key="research-resume-00001",title="中断模拟",
                  sources=[sample("原创",[{"title":"第一段","body":ORIGINAL},{"title":"第二段","body":"雨越下越大，铁门在风中抖了片刻。她把随身的小手电照向地面，发现角落有一行被涂掉的编号。"}])])
    job=response.json()["id"]
    path="/research/"+job
    post(client,path+"/actions",action="confirm")
    def predict(_,messages,__):
        return json.dumps({"findings":[{"kind":"情节","analysis":"存在新的行动线索","evidence_id":1}],
                           "methods":[]}),{"elapsed_ms":2}
    monkeypatch.setattr(research,"generate",predict)
    workflow.execute_next(db)
    with db.write() as connection:
        connection.exec_driver_sql("UPDATE research_jobs SET state='running' WHERE id=?",(job,))
        connection.exec_driver_sql("""UPDATE research_steps SET state='running',attempts=1
            WHERE job_id=? AND position=2""",(job,))
        research.recover(connection)
    assert get(client,path)["state"]=="paused"
    post(client,path+"/actions",action="resume")
    workflow.execute_next(db)
    state=get(client,path)
    assert state["state"]=="review"
    assert [step["attempts"] for step in state["steps"]]==[1,2]


def test_dense_corpus_keeps_final_evidence_in_scope(setup,monkeypatch):
    db,client=setup
    profile(client)
    text="门开了。"*95+"结尾独有证据。"
    row=post(client,"/research/corpus",request_key="dense-research-0001",title="密集短句",
        sources=[sample("原创短句",[{"title":"合成样稿","body":text}])])
    assert row.is_success,row.text
    path="/research/"+row.json()["id"]
    received=[]
    def analyze(_,messages,__):
        evidence=json.loads(messages[1]["content"])["evidence"]
        received.append(evidence)
        return json.dumps({"findings":[{"kind":"钩子","analysis":"场景存在新的线索",
            "evidence_id":evidence[-1]["id"]}],"methods":[]}),{"elapsed_ms":4}
    monkeypatch.setattr(research,"generate",analyze)
    post(client,path+"/actions",action="confirm")
    for _ in range(3):
        workflow.execute_next(db)
    result=get(client,path)
    assert result["coverage"]["done"]==2
    assert max(map(len,received))==80
    assert result["steps"][-1]["output"]["data"]["findings"][0]["quote"]=="结尾独有证据。"
