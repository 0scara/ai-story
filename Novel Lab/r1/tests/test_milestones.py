import io
import json

import pytest
from docx import Document
from sqlalchemy.exc import IntegrityError

from novel_r1 import experiments, workflow
from novel_r1.db import Database
from test_r1 import get, post, setup


ASSET = {
    "name":"短句", "description":"减少解释性句子", "source":"原创测试", "license":"自有",
    "scope":"虚构短篇", "template":"保留事实。{{input}}", "resources":{"references/style.md":"抽象写法"},
}


def test_asset_versions_skill_validation_and_preview(setup):
    _,client=setup
    created=post(client,"/knowledge/assets/prompts",**ASSET)
    assert created.status_code==201,created.text
    url="/knowledge/assets/"+created.json()["id"]
    assert post(client,url+"/versions/1/preview").status_code==422
    assert post(client,url+"/versions/1/preview",input="{{context}}").json()=={"rendered":"保留事实。{{context}}"}
    changed=client.put("/api/v1"+url,json={"base":1,"content":{**ASSET,"template":"新版"} })
    assert changed.json()=={"revision":2},changed.text
    assert post(client,url+"/state",base=1,revision=1,enabled=True,expected_enabled=True).status_code==409
    assert post(client,url+"/state",base=2,revision=1,enabled=False,expected_enabled=True).is_success
    assert get(client,url)["current"]["enabled"]==0
    skill={"markdown":"---\nname: write-scene\ndescription: >\n  Write an original scene.\n---\n\n写好情节。", 
           **{k:ASSET[k] for k in ("source","license","scope")}}
    assert post(client,"/knowledge/assets/skills",**skill).is_success
    assert post(client,"/knowledge/assets/skills",**{**skill,"resources":{"scripts/start.sh":"echo test"}}).status_code==422
    assert post(client,"/knowledge/assets/skills",**{**skill,"markdown":"---\nname: &x demo\ndescription: *x\n---\n正文"}).status_code==422


def experiment_plan(client,key="experiment-00000001"):
    client.put("/api/v1/models/profile",json={"model":"baseline-model"})
    prompt=post(client,"/knowledge/assets/prompts",**ASSET).json()["id"]
    request={"request_key":key,"title":"开头对照","input":"在月台上写林青等车","context":"午夜还在下雨",
             "target":90,"rubric":["画面感","连贯性"],"repeats":2,
             "arms":[{},{"model":"variant-model","assets":[{"id":prompt,"revision":1}]}]}
    result=post(client,"/experiments",**request)
    assert result.status_code==201,result.text
    assert post(client,"/experiments",**request).json()==result.json()
    return result.json()["id"],prompt,request


def test_blinding_snapshot_scoring_and_worker_resume(setup,monkeypatch):
    db,client=setup
    key,asset,request=experiment_plan(client)
    assert post(client,"/experiments",**{**request,"title":"另一个实验"}).status_code==409
    url=f"/experiments/{key}"
    assert "baseline-model" not in json.dumps(get(client,url))
    assert post(client,url+"/actions",action="confirm").is_success
    assert post(client,url+"/actions",action="pause").json()["state"]=="paused"
    assert post(client,url+"/actions",action="resume").json()["state"]=="queued"
    assert post(client,f"/knowledge/assets/{asset}/state",base=1,revision=1,enabled=False,expected_enabled=True).is_success
    calls=[]

    def model(config,messages,schema):
        calls.append((config,messages))
        return json.dumps({"body":"月台的灯在雨里闪了一下。"}), {"model":config.model,"elapsed_ms":32,"input_tokens":19,"output_tokens":9}

    monkeypatch.setattr(experiments,"generate",model)
    for _ in range(4):
        workflow.execute_next(db)
    assert len(calls)==4
    assert len({messages[1]["content"] for _,messages in calls})==1
    assert any("保留事实" in messages[0]["content"] for _,messages in calls)
    blind=get(client,url)
    assert blind["state"]=="review"
    assert len(blind["samples"])==4
    assert all(not {"model","config","assets","arm","result","attempts"}&row.keys() for row in blind["samples"])
    assert post(client,url+"/actions",action="reveal").status_code==409
    for sample in blind["samples"]:
        score=f"/api/v1{url}/samples/{sample['id']}/score"
        assert client.put(score,json={"scores":[5,6]}).status_code==422
        assert client.put(score,json={"scores":[4,5],"notes":"原创测试"}).is_success
    revealed=post(client,url+"/actions",action="reveal").json()
    assert {s["config"]["model"] for s in revealed["samples"]}=={"baseline-model","variant-model"}
    assert any(s["assets"][0]["revision"]==1 for s in revealed["samples"] if s["assets"])
    assert client.put(score,json={"scores":[1,1]}).status_code==409


