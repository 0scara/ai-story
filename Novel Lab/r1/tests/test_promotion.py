import json

import pytest
from pydantic import ValidationError

from novel_r1 import creative, promotion, workflow
from test_milestones import book, chapter, formal
from test_r1 import get, post, setup


def test_promotion_requires_release_preserves_evidence_and_is_versioned(setup,monkeypatch):
    db,client=setup
    assert client.put("/api/v1/models/profile",json={"model":"fixture","max_output":1600}).is_success
    project=book(client)
    chapter_id,head=chapter(client,project,"来信","旧车站里只剩一盏灯与一封信。")
    assert formal(client,chapter_id,head,"formal-promote-0001").is_success
    promo=f"/creative/projects/{project}/promotion"
    payload={"platform":"本地试读组","goal":"征集反馈","request_key":"promotion-test-0001"}
    assert post(client,promo,**payload).status_code==404
    metadata={"title":"最后一班车","summary":"雨夜来信。","description":"车站意外出现一封信。",
              "tags":["悬疑","短篇"],"recommendation":"旧信如何抵达","cover_brief":"黑夜和一盏灯"}
    draft={"schedule":[{"day":0,"action":"公布开篇"},{"day":4,"action":"回收试读问题"}],
           "promotional_copy":"一封旧信又回到站里。","video":"画面为无人的站台。旁白里传来迟到的钟声。"}
    with pytest.raises(ValidationError):
        promotion.Draft.model_validate({**draft,"schedule":[draft["schedule"][0],{"day":30,"action":"越界"}]})
    def output(_,messages,schema):
        return json.dumps(draft if "schedule" in schema["properties"] else metadata),{"elapsed_ms":20}
    monkeypatch.setattr(creative,"generate",output)
    project_path=f"/creative/projects/{project}"
    def run(path,**data):
        result=post(client,path,**data)
        assert result.is_success,result.text
        job="/creative/"+result.json()["id"]
        assert post(client,job+"/actions",action="confirm").is_success
        workflow.execute_next(db)
        assert get(client,job)["state"]=="review"
        return job
    version=run(project_path+"/package",request_key="release-promote-0001")
    assert post(client,version+"/apply").json()=={"revision":1}
    evidence={"url":"https://example.com/platform/rules","checked_on":"2025-01-01","summary":"作者已核对留档"}
    assert post(client,promo,**payload,rule={**evidence,"url":"file:///tmp/rules"}).status_code==422
    job=run(promo,**payload,rule=evidence)
    snapshot=get(client,job)["snapshot"]
    assert snapshot["data"]["release_revision"]==1
    assert snapshot["data"]["promotion"]["rule"]==evidence
    assert get(client,promo)==[]
    assert post(client,job+"/apply").json()=={"revision":1}
    assert post(client,job+"/apply").json()=={"revision":1}
    assert len(get(client,promo))==1
    assert get(client,f"/projects/{project}/release")["latest"]["content"]==metadata
    stale=run(promo,**{**payload,"request_key":"promotion-test-0002"})
    renewed=run(project_path+"/package",request_key="release-promote-0002")
    assert post(client,renewed+"/apply").json()=={"revision":2}
    assert post(client,stale+"/apply").status_code==409
