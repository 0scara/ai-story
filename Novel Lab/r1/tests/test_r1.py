import hashlib
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from novel_r1 import models, workflow
from novel_r1.api import create_app
from novel_r1.db import Database


@pytest.fixture
def setup(tmp_path):
    database = Database(tmp_path / "r1.sqlite")
    database.upgrade()
    database.upgrade()
    client = TestClient(create_app(database), base_url="http://127.0.0.1")
    token = client.get("/api/v1/session").json()["token"]
    client.headers["X-Novel-Token"] = token
    return database, client


def post(client, path, **data):
    return client.post("/api/v1" + path, json=data)


def get(client, path):
    response = client.get("/api/v1" + path)
    assert response.is_success, response.text
    return response.json()


def prepare(client, key="request-key-000001"):
    project = post(client, "/projects", title="海关", brief="人物是守门的陈默").json()["id"]
    chapter = post(client, f"/projects/{project}/chapters", title="门响").json()["id"]
    empty = get(client, f"/chapters/{chapter}")["head_id"]
    res = client.put(f"/api/v1/chapters/{chapter}", json={"base": empty, "body": "雨落。\n他打开了门。\n"})
    assert res.is_success
    head = res.json()["id"]
    model = client.put("/api/v1/models/profile", json={"model": "test-only"})
    assert model.is_success
    body = {"chapter_id": chapter, "base_id": head, "paragraph": 1,
            "instruction": "用动作代替叙述", "request_key": key}
    task = post(client, "/tasks", **body).json()["id"]
    assert post(client, "/tasks", **body).json()["id"] == task
    assert post(client, "/tasks", **{**body, "paragraph": 0}).status_code == 409
    return project, chapter, head, task


REWRITE = json.dumps({"replacement": "他握住门把，朝外推去。", "reason": "将行为拆成两个动作"})


@pytest.fixture
def fake_provider(monkeypatch):
    calls = []

    def predict(config, messages, schema):
        calls.append(config)
        return REWRITE, {
            "model": config.model, "provider": config.provider, "elapsed_ms": 42,
            "input_tokens": 40, "output_tokens": 20, "finish_reason": "stop",
        }

    monkeypatch.setattr(workflow, "generate", predict)
    return calls


def test_confirm_approval_and_repeat_commit(setup, fake_provider):
    database, client = setup
    _, chapter, base, task = prepare(client)
    workflow.execute_next(database)
    assert fake_provider == []
    assert post(client, f"/tasks/{task}/decision", accept=True).status_code == 409
    client.put("/api/v1/models/profile", json={"model": "new-model"})
    assert post(client, f"/tasks/{task}/actions", action="confirm").is_success
    workflow.execute_next(database)
    assert len(fake_provider) == 1 and fake_provider[0].model == "test-only"
    assert get(client, f"/tasks/{task}")["state"] == "review"
    assert get(client, f"/chapters/{chapter}")["head_id"] == base
    committed = post(client, f"/tasks/{task}/decision", accept=True).json()["version"]
    assert post(client, f"/tasks/{task}/decision", accept=True).json()["version"] == committed
    updated = get(client, f"/chapters/{chapter}")
    assert updated["current"]["parent_id"] == base
    assert updated["current"]["body"] == "雨落。\n他握住门把，朝外推去。\n"
    assert updated["current"]["document"]["content"][-1] == {"type": "paragraph"}
    assert len(updated["history"]) == 3


def test_conflict_then_reject_and_restore(setup, fake_provider):
    database, client = setup
    project, chapter, base, task = prepare(client)
    assert post(client, f"/tasks/{task}/actions", action="confirm").is_success
    workflow.execute_next(database)
    edited = client.put(f"/api/v1/chapters/{chapter}", json={"base": base, "body": "人工新稿"}).json()["id"]
    assert post(client, f"/tasks/{task}/decision", accept=True).status_code == 409
    assert post(client, f"/tasks/{task}/decision", accept=False).is_success
    assert get(client, f"/chapters/{chapter}")["head_id"] == edited
    restored = post(client, f"/chapters/{chapter}/restore", base=edited, version=base).json()["id"]
    version = get(client, f"/chapters/{chapter}/versions/{restored}")
    assert (version["parent_id"], version["restored_from"]) == (edited, base)
    assert client.put(f"/api/v1/projects/{project}", json={"base": 1, "title": "新标题"}).is_success
    assert client.put(f"/api/v1/projects/{project}", json={"base": 1, "title": "过期的标题"}).status_code == 409
    assert [row["title"] for row in get(client, f"/projects/{project}/history")] == ["新标题", "海关"]