def test_experiment_recovers_interrupted_sample(setup,monkeypatch):
    db,client=setup
    key,_,_=experiment_plan(client)
    url=f"/experiments/{key}"
    post(client,url+"/actions",action="confirm")
    with db.write() as connection:
        connection.exec_driver_sql("UPDATE experiments SET state='running' WHERE id=?",(key,))
        connection.exec_driver_sql("""UPDATE experiment_samples SET state='running',attempts=1
            WHERE experiment_id=? AND position=1""",(key,))
        experiments.recover(connection)
    assert get(client,url)["state"]=="paused"
    post(client,url+"/actions",action="resume")
    monkeypatch.setattr(experiments,"generate",lambda *_:('{"body":"夜车靠站。"}',{"model":"fixture"}))
    for _ in range(4):
        workflow.execute_next(db)
    with db.engine.connect() as connection:
        sample=connection.exec_driver_sql("""SELECT attempts,state FROM experiment_samples
            WHERE experiment_id=? AND position=1""",(key,)).one()
    assert tuple(sample)==(2,"completed")


CONTRACT={"base":0,"pov":"第三人称","setting":"午夜车站","goal":"找到失踪的信","required":["车站"],"forbidden":["白天"],
          "information":"","emotion":"紧张","foreshadowing":"","ending":"列车进站"}


def book(client,title="车站档案"):
    return post(client,"/projects",title=title).json()["id"]


def chapter(client,project,title,body):
    key=post(client,f"/projects/{project}/chapters",title=title).json()["id"]
    head=get(client,f"/chapters/{key}")["head_id"]
    res=client.put(f"/api/v1/chapters/{key}",json={"base":head,"body":body})
    assert res.is_success,res.text
    contract=client.put(f"/api/v1/chapters/{key}/contract",json=CONTRACT)
    assert contract.is_success,contract.text
    return key,res.json()["id"]


def formal(client,chapter,base,key,**data):
    return post(client,f"/chapters/{chapter}/publication",base=base,contract_revision=1,
                request_key=key,review="核对人工原创测试正文与事实",**data)


def test_formal_gates_conflicts_and_export(setup):
    _,client=setup
    project=book(client)
    first,base=chapter(client,project,"一","车站里，林青握着红信。")
    final_url=f"/projects/{project}/export"
    assert client.get(f"/api/v1{final_url}/txt").status_code==409
    assert formal(client,first,base,"formal-first-00001",facts=[{"key":"信颜色","value":"红","evidence":"绿信"}]).status_code==422
    details={"facts":[{"key":"信颜色","value":"红","evidence":"红信"}]}
    result=formal(client,first,base,"formal-first-00001",**details)
    assert result.is_success,result.text
    assert formal(client,first,base,"formal-first-00001",**details).json()==result.json()
    second,current=chapter(client,project,"二","车站里，红信变成蓝信。")
    changed={"key":"信颜色","value":"蓝","evidence":"蓝信"}
    assert formal(client,second,current,"formal-second-0001",facts=[changed]).status_code==409
    assert formal(client,second,current,"formal-second-0001",facts=[{**changed,"replaces":"红"}]).is_success
    assert get(client,f"/projects/{project}/facts")[0]["value"]=="蓝"
    assert get(client,f"/projects/{book(client,'隔离')}/facts")==[]
    for fmt in ("txt","md"):
        exported=client.get(f"/api/v1{final_url}/{fmt}")
        assert exported.is_success and "红信" in exported.text and "蓝信" in exported.text
        assert "核对人工" not in exported.text
    exported=client.get(f"/api/v1{final_url}/docx")
    doc=Document(io.BytesIO(exported.content))
    assert "红信" in doc.paragraphs[2].text and "蓝信" in doc.paragraphs[4].text
    new=client.put(f"/api/v1/chapters/{first}",json={"base":base,"body":"车站里，林青找到了红信。"}).json()["id"]
    assert formal(client,first,new,"formal-first-00002",**details).is_success
    assert get(client,f"/chapters/{second}/publication")["official"]["needs_review"]==1
    assert get(client,f"/projects/{project}/facts")[0]["value"]=="红"
    assert client.get(f"/api/v1{final_url}/txt").status_code==409


