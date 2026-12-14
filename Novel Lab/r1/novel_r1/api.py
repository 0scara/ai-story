"""Same-origin desktop API and built workspace."""
import asyncio
import json
import os
import re
import secrets
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from . import assets, author, covers, creative, debt, experiments, knowledge, library, manuscript, market, models, projects_extra, feedback, research, retrospective, search, style, workflow
from .db import ROOT, Database, Problem, many, now, one

HOST = re.compile(r"^(?:127\.0\.0\.1|localhost|\[::1\])(?::[0-9]{1,5})?$", re.I)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


class Project(Input):
    title: str = Field(min_length=1, max_length=120, pattern=r"\S")
    brief: str = Field(default="", max_length=8000)


class ProjectUpdate(Project):
    base: int = Field(ge=1)


class Chapter(Input):
    title: str = Field(min_length=1, max_length=120, pattern=r"\S")


class Save(Input):
    base: str
    body: str = Field(max_length=120_000)


class Restore(Input):
    base: str
    version: str


class TaskPlan(Input):
    chapter_id: str
    base_id: str
    paragraph: int = Field(ge=0, le=120_000)
    instruction: str = Field(min_length=1, max_length=1600, pattern=r"\S")
    request_key: str = Field(min_length=16, max_length=80)
    prompt_asset: assets.AssetRef | None = None


class RepairPlan(Input):
    audit_id: str = Field(min_length=1, max_length=80)
    issue_index: int = Field(ge=0, le=9)
    request_key: str = Field(min_length=16, max_length=80)


class TaskAction(Input):
    action: Literal["confirm", "pause", "resume", "cancel"]


class Decision(Input):
    accept: bool


class Binding(Input):
    role: Literal["策划", "主笔", "审稿", "记忆"]
    project_id: str | None = None
    config: models.LocalModel | None = None


class Import(Input):
    id: int = Field(ge=1)
    revision: int = Field(ge=1)


def failure(status, message):
    return JSONResponse({"error": {"message": message}}, status_code=status)