def test_resume_after_pause_uses_saved_proposal(setup, monkeypatch):
    database, client = setup
    _, _, _, task = prepare(client)
    post(client, f"/tasks/{task}/actions", action="confirm")

    def predict(config, messages, schema):
        assert post(client, f"/tasks/{task}/actions", action="pause").json()["state"] == "pausing"
        return REWRITE, {"model": config.model}

    monkeypatch.setattr(workflow, "generate", predict)
    workflow.execute_next(database)
    assert get(client, f"/tasks/{task}")["state"] == "paused"
    assert post(client, f"/tasks/{task}/actions", action="resume").json()["state"] == "review"
    workflow.execute_next(database)
    assert get(client, f"/tasks/{task}")["attempts"] == 1


def test_process_interruption_and_bounded_transient_retries(setup, monkeypatch):
    database, client = setup
    _, _, _, task = prepare(client)
    post(client, f"/tasks/{task}/actions", action="confirm")
    with database.write() as connection:
        connection.exec_driver_sql("UPDATE tasks SET attempts=1,state='running' WHERE id=?", (task,))
        workflow.recover(connection)
    assert get(client, f"/tasks/{task}")["state"] == "paused"
    assert post(client, f"/tasks/{task}/actions", action="resume").json()["state"] == "queued"

    def fail(*_):
        raise models.ModelFailure("传输失败", transient=True)

    monkeypatch.setattr(workflow, "generate", fail)
    for _ in range(4):
        workflow.execute_next(database)
    failed = get(client, f"/tasks/{task}")
    assert (failed["state"], failed["attempts"], failed["proposal"]) == ("failed", 3, None)


def test_approval_rolls_back_on_database_error(setup, fake_provider):
    database, client = setup
    _, chapter, base, task = prepare(client)
    post(client, f"/tasks/{task}/actions", action="confirm")
    workflow.execute_next(database)
    with database.write() as connection:
        connection.exec_driver_sql("""CREATE TRIGGER inject_failure BEFORE UPDATE ON proposals
            WHEN NEW.state = 'accepted' BEGIN SELECT RAISE(ABORT, 'injected failure'); END""")
    with pytest.raises(IntegrityError, match="injected failure"):
        post(client, f"/tasks/{task}/decision", accept=True)
    current = get(client, f"/chapters/{chapter}")
    assert current["head_id"] == base and len(current["history"]) == 2
    assert get(client, f"/tasks/{task}")["state"] == "review"


def test_security_and_provider_boundaries(setup):
    database, client = setup
    assert client.get("/api/v1/projects", headers={"X-Novel-Token": ""}).status_code == 403
    assert client.get("/api/v1/session", headers={"Origin": "http://127.0.0.1:4444"}).status_code == 403
    assert client.get("/api/v1/session", headers={"Host": "novel.example.com"}).status_code == 403
    assert client.put("/api/v1/models/profile", json={"model": "test", "url": "https://example.com"}).status_code == 422
    with models.local_inference(database.path):
        assert post(client, "/models/probe", model="test").status_code == 409


def test_legacy_import_is_explicit_idempotent_and_read_only(tmp_path):
    source = tmp_path / "legacy.sqlite"
    with sqlite3.connect(source) as old:
        old.executescript("""CREATE TABLE drafts(id,title,brief,body,revision,updated);
            INSERT INTO drafts VALUES(1,'旧稿','旧设定','原文',2,'2026-12-04');
            CREATE TABLE files(id,sha,present,rights); CREATE TABLE knowledge(id,file_id,sha);
            CREATE TABLE lab_reviews(knowledge_id,status); CREATE TABLE lab_bench(id);""")
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    database = Database(tmp_path / "r1.sqlite")
    database.upgrade()
    client = TestClient(create_app(database, source), base_url="http://127.0.0.1")
    client.headers["X-Novel-Token"] = client.get("/api/v1/session").json()["token"]
    assert get(client, "/knowledge/legacy")["drafts"][0]["revision"] == 2
    assert get(client, "/projects") == []
    assert post(client, "/knowledge/legacy/import", id=1, revision=1).status_code == 409
    project = post(client, "/knowledge/legacy/import", id=1, revision=2).json()["id"]
    assert post(client, "/knowledge/legacy/import", id=1, revision=2).json()["id"] == project
    chapter = get(client, f"/projects/{project}/chapters")[0]
    assert get(client, f"/chapters/{chapter['id']}")["current"]["body"] == "原文"
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before
    with pytest.raises(RuntimeError, match="旧版"):
        create_app(Database(source), source)


def test_cloud_alias_blocked_before_manuscript(monkeypatch):
    calls = []

    def request(_url, path, _timeout, payload):
        calls.append((path, payload))
        return {"model_info": {"test": True}, "remote_host": "https://ollama.com", "capabilities": ["completion"]}

    monkeypatch.setattr(models, "request", request)
    private = [{"role": "user", "content": "原创测试正文"}]
    with pytest.raises(models.ModelFailure, match="云端模型"):
        models.generate(models.LocalModel(model="demo:100b-cloud"), private, {})
    assert calls == []
    with pytest.raises(models.ModelFailure, match="无法确认"):
        models.generate(models.LocalModel(model="cloudalias"), private, {})
    assert calls == [("/api/show", {"model": "cloudalias"})]