def test_formal_commit_rolls_back_fact_and_pointer(setup):
    db,client=setup
    project=book(client)
    chapter_id,version=chapter(client,project,"车站","车站里传来报时声。")
    with db.write() as connection:
        connection.exec_driver_sql("""CREATE TRIGGER simulate_write_failure BEFORE INSERT ON formal_facts
            BEGIN SELECT RAISE(ABORT,'injected fact write failure'); END""")
    with pytest.raises(IntegrityError,match="injected fact write failure"):
        formal(client,chapter_id,version,"facts-atomic-0001",
               facts=[{"key":"环境","value":"车站","evidence":"车站"}])
    assert get(client,f"/chapters/{chapter_id}/publication")["official"] is None
    assert get(client,f"/projects/{project}/facts")==[]


def test_market_snapshot_idempotency_source_isolation_and_comparison(setup):
    _,client=setup
    source={"platform":"测试平台","chart":"短篇榜","methodology":"按同一榜单发布日期排序",
            "url":"https://example.com/source","license":"合成测试"}
    key=post(client,"/market/sources",**source).json()["id"]
    path=f"/market/sources/{key}/snapshots"
    a={"rank":3,"title":"来信","author":"测试作者","url":"https://example.com/a","genre":"悬疑"}
    b={"rank":1,"title":"灯火","author":"另一测试作者","url":"https://example.com/b","genre":"历史"}
    first={"captured":"2025-01-01T20:00:00+08:00","entries":[a,b]}
    early=post(client,path,**first).json()["id"]
    assert post(client,path,**{**first,"entries":[b,a]}).json()["id"]==early
    assert post(client,path,**{**first,"entries":[a]}).status_code==409
    assert get(client,path+"/"+early)["prior"] is None
    assert all(row["change"] is None for row in get(client,path+"/"+early)["entries"])
    latest=post(client,path,captured="2025-01-02T20:00:00+08:00",entries=[{**a,"rank":1},{**b,"rank":2}]).json()["id"]
    change=get(client,path+"/"+latest)
    assert change["prior"]["id"]==early and [e["change"] for e in change["entries"]]==[2,-1]
    different_source=post(client,"/market/sources",**{**source,"methodology":"另一口径"}).json()["id"]
    assert client.get(f"/api/v1/market/sources/{different_source}/snapshots/{latest}").status_code==404
    assert post(client,path,captured="2025-01-03T20:00:00+08:00",entries=[a,{**a,"rank":5}]).status_code==422


