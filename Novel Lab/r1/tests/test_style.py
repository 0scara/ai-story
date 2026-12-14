import json

from novel_r1 import style, workflow
from test_milestones import CONTRACT, book, chapter
from test_r1 import get, post, setup


SAMPLE="雨点跨过屋檐，掉进临街那片积水。她俯身去找遗落的车票，发现桥那边的灯也还亮着。“列车刚走吗？”林青没有急着答话，只把湿漉漉的袖口卷了一道。"

def test_measures_dialogue_and_different_sentence_lengths():
    metrics=style.measure("门开了。\n“下雨了！”她把旧信摆在靠窗的那张桌子上。")
    assert metrics["sentences"]==3
    assert metrics["paragraphs"]==2
    assert metrics["sentence_lengths"]=={"short":2,"medium":1,"long":0}
    assert 0<metrics["dialogue_percent"]<100
    english=style.measure('He said, "Wait." She watched 3.5 hours.')
    assert english["dialogue_percent"]>0 and english["sentences"]==2


def test_bound_style_is_versioned_project_scoped_and_never_sends_sample(setup,monkeypatch):
    db,client=setup
    assert client.put("/api/v1/models/profile",json={"model":"mock","max_output":1600}).is_success
    project=book(client)
    other=book(client)
    chapter_id,base=chapter(client,project,"来信","车站的雨越来越重，林青望着窗。")
    path=f"/projects/{project}/style"
    sample={"origin":"原创验收样稿","permission":"原创或自有权利","note":"本测试撰写","text":SAMPLE*3}
    preview=post(client,path+"/preview",**sample)
    assert preview.is_success and preview.json()["characters"]>=120
    body={"base":0,"title":"低声夜站","viewpoint":"第三人称限知","guidance":"保留必要的心理描写","sample":sample}
    assert client.put("/api/v1"+path,json=body).json()=={"revision":1}
    assert client.put("/api/v1"+path,json=body).status_code==409
    assert client.put(f"/api/v1/projects/{other}/style/binding",json={"expected":None,"revision":1}).status_code==404
    assert client.put("/api/v1"+path+"/binding",json={"expected":None,"revision":1}).json()=={"bound":1}
    first=get(client,path)["selected"]
    assert first["source"]["origin"]==sample["origin"] and first["metrics"]==preview.json()
    assert "text" not in first["source"]
    assert client.put("/api/v1"+path,json=dict(body,base=1,sample=None,guidance="多用简短对白")).is_success
    assert get(client,path)["bound"]==1
    response=post(client,"/tasks",chapter_id=chapter_id,base_id=base,paragraph=0,
                  instruction="保留人物语气并缩短环境描写",request_key="style-rewrite-test-01")
    assert response.is_success,response.text
    task="/tasks/"+response.json()["id"]
    draft=post(client,f"/creative/chapters/{chapter_id}/draft",target=180,request_key="style-draft-test-01")
    assert draft.is_success,draft.text
    snapshot=get(client,"/creative/"+draft.json()["id"])["snapshot"]
    assert snapshot["data"]["style_baseline"]["revision"]==1
    assert SAMPLE not in snapshot["messages"][1]["content"]
    assert client.put("/api/v1"+path+"/binding",json={"expected":1,"revision":2}).is_success
    locked=get(client,task)["snapshot"]
    assert locked["style_baseline"]["revision"]==1 and "多用简短对白" not in str(locked["messages"])
    assert SAMPLE not in str(locked["messages"])
    monkeypatch.setattr(workflow,"generate",lambda *_:(json.dumps({"replacement":"雨打着车站的窗。林青没有动。",
                                                                "reason":"注重动作"}),{"elapsed_ms":1}))
    post(client,task+"/actions",action="confirm")
    workflow.execute_next(db)
    comparison=get(client,task)["style_comparison"]
    assert comparison["original"]["sentences"]==1 and comparison["replacement"]["sentences"]==2
    assert post(client,task+"/decision",accept=False).is_success
    assert get(client,f"/chapters/{chapter_id}")["head_id"]==base
    queued=post(client,"/tasks",chapter_id=chapter_id,base_id=base,paragraph=0,
                instruction="保持人物语气",request_key="style-stale-context-01")
    assert queued.is_success,queued.text
    job="/tasks/"+queued.json()["id"]
    assert post(client,job+"/actions",action="confirm").is_success
    assert client.put(f"/api/v1/chapters/{chapter_id}/contract",
                      json={**CONTRACT,"base":1,"goal":"让人物去月台"}).is_success
    workflow.execute_next(db)
    stale=get(client,job)
    assert stale["state"]=="failed" and stale["attempts"]==0
    queued=post(client,"/tasks",chapter_id=chapter_id,base_id=base,paragraph=0,
                instruction="检查十年前的设定",request_key="style-stale-project-01")
    job="/tasks/"+queued.json()["id"]
    assert post(client,job+"/actions",action="confirm").is_success
    assert client.put(f"/api/v1/projects/{project}",json={"base":1,"title":"车站","brief":"设定已更新"}).is_success
    workflow.execute_next(db)
    assert get(client,job)["attempts"]==0 and get(client,job)["state"]=="failed"


