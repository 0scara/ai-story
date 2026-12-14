import json

from novel_r1 import creative, workflow
from test_milestones import book, chapter
from test_r1 import get, post, setup


def test_report_cites_audits_and_proposals_without_imputing_costs(setup,monkeypatch):
    db,client=setup
    assert client.put("/api/v1/models/profile",json={"model":"fixture","max_output":1600}).is_success
    project=book(client)
    other=book(client)
    chapter_id,base=chapter(client,project,"站台","车站的挂钟已经停了很久。")
    monkeypatch.setattr(creative,"generate",lambda *_:(json.dumps({"summary":"审稿",
        "issues":[{"severity":"一般","issue":"信息重复","evidence":"已经停了很久","fix":"核对表达"}],
        "facts":[]}),{"elapsed_ms":25,"output_tokens":35,"input_tokens":None}))
    audit=post(client,f"/creative/chapters/{chapter_id}/audit",request_key="retro-audit-test-001").json()["id"]
    post(client,f"/creative/{audit}/actions",action="confirm")
    workflow.execute_next(db)
    monkeypatch.setattr(workflow,"generate",lambda *_:(json.dumps({
        "replacement":"车站的挂钟不再发出声响。","reason":"调整表达"}),{"elapsed_ms":10,"output_tokens":15}))
    for i in range(3):
        response=post(client,"/tasks",chapter_id=chapter_id,base_id=base,paragraph=0,
                      instruction="照顾人物语气",request_key=f"retro-rewrite-task-{i}")
        task=response.json()["id"]
        post(client,f"/tasks/{task}/actions",action="confirm")
        workflow.execute_next(db)
        assert post(client,f"/tasks/{task}/decision",accept=False).is_success
    report=get(client,f"/projects/{project}/retrospective")
    obs=report["observations"]
    assert obs["audit_runs"]==1 and obs["findings"]=={"一般":1}
    assert obs["rewrite_decisions"]=={"rejected":3}
    assert obs["usage"]["input_tokens"]=={"reported":0,"sum":None}
    assert obs["usage"]["output_tokens"]=={"reported":4,"sum":80}
    assert obs["usage"]["elapsed_ms"]["sum"]==55
    assert report["sources"]["audits"][0]["job_id"]==audit
    assert report["sources"]["audits"][0]["version_id"]==base
    assert len(report["hypotheses"])==1
    assert get(client,f"/projects/{other}/retrospective")["observations"]["outputs"]==0


def test_report_traces_preproject_handoffs_and_partial_segments(setup):
    db,client=setup
    project=book(client)
    chapter_id,_=chapter(client,project,"站台","车站的挂钟停了。")
    with db.write() as c:
        sql="""INSERT INTO creative_jobs
            (id,request_key,fingerprint,kind,title,project_id,chapter_id,state,snapshot,output,accepted,created,updated)
            VALUES(?,?,?,?,?,?,?,?,'{}',?,?,'2025-01-01','2025-01-01')"""
        def output(data,elapsed):
            return json.dumps({"data":data,"model_result":{"elapsed_ms":elapsed}})
        c.exec_driver_sql(sql,("intake","key1","f","package","目标",None,None,"done",
                              output({"goal_preview":{}},40),'{"idea_job":"idea"}'))
        c.exec_driver_sql(sql,("idea","key2","f","ideas","创意",None,None,"done",
                              output({},30),'{"outline_job":"outline"}'))
        c.exec_driver_sql(sql,("outline","key3","f","outline","章纲",project,None,"done",output({},30),None))
        c.exec_driver_sql(sql,("draft","key4","f","draft","草稿",project,chapter_id,"paused",None,None))
        c.exec_driver_sql("""INSERT INTO draft_segments(job_id,position,attempts,target,body,result)
            VALUES('draft',1,1,300,'独立测试片段','{"elapsed_ms":50}')""")
    report=get(client,f"/projects/{project}/retrospective")
    usage=report["observations"]["usage"]["elapsed_ms"]
    assert usage=={"reported":4,"sum":150}
    assert {x["kind"] for x in report["sources"]["outputs"]}=={"goal","ideas","outline","draft-segment"}
    with db.write() as c:
        c.exec_driver_sql("""UPDATE creative_jobs SET state='review',output=? WHERE id='draft'""",
                          ('{"data":{"body":"测试整章"},"model_result":{"elapsed_ms":null,"segments":1}}',))
    sealed=get(client,f"/projects/{project}/retrospective")
    assert sealed["observations"]["usage"]["elapsed_ms"]==usage