def test_creative_job_builds_chapters_and_protects_working_draft(setup,monkeypatch):
    from novel_r1 import creative

    db,client=setup
    client.put("/api/v1/models/profile",json={"model":"fixture","max_output":1300})
    goal={"request_key":"creative-test-0001","title":"来信","goal":"车站的来信","genre":"悬疑","target":600,"chapters":2}
    response=post(client,"/creative/ideas",**goal)
    assert response.is_success,response.text
    ideas=response.json()["id"]
    assert post(client,"/creative/ideas",**goal).json()["id"]==ideas
    assert post(client,f"/creative/{ideas}/choose",candidate=1).status_code==409
    model_responses=[
        {"candidates":[{"title":f"来信 {i}","hook":f"车站的新线索 {i}","protagonist":"林青",
            "conflict":"无法找到寄信人","ending":"找到寄信人","rationale":"合适","evidence_ranks":[]} for i in range(3)]},
        {"title":"车站来信","premise":"午夜收信","chapters":[{"title":f"线索 {i}","pov":"第三人称",
            "setting":"午夜车站","goal":"找到寄信人","emotion":"紧张","ending":"依据证据推理"} for i in range(2)]},
        {"body":"车站里传来一声汽笛。" * 8},
        {"body":"林青在车站拿起那封信，把它递给值夜的站员。" * 5},
    ]
    monkeypatch.setattr(creative,"generate",lambda *_: (json.dumps(model_responses.pop(0)),{"model":"fixture"}))
    post(client,f"/creative/{ideas}/actions",action="confirm")
    workflow.execute_next(db)
    outline=post(client,f"/creative/{ideas}/choose",candidate=1).json()["id"]
    assert post(client,f"/creative/{ideas}/choose",candidate=1).json()["id"]==outline
    post(client,f"/creative/{outline}/actions",action="confirm")
    workflow.execute_next(db)
    assert get(client,"/projects")==[]
    project=post(client,f"/creative/{outline}/apply").json()["project"]
    assert post(client,f"/creative/{outline}/apply").json()["project"]==project
    chapters=get(client,f"/projects/{project}/chapters")
    assert len(chapters)==2
    first,second=[c["id"] for c in chapters]
    assert get(client,f"/chapters/{first}/publication")["contract"]["revision"]==1
    assert post(client,f"/creative/chapters/{second}/draft",request_key="draft-second-00001",target=80).status_code==409
    first_draft=post(client,f"/creative/chapters/{first}/draft",request_key="draft-first-00001",target=90).json()["id"]
    post(client,f"/creative/{first_draft}/actions",action="confirm")
    workflow.execute_next(db)
    original=get(client,f"/chapters/{first}")["head_id"]
    assert client.put(f"/api/v1/chapters/{first}",json={"base":original,"body":"车站里，人工先写了这段。"}).is_success
    assert post(client,f"/creative/{first_draft}/apply").status_code==409
    draft=post(client,f"/creative/chapters/{first}/draft",request_key="draft-first-00002",target=90).json()["id"]
    post(client,f"/creative/{draft}/actions",action="confirm")
    workflow.execute_next(db)
    next_version=post(client,f"/creative/{draft}/apply").json()["version"]
    assert next_version==get(client,f"/chapters/{first}")["head_id"]
    assert post(client,f"/creative/{draft}/apply").json()["version"]==next_version
    assert get(client,f"/chapters/{first}/publication")["official"] is None


def test_role_binding_is_project_scoped_and_locked(setup):
    _,client=setup
    client.put("/api/v1/models/profile",json={"model":"default-model"})
    first=book(client,"第一个作品")
    second=book(client,"第二个作品")
    endpoint="/api/v1/models/bindings"
    assert client.put(endpoint,json={"role":"主笔","config":{"model":"global-model"}}).is_success
    assert client.put(endpoint,json={"project_id":first,"role":"主笔","config":{"model":"project-model"}}).is_success
    assert client.put(endpoint,json={"project_id":"absent","role":"主笔","config":{"model":"project-model"}}).status_code==404
    chapter1,head1=chapter(client,first,"甲","车站里的第一段。")
    chapter2,head2=chapter(client,second,"乙","另一座车站。")
    refs=[]
    for n,id_,head in ((1,chapter1,head1),(2,chapter2,head2)):
        res=post(client,"/tasks",chapter_id=id_,base_id=head,paragraph=0,instruction="缩短文字",
                 request_key=f"binding-test-000{n}")
        assert res.is_success,res.text
        refs.append("/tasks/"+res.json()["id"])
    assert get(client,refs[0])["snapshot"]["model"]["model"]=="project-model"
    assert get(client,refs[1])["snapshot"]["model"]["model"]=="global-model"
    assert client.put(endpoint,json={"project_id":first,"role":"主笔","config":None}).is_success
    assert get(client,refs[0])["snapshot"]["model"]["model"]=="project-model"


