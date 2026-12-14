import io
import json
from zipfile import ZipFile

from novel_r1 import creative, workflow
from test_milestones import book, chapter, formal
from test_r1 import get, post, setup


def test_blocking_issues_stay_blocking_and_open_debt_survives_export(setup,monkeypatch):
    db,client=setup
    assert client.put("/api/v1/models/profile",json={"model":"fixture","max_output":1600}).is_success
    project=book(client)
    first,head=chapter(client,project,"站牌","车站的灯亮着。他望着站牌看了几眼。")
    second,second_head=chapter(client,project,"午夜","车站里响起午夜的钟声。")
    foreign,_=chapter(client,book(client),"另一作品","车站。")
    issues=[{"severity":"阻断","issue":"关键矛盾","evidence":"车站的灯亮着","fix":"核对设定"},
            {"severity":"一般","issue":"节奏稍慢","evidence":"望着站牌看了几眼","fix":"压缩重复动作"}]
    package={"title":"旧站午夜","summary":"午夜车站的旧事","description":"一个人与站牌的故事",
             "tags":["悬疑","短篇"],"recommendation":"重读午夜","cover_brief":"只有路灯"}
    def provider(_,messages,schema):
        return json.dumps({"summary":"审读","issues":issues,"facts":[]} if "issues" in schema["properties"]
                          else package),{"elapsed_ms":4}
    monkeypatch.setattr(creative,"generate",provider)
    audit=post(client,f"/creative/chapters/{first}/audit",request_key="quality-audit-0001").json()["id"]
    post(client,f"/creative/{audit}/actions",action="confirm")
    workflow.execute_next(db)
    path=f"/chapters/{first}/quality-debt"
    args={"audit_id":audit,"issue_index":1,"due_chapter_id":second,"note":"等第二章确认整体节奏"}
    assert post(client,path,**dict(args,issue_index=0)).status_code==422
    assert post(client,path,**dict(args,due_chapter_id=foreign)).status_code==404
    created=post(client,path,**args)
    assert created.is_success,created.text
    key=created.json()["id"]
    assert post(client,path,**args).json()=={"id":key}
    assert formal(client,first,head,"quality-blocked-0001").status_code==422
    board=f"/projects/{project}/quality-debt"
    assert get(client,board)[0]["state"]=="待处理"
    put="/api/v1"+board+"/"+key
    assert client.put(put,json={"base":1,"state":"已修复","note":"未改正文"}).status_code==422
    assert client.put(put,json={"base":1,"state":"处理中","note":"已重新检查场景"}).json()=={"revision":2}
    assert client.put(put,json={"base":1,"state":"已接受","note":"旧版本"}).status_code==409
    current=client.put(f"/api/v1/chapters/{first}",json={"base":head,"body":"车站只亮一盏灯。他仰头看站牌。"}).json()["id"]
    assert formal(client,first,current,"quality-formal-0001").status_code==422
    issues.clear()
    recheck=post(client,f"/creative/chapters/{first}/audit",request_key="quality-recheck-001").json()["id"]
    post(client,f"/creative/{recheck}/actions",action="confirm")
    workflow.execute_next(db)
    assert formal(client,first,current,"quality-formal-0001").is_success
    assert formal(client,second,second_head,"quality-formal-0002").is_success
    assert get(client,board)[0]["due_reached"]==1
    pack=post(client,f"/creative/projects/{project}/package",request_key="quality-package-001").json()["id"]
    post(client,f"/creative/{pack}/actions",action="confirm")
    workflow.execute_next(db)
    assert post(client,f"/creative/{pack}/apply").is_success
    def release():
        reply=client.get(f"/api/v1/projects/{project}/release.zip")
        assert reply.is_success,reply.text if not reply.is_success else ""
        return ZipFile(io.BytesIO(reply.content))
    with release() as bundle:
        report=bundle.read("质量复核.md").decode()
        assert "节奏稍慢" in report and "关键矛盾" not in report
    assert client.put(put,json={"base":2,"state":"已修复","note":"压缩了动作并重新核对"}).is_success
    assert [item["state"] for item in get(client,board)[0]["history"]]==["已修复","处理中","待处理"]
    with release() as bundle:
        assert "质量复核.md" not in bundle.namelist()
    restored=post(client,f"/chapters/{first}/restore",base=current,version=head)
    assert restored.is_success,restored.text
    assert get(client,board)[0]["needs_recheck"]==1
    assert formal(client,first,restored.json()["id"],"quality-restored-001").status_code==422
    punctuation=client.put(f"/api/v1/chapters/{first}",json={"base":restored.json()["id"],
        "body":"车站的灯亮着。他望着站牌看了几眼！"}).json()["id"]
    assert formal(client,first,punctuation,"quality-restored-child-01").status_code==422
    assert client.put(put,json={"base":3,"state":"已修复","note":"旧内容重新出现"}).status_code==422



def test_book_review_reports_source_chapters_without_treating_refrains_as_hard_conflicts(setup):
    _,client=setup
    project=book(client)
    refrain="车站的挂钟没有指向任何时间，玻璃后却能听见擒纵叉规律地敲响。站台上那片薄薄的积雪被风吹散，像人群退后时留出的空地。"
    a,first=chapter(client,project,"一","车站里的人散了。\n"+refrain)
    b,second=chapter(client,project,"二","车站又关门了。\n"+refrain)
    path=f"/projects/{project}/book-review"
    assert len(get(client,path)["blockers"])==2
    assert formal(client,a,first,"book-review-first-001").is_success
    assert formal(client,b,second,"book-review-second-01").is_success
    report=get(client,path)
    assert report["blockers"]==[]
    assert report["repeats"]==[{"first_id":a,"first_title":"一","second_id":b,"second_title":"二","evidence":refrain}]


def test_editing_repair_does_not_bypass_pending_reaudit(setup,monkeypatch):
    db,client=setup
    assert client.put("/api/v1/models/profile",json={"model":"fixture","max_output":1600}).is_success
    project=book(client)
    key,_=chapter(client,project,"长夜","车站灯下，他绕着旧凳转了几圈。")
    monkeypatch.setattr(creative,"generate",lambda *_:(json.dumps({"summary":"可改善","issues":[
        {"severity":"一般","issue":"动作冗长","evidence":"绕着旧凳转了几圈","fix":"缩短动作"}
    ],"facts":[]}),{"elapsed_ms":2}))
    monkeypatch.setattr(workflow,"generate",lambda *_:(json.dumps({
        "replacement":"车站灯下，他在旧凳前停了下来。","reason":"缩短动作"
    }),{"elapsed_ms":2}))
    audit=post(client,f"/creative/chapters/{key}/audit",request_key="quality-general-001").json()["id"]
    post(client,f"/creative/{audit}/actions",action="confirm")
    workflow.execute_next(db)
    repair=post(client,f"/chapters/{key}/audit-repair",audit_id=audit,issue_index=0,
                request_key="quality-general-edit-01").json()["id"]
    post(client,f"/tasks/{repair}/actions",action="confirm")
    workflow.execute_next(db)
    accepted=post(client,f"/tasks/{repair}/decision",accept=True)
    assert accepted.is_success,accepted.text
    head=client.put(f"/api/v1/chapters/{key}",json={"base":accepted.json()["version"],
        "body":"车站灯下，他在旧凳前停了下来！"}).json()["id"]
    result=formal(client,key,head,"quality-repair-child-01")
    assert result.status_code==422 and "需完成复审" in result.text