def create_app(database=None, legacy_path=None):
    database = database or Database()
    legacy_path = Path(legacy_path or os.getenv("NOVEL_R1_LEGACY_DB", ROOT.parent / "data" / "novel_lab.sqlite")).resolve()
    if database.path == legacy_path or (database.path.exists() and legacy_path.exists()
                                         and database.path.samefile(legacy_path)):
        raise RuntimeError("R1 不能使用旧版 SQLite 作为写入目标")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    router = APIRouter(prefix="/api/v1")
    token = secrets.token_urlsafe(32)

    @app.middleware("http")
    async def local_session(request: Request, call_next):
        host = request.headers.get("host", "")
        origin = request.headers.get("origin")
        path = request.url.path
        is_api = path.startswith("/api/")
        provided = request.headers.get("x-novel-token", "")
        if not HOST.fullmatch(host) or (origin and origin != f"http://{host}"):
            response = failure(403, "仅接受本机同源请求")
        elif is_api and path != "/api/v1/session" and (
                not provided.isascii() or not secrets.compare_digest(provided, token)):
            response = failure(403, "本机会话已失效，请刷新")
        else:
            response = await call_next(request)
        response.headers["X-Request-ID"] = secrets.token_hex(8)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if is_api:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(Problem)
    async def problem_handler(_, exc):
        return failure(exc.status, str(exc))

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_, exc):
        fields = "、".join(str(error["loc"][-1]) for error in exc.errors()[:4] if error["loc"])
        return failure(422, f"请检查字段 {fields or '输入'}")

    @router.get("/session")
    def session():
        return {"token": token}

    @router.get("/projects")
    def projects(state: projects_extra.PROJECT_STATE = "active"):
        with database.engine.connect() as connection:
            return library.current_projects(connection,state)

    @router.post("/projects", status_code=201)
    def new_project(data: Project):
        with database.write() as connection:
            return {"id": library.create_project(connection, data.title.strip(), data.brief)}

    @router.get("/projects/{project}/history")
    def project_history(project: str):
        with database.engine.connect() as connection:
            one(connection, "SELECT id FROM projects WHERE id=?", (project,))
            return many(connection, "SELECT revision,title,brief,created FROM project_versions WHERE project_id=? ORDER BY revision DESC", (project,))

    @router.put("/projects/{project}")
    def edit_project(project: str, data: ProjectUpdate):
        with database.write() as connection:
            library.update_project(connection, project, data.base, data.title.strip(), data.brief)
            return {"revision": data.base + 1}

    @router.get("/projects/{project}/chapters")
    def chapters(project: str):
        with database.engine.connect() as connection:
            one(connection, "SELECT id FROM projects WHERE id=?", (project,))
            return many(connection, "SELECT * FROM chapters WHERE project_id=? ORDER BY position", (project,))

    @router.post("/projects/{project}/chapters", status_code=201)
    def new_chapter(project: str, data: Chapter):
        with database.write() as connection:
            return {"id": library.create_chapter(connection, project, data.title.strip())}

    @router.get("/chapters/{chapter}")
    def chapter_detail(chapter: str):
        with database.engine.connect() as connection:
            connection.exec_driver_sql("BEGIN")
            row = one(connection, "SELECT * FROM chapters WHERE id=?", (chapter,))
            row["current"] = library.read_version(connection, chapter, row["head_id"])
            row["history"] = many(connection, """SELECT id,parent_id,source,created,restored_from
                FROM versions WHERE chapter_id=? ORDER BY rowid DESC""", (chapter,))
            return row

    @router.get("/chapters/{chapter}/versions/{version}")
    def chapter_version(chapter: str, version: str):
        with database.engine.connect() as connection:
            return library.read_version(connection, chapter, version)

    @router.put("/chapters/{chapter}")
    def save_chapter(chapter: str, data: Save):
        body = library.clean_body(data.body)
        with database.write() as connection:
            row = library.chapter_at(connection, chapter, data.base)
            version = library.read_version(connection, chapter, data.base)
            saved = data.base if body == version["body"] else library.add_version(connection, row, body, "manual")
            return {"id": saved}

    @router.post("/chapters/{chapter}/restore")
    def restore_chapter(chapter: str, data: Restore):
        with database.write() as connection:
            row = library.chapter_at(connection, chapter, data.base)
            source = library.read_version(connection, chapter, data.version)
            return {"id": library.add_version(connection, row, source["body"], "restore", data.version)}

    @router.get("/knowledge/legacy")
    def legacy():
        return library.legacy_summary(legacy_path)

    @router.post("/knowledge/legacy/import")
    def import_legacy(data: Import):
        with database.write() as connection:
            return {"id": library.import_draft(connection, legacy_path, data.id, data.revision)}

    @router.get("/models/profile")
    def model_profile():
        with database.engine.connect() as connection:
            stored = connection.exec_driver_sql("SELECT config FROM model_profiles WHERE id=1").scalar()
            latest = connection.exec_driver_sql("SELECT config,result,created FROM model_probes ORDER BY id DESC LIMIT 1").mappings().first()
            return {"profile": json.loads(stored) if stored else None,
                    "probe": {"config": json.loads(latest["config"]), "result": json.loads(latest["result"]),
                              "created": latest["created"]} if latest else None}

    @router.put("/models/profile")
    def save_model(data: models.LocalModel):
        with database.write() as connection:
            connection.exec_driver_sql("""INSERT INTO model_profiles(id,config) VALUES(1,?)
                ON CONFLICT(id) DO UPDATE SET config=excluded.config""", (data.model_dump_json(),))
        return data

    @router.get("/models/bindings")
    def model_bindings(project_id: str | None = None):
        with database.engine.connect() as connection:
            if project_id is not None:
                one(connection, "SELECT id FROM projects WHERE id=?", (project_id,))
            rows = many(connection,"SELECT role,config FROM model_bindings WHERE scope=? ORDER BY role",
                        (project_id or "global",))
            return [{"role": row["role"], "config":json.loads(row["config"])} for row in rows]

    @router.put("/models/bindings")
    def model_binding(data: Binding):
        scope = data.project_id or "global"
        with database.write() as connection:
            if data.project_id is not None:
                one(connection, "SELECT id FROM projects WHERE id=?", (data.project_id,))
            if data.config is None:
                connection.exec_driver_sql("DELETE FROM model_bindings WHERE role=? AND scope=?",(data.role,scope))
            else:
                connection.exec_driver_sql("""INSERT INTO model_bindings(scope,project_id,role,config) VALUES(?,?,?,?)
                    ON CONFLICT(scope,role) DO UPDATE SET config=excluded.config""",
                    (scope,data.project_id,data.role,data.config.model_dump_json()))
        return {"role":data.role,"project_id":data.project_id,"config":data.config}

    @router.get("/models/discover")
    def discover(provider: Literal["ollama", "openai"], url: str):
        try:
            return models.discover(provider, url)
        except ValueError as exc:
            raise Problem(422, str(exc)) from exc
        except models.ModelFailure as exc:
            raise Problem(502, str(exc)) from exc

    @router.post("/models/probe")
    def model_probe(data: models.LocalModel):
        with models.local_inference(database.path):
            try:
                result = models.probe(data)
            except models.ModelFailure as exc:
                result = {"error": str(exc), "text_generation": None, "structured_output": None,
                          "streaming": None, "effective_context": None}
            with database.write() as connection:
                connection.exec_driver_sql("INSERT INTO model_probes(config,result,created) VALUES(?,?,?)",
                                           (data.model_dump_json(), json.dumps(result), now()))
        return result

    @router.get("/tasks")
    def tasks():
        with database.engine.connect() as connection:
            return workflow.list_tasks(connection)

    @router.post("/tasks", status_code=201)
    def plan(data: TaskPlan):
        with database.write() as connection:
            task = workflow.create_task(connection, data.chapter_id, data.base_id, data.paragraph,
                                        data.instruction.strip(), data.request_key, data.prompt_asset)
            return {"id": task}

    @router.get("/tasks/{task}")
    def task_detail(task: str):
        with database.engine.connect() as connection:
            connection.exec_driver_sql("BEGIN")
            return workflow.task_detail(connection, task)

    @router.post("/tasks/{task}/actions")
    def task_action(task: str, data: TaskAction):
        with database.write() as connection:
            workflow.action(connection, task, data.action)
            return workflow.task_detail(connection, task)

    @router.post("/chapters/{chapter}/audit-repair",status_code=201)
    def repair_chapter(chapter:str,data:RepairPlan):
        with database.write() as connection:
            return {"id":workflow.repair_plan(connection,chapter,data.audit_id,data.issue_index,data.request_key)}

    @router.post("/tasks/{task}/decision")
    def decide(task: str, data: Decision):
        with database.write() as connection:
            return {"version": workflow.decide(connection, task, data.accept)}

    @router.get("/tasks/{task}/events")
    async def task_events(request: Request, task: str, after: int = 0):
        with database.engine.connect() as connection:
            one(connection, "SELECT id FROM tasks WHERE id=?", (task,))
        try:
            cursor = max(0, after, int(request.headers.get("last-event-id", "0")))
        except ValueError:
            raise Problem(422, "事件游标无效") from None

        def page(position):
            with database.engine.connect() as connection:
                return many(connection, """SELECT id,kind,message,created FROM task_events
                     WHERE task_id=? AND id>? ORDER BY id LIMIT 100""", (task, position))

        async def stream():
            nonlocal cursor
            while not await request.is_disconnected():
                events = await asyncio.to_thread(page, cursor)
                for event in events:
                    cursor = event["id"]
                    yield f"id: {cursor}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
                if not events:
                    yield ": keep-alive\n\n"
                    await asyncio.sleep(1)

        return StreamingResponse(stream(), media_type="text/event-stream")

    router.include_router(assets.routes(database))
    router.include_router(experiments.routes(database))
    router.include_router(manuscript.routes(database))
    router.include_router(market.routes(database))
    router.include_router(creative.routes(database))
    router.include_router(projects_extra.routes(database))
    router.include_router(covers.routes(database))
    router.include_router(search.routes(database))
    router.include_router(research.routes(database))
    router.include_router(author.routes(database))
    router.include_router(feedback.routes(database))
    router.include_router(knowledge.routes(database))
    router.include_router(debt.routes(database))
    router.include_router(style.routes(database))
    router.include_router(retrospective.routes(database))
    app.include_router(router)
    dist = ROOT / "web" / "dist"
    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{path:path}")
    def workspace(path: str):
        if path.startswith("api/"):
            return failure(404, "接口不存在")
        index = dist / "index.html"
        if not index.is_file():
            return failure(503, "前端尚未构建")
        return FileResponse(index, headers={"Cache-Control": "no-store"})

    return app