def test_release_is_approved_version_bound_and_exports_valid_epub(setup,monkeypatch):
    from xml.etree import ElementTree
    from zipfile import ZIP_STORED, ZipFile
    from novel_r1 import creative

    db,client=setup
    client.put("/api/v1/models/profile",json={"model":"fixture","max_output":1600})
    project=book(client,"车站与月亮")
    chapter_id,head=chapter(client,project,"来信","车站里只剩一盏灯 & 一封信。")
    endpoint=f"/creative/projects/{project}/package"
    assert post(client,endpoint,request_key="release-test-00001").status_code==409
    assert formal(client,chapter_id,head,"formal-release-00001").is_success
    metadata={"title":"最后一班车","summary":"林青收到一封旧信。","description":"车站见证了一次意外相逢。",
              "tags":["推理","短篇"],"recommendation":"雨夜中的意外来信","cover_brief":"暗色车站与亮窗"}
    monkeypatch.setattr(creative,"generate",lambda *_:(json.dumps(metadata),{"model":"fixture"}))
    job=post(client,endpoint,request_key="release-test-00001").json()["id"]
    path=f"/creative/{job}"
    assert post(client,path+"/apply").status_code==409
    post(client,path+"/actions",action="confirm")
    workflow.execute_next(db)
    assert get(client,f"/projects/{project}/release")["latest"] is None
    assert post(client,path+"/apply").json()=={"revision":1}
    assert post(client,path+"/apply").json()=={"revision":1}
    assert get(client,f"/projects/{project}/release")["current"] is True
    release=client.get(f"/api/v1/projects/{project}/release.zip")
    assert release.is_success,release.text if not release.is_success else ""
    with ZipFile(io.BytesIO(release.content)) as bundle:
        assert bundle.testzip() is None
        assert {"正文.txt","正文.md","正文.docx","正文.epub","发布资料.md","封面设计.txt","缺失资产.txt"}==set(bundle.namelist())
        assert "最后一班车" in bundle.read("发布资料.md").decode()
        assert "核对人工" not in bundle.read("正文.txt").decode()
        with ZipFile(io.BytesIO(bundle.read("正文.epub"))) as epub:
            assert epub.infolist()[0].filename=="mimetype" and epub.infolist()[0].compress_type==ZIP_STORED
            assert epub.read("mimetype")==b"application/epub+zip"
            for name in ("META-INF/container.xml","EPUB/package.opf","EPUB/nav.xhtml","EPUB/chapter-1.xhtml"):
                ElementTree.fromstring(epub.read(name))
            assert "一盏灯 &amp; 一封信" in epub.read("EPUB/chapter-1.xhtml").decode()
    assert client.put(f"/api/v1/projects/{project}",json={"base":1,"title":"另题"}).is_success
    assert get(client,f"/projects/{project}/release")["current"] is False
    assert client.get(f"/api/v1/projects/{project}/release.zip").status_code==409


def test_chapter_audit_recovers_provenance_creates_gate_and_pins_model(setup,monkeypatch):
    from novel_r1 import creative

    db,client=setup
    client.put("/api/v1/models/profile",json={"model":"default-model"})
    project=book(client)
    chapter_id,version=chapter(client,project,"车站","车站里，林青撕掉了信封。")
    client.put("/api/v1/models/bindings",json={"role":"审稿","project_id":project,"config":{"model":"audit-model"}})
    response=post(client,f"/creative/chapters/{chapter_id}/audit",request_key="test-audit-000001")
    assert response.is_success,response.text
    audit=response.json()["id"]
    path=f"/creative/{audit}"
    assert get(client,path)["snapshot"]["model"]["model"]=="audit-model"
    payload={"summary":"信封状态需要核查","issues":[
        {"severity":"阻断","issue":"信封不能破坏","evidence":"撕掉了信封","fix":"保持信封完整"}],
        "facts":[{"key":"信封状态","value":"破损","evidence":"撕掉了信封"}]}
    with pytest.raises(ValueError,match="逐字"):
        creative.validate_output(get(client,path),json.dumps({**payload,"issues":[{**payload["issues"][0],"evidence":"虚构引文"}]}))
    monkeypatch.setattr(creative,"generate",lambda *_:(json.dumps(payload),{"model":"audit-model"}))
    post(client,path+"/actions",action="confirm")
    workflow.execute_next(db)
    assert get(client,path)["state"]=="done"
    publication=get(client,f"/chapters/{chapter_id}/publication")
    assert publication["audit"]["job_id"]==audit
    assert "审稿阻断：信封不能破坏" in publication["issues"]
    assert formal(client,chapter_id,version,"blocked-audit-0001").status_code==422
    assert get(client,f"/projects/{project}/facts")==[]
    result=client.put(f"/api/v1/chapters/{chapter_id}",json={"base":version,"body":"车站里，林青小心保存了信封。"})
    assert result.is_success
    assert get(client,f"/chapters/{chapter_id}/publication")["audit"] is None


def test_document_import_preview_is_idempotent_and_archive_is_reversible(setup):
    from base64 import b64encode

    _,client=setup
    markdown="序章\n灯光初现。\n\n## 第一章 来信\n站员拆开信封。"
    start=post(client,"/projects/import-preview",format="md",content=b64encode(markdown.encode()).decode())
    assert start.is_success,start.text
    chapters=start.json()["chapters"]
    assert [item["title"] for item in chapters]==["序章","第一章 来信"]
    assert get(client,"/projects")==[]
    parsed={"title":"导入样例","request_key":"import-preview-0001","chapters":chapters}
    project=post(client,"/projects/import",**parsed).json()["id"]
    assert post(client,"/projects/import",**parsed).json()["id"]==project
    moved=client.put(f"/api/v1/projects/{project}/state",json={"expected":"active","state":"archived"})
    assert moved.is_success
    assert get(client,"/projects")==[]
    assert get(client,"/projects?state=archived")[0]["id"]==project
    copy=post(client,f"/projects/{project}/copy",title="副本",request_key="copy-project-0001").json()["id"]
    original=get(client,f"/projects/{project}/chapters")
    duplicate=get(client,f"/projects/{copy}/chapters")
    assert [row["title"] for row in duplicate]==[row["title"] for row in original]
    assert {row["id"] for row in duplicate}.isdisjoint(row["id"] for row in original)
    assert client.put(f"/api/v1/projects/{project}/state",json={"expected":"archived","state":"trashed"}).is_success
    assert get(client,"/projects?state=trashed")[0]["id"]==project
    assert client.put(f"/api/v1/projects/{project}/state",json={"expected":"trashed","state":"active"}).is_success
    assert len(get(client,"/projects"))==2

    doc=Document()
    doc.add_heading("码头",level=1)
    doc.add_paragraph("守灯人醒了。")
    encoded=io.BytesIO()
    doc.save(encoded)
    actual=post(client,"/projects/import-preview",format="docx",content=b64encode(encoded.getvalue()).decode())
    assert actual.json()=={"chapters":[{"title":"码头","body":"守灯人醒了。"}]}


def test_manual_cover_is_validated_versioned_and_included_only_after_selection(setup):
    from base64 import b64encode
    from zipfile import ZipFile
    from PIL import Image

    _,client=setup
    project=book(client,"封面试验")
    path=f"/projects/{project}/covers"
    chapter_id,head=chapter(client,project,"试书","车站里的灯熄灭了。")
    assert formal(client,chapter_id,head,"manual-cover-0001").is_success
    assert post(client,path,content=b64encode(b"not an image").decode()).status_code==422
    buffer=io.BytesIO()
    Image.new("RGB",(32,48),"navy").save(buffer,format="PNG")
    binary=buffer.getvalue()
    response=post(client,path,content=b64encode(binary).decode())
    assert response.json()=={"revision":1},response.text
    assert post(client,path,content=b64encode(binary).decode()).json()=={"revision":1}
    assert get(client,path)["selected"] is None
    assert client.put("/api/v1"+path+"/selection",json={"revision":1}).is_success
    assert client.get("/api/v1"+path+"/1/image").content==binary
    assert client.get("/api/v1/projects/"+book(client,"另一个作品")+"/covers/1/image").status_code==404
    book_data=client.get(f"/api/v1/projects/{project}/export/epub").content
    with ZipFile(io.BytesIO(book_data)) as archive:
        with Image.open(io.BytesIO(archive.read("EPUB/cover.png"))) as image:
            assert image.size==(32,48) and image.getpixel((0,0))[:3]==(0,0,128)
        assert b'properties="cover-image"' in archive.read("EPUB/package.opf")


def test_long_draft_checkpoints_are_resumable_and_assemble_without_rewriting(setup,monkeypatch):
    from novel_r1 import long_draft

    db,client=setup
    client.put("/api/v1/models/profile",json={"model":"fixture","context":16384,"max_output":2900})
    project=book(client)
    id_,head=chapter(client,project,"新一章","车站里的原始正文。")
    job=post(client,f"/creative/chapters/{id_}/draft",request_key="long-draft-000001",target=980).json()["id"]
    path=f"/creative/{job}"
    post(client,path+"/actions",action="confirm")
    segments=["列车在风雨里缓缓停下。"*43,"林青拿出那封未寄出的信。"*45]
    payloads=iter(segments)
    calls=[]
    def model(config,messages,schema):
        calls.append(json.loads(messages[-1]["content"]))
        if len(calls)==1:
            assert post(client,path+"/actions",action="pause").json()["state"]=="pausing"
        return json.dumps({"body":next(payloads)}),{"model":"fixture","elapsed_ms":18,"input_tokens":5,"output_tokens":8}
    monkeypatch.setattr(long_draft,"generate",model)
    workflow.execute_next(db)
    checkpoint=get(client,path)
    assert checkpoint["state"]=="paused" and checkpoint["progress"]["completed"]==1
    assert checkpoint["progress"]["preview"]==segments[0]
    assert get(client,f"/chapters/{id_}")["head_id"]==head
    post(client,path+"/actions",action="resume")
    workflow.execute_next(db)
    finished=get(client,path)
    assert finished["state"]=="review" and finished["progress"]["completed"]==2
    assert finished["output"]["data"]["body"]=="\n\n".join(segments)
    assert finished["output"]["model_result"]["segments"]==2
    assert finished["output"]["model_result"]["output_tokens"]==16
    assert calls[1]["已完成正文末尾"]==segments[0]
    assert post(client,path+"/apply").is_success


def test_public_source_preserves_real_ranks_when_sync_is_repeated_or_fails(setup,monkeypatch):
    import httpx
    from novel_r1 import market

    db,client=setup
    path="/market/connectors/apple-books-us-free"
    source=post(client,path).json()["id"]
    assert post(client,path).json()["id"]==source
    entries=[{"name":"试书一","artistName":"作者","url":"https://books.apple.com/us/book/id10"},
             {"name":"试书一","artistName":"作者","url":"https://books.apple.com/us/book/id10"},
             {"name":"试书二","artistName":"作者二","url":"https://books.apple.com/us/book/id20"}]
    fixture=json.dumps({"feed":{"country":"us","updated":"Wed, 1 Jan 2025 00:00:00 +0000","results":entries}})
    monkeypatch.setattr(market,"read_apple",lambda:(market.apple_entries(fixture),market.APPLE_FEED))
    base=f"/market/sources/{source}"
    response=post(client,base+"/sync")
    assert response.is_success,response.text
    snapshot=response.json()["id"]
    detail=get(client,base+"/snapshots/"+snapshot)
    assert [item["rank"] for item in detail["entries"]]==[1,3]
    assert detail["current"]["source_url"]==market.APPLE_FEED
    assert post(client,base+"/sync").status_code==429
    with db.write() as connection:
        connection.exec_driver_sql("UPDATE market_sources SET last_attempt=NULL WHERE id=?",(source,))
    def unavailable():
        raise httpx.ReadTimeout("fault injection")
    monkeypatch.setattr(market,"read_apple",unavailable)
    assert post(client,base+"/sync").status_code==502
    rows=get(client,base+"/snapshots")
    assert len(rows)==1 and rows[0]["id"]==snapshot
    assert get(client,"/market/sources")[0]["last_status"]=="failed"


def test_chapter_index_refreshes_and_global_search_stays_out_of_manuscripts(setup):
    from urllib.parse import urlencode

    _,client=setup
    own=book(client,"秋雨档案")
    other=book(client,"另一作品")
    own_chapter,first=chapter(client,own,"离站","车站里最初只有回声。")
    chapter(client,other,"无关","车站里的晚班列车从这里经过。")
    assert get(client,"/search?"+urlencode({"q":"晚班列车"}))["chapters"]==[]
    missing=get(client,"/search?"+urlencode({"project":own,"q":"晚班列车"}))
    assert missing["chapters"]==[] and missing["projects"]==[]
    target=f"/api/v1/chapters/{own_chapter}"
    new=client.put(target,json={"base":first,"body":"车站里的灯照着一封新信。"}).json()["id"]
    indexed=get(client,"/search?"+urlencode({"project":own,"q":"一封新信"}))
    assert [(item["id"],item["version"]) for item in indexed["chapters"]]==[(own_chapter,new)]
    assert get(client,"/search?"+urlencode({"project":own,"q":"只有回声"}))["chapters"]==[]
    assert get(client,"/search?"+urlencode({"project":own,"q":"车站"}))["chapters"][0]["id"]==own_chapter
    assert get(client,"/search?"+urlencode({"project":own,"q":"%_"}))["chapters"]==[]
    assert formal(client,own_chapter,new,"search-fact-00001",facts=[
        {"key":"信的状态","value":"新信","evidence":"一封新信"}
    ]).is_success
    assert get(client,"/search?"+urlencode({"project":own,"q":"信的状态"}))["facts"][0]["chapter_id"]==own_chapter
    assert get(client,"/search?"+urlencode({"q":"秋雨档案"}))["projects"][0]["id"]==own


def test_short_draft_retries_overlength_before_approval(setup,monkeypatch):
    from novel_r1 import creative

    db,client=setup
    project=book(client)
    chapter_id,base=chapter(client,project,"小站","车站的灯亮了。")
    assert client.put("/api/v1/models/profile",json={"model":"fixture","max_output":1600}).is_success
    job=post(client,f"/creative/chapters/{chapter_id}/draft",target=180,request_key="short-range-retry-01")
    assert job.is_success,job.text
    task="/creative/"+job.json()["id"]
    values=iter(["字"*926,"短"*180])
    messages=[]
    def fake(_,input_messages,schema):
        assert schema["properties"]["body"]["maxLength"]<300
        messages.append(input_messages)
        return json.dumps({"body":next(values)}),{"elapsed_ms":2}
    monkeypatch.setattr(creative,"generate",fake)
    assert post(client,task+"/actions",action="confirm").is_success
    workflow.execute_next(db)
    current=get(client,task)
    assert current["state"]=="queued" and current["output"] is None
    assert "926" in current["error"]
    assert post(client,task+"/apply").status_code==409
    assert get(client,f"/chapters/{chapter_id}")["head_id"]==base
    assert post(client,task+"/actions",action="pause").is_success
    assert post(client,task+"/actions",action="resume").is_success
    workflow.execute_next(db)
    assert "926" in messages[1][-1]["content"]
    assert get(client,task)["state"]=="review"
    with db.write() as connection:
        connection.exec_driver_sql("UPDATE creative_jobs SET output=? WHERE id=?",
                                   (json.dumps({"data":{"body":"字"*926},"model_result":{}}),job.json()["id"]))
    assert post(client,task+"/apply").status_code==422
    assert get(client,f"/chapters/{chapter_id}")["head_id"]==base
