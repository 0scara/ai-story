"""Project and chapter revisions, including an explicit copy from the legacy app."""
import json
import re
import sqlite3
from contextlib import closing
from uuid import uuid4

from .db import Problem, many, now, one


def identifier():
    return uuid4().hex


def document(body):
    return {
        "type": "doc",
        "content": [
            {"type": "paragraph", **({"content": [{"type": "text", "text": line}]} if line else {})}
            for line in body.split("\n")
        ],
    }


def add_version(connection, chapter, body, source, restored_from=None):
    if len(body) > 120_000:
        raise Problem(422, "本章超过 120,000 字符")
    version = identifier()
    connection.exec_driver_sql(
        """INSERT INTO versions(id,chapter_id,parent_id,restored_from,document,body,source,created)
           VALUES(?,?,?,?,?,?,?,?)""",
        (version, chapter["id"], chapter["head_id"], restored_from,
         json.dumps(document(body), ensure_ascii=False), body, source, now()),
    )
    connection.exec_driver_sql("UPDATE chapters SET head_id=? WHERE id=?", (version, chapter["id"]))
    return version


def current_projects(connection, state="active", project=None):
    return many(connection, """SELECT p.id,p.legacy_key,p.state,v.revision,v.title,v.brief,v.created AS updated,
      (SELECT COUNT(*) FROM chapters c WHERE c.project_id=p.id) AS chapter_count,
      (SELECT COALESCE(SUM(length(v2.body)),0) FROM chapters c JOIN versions v2 ON v2.id=c.head_id
       WHERE c.project_id=p.id) AS characters
      FROM projects p JOIN project_versions v ON v.project_id=p.id AND v.revision=p.current_revision
      WHERE (? IS NULL OR p.state=?) AND (? IS NULL OR p.id=?)
      ORDER BY v.created DESC,p.rowid DESC""", (state,state,project,project))


def create_project(connection, title, brief, legacy_key=None):
    project = identifier()
    connection.exec_driver_sql(
        "INSERT INTO projects(id,created,legacy_key) VALUES(?,?,?)", (project, now(), legacy_key)
    )
    connection.exec_driver_sql(
        "INSERT INTO project_versions VALUES(?,1,?,?,?)", (project, title, brief, now())
    )
    return project


def update_project(connection, project, base, title, brief):
    row = one(connection, "SELECT current_revision FROM projects WHERE id=?", (project,))
    if row["current_revision"] != base:
        raise Problem(409, "作品设定已更新，请刷新后重试")
    connection.exec_driver_sql(
        "INSERT INTO project_versions VALUES(?,?,?,?,?)", (project, base + 1, title, brief, now())
    )
    connection.exec_driver_sql(
        "UPDATE projects SET current_revision=? WHERE id=?", (base + 1, project)
    )


def create_chapter(connection, project, title, body="", source="manual"):
    one(connection, "SELECT id FROM projects WHERE id=?", (project,))
    chapter = identifier()
    connection.exec_driver_sql(
        """INSERT INTO chapters(id,project_id,title,position)
           SELECT ?,?,?,COALESCE(MAX(position),0)+1 FROM chapters WHERE project_id=?""",
        (chapter, project, title, project),
    )
    add_version(connection, {"id": chapter, "head_id": None}, body, source)
    return chapter


def chapter_at(connection, chapter, base):
    row = one(connection, "SELECT * FROM chapters WHERE id=?", (chapter,))
    if row["head_id"] != base:
        raise Problem(409, "正文已有新版本，当前操作基于旧版本。请核对修改后重试。")
    return row


def read_version(connection, chapter, version):
    row = one(connection, "SELECT * FROM versions WHERE chapter_id=? AND id=?", (chapter, version))
    row["document"] = json.loads(row["document"])
    return row


def clean_body(value):
    return re.sub(r"\r\n?", "\n", value)


def legacy_database(path):
    if not path.is_file():
        raise Problem(404, "没有找到旧版数据库")
    return closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True))


def legacy_summary(path):
    try:
        with legacy_database(path) as db:
            db.row_factory = sqlite3.Row
            drafts = [dict(row) for row in db.execute(
                "SELECT id,title,revision,updated,length(body) AS characters FROM drafts ORDER BY id"
            )]
            counts = {
                "corpus": db.execute("SELECT count(*) FROM files WHERE present=1").fetchone()[0],
                "methods": db.execute("""SELECT count(*) FROM lab_reviews r
                    JOIN knowledge k ON k.id=r.knowledge_id JOIN files f ON f.id=k.file_id
                    WHERE r.status='approved' AND f.present=1 AND f.rights='allowed' AND f.sha=k.sha""").fetchone()[0],
                "benchmarks": db.execute("SELECT count(*) FROM lab_bench").fetchone()[0],
            }
            return {"available": True, "drafts": drafts, **counts}
    except Problem:
        return {"available": False, "drafts": []}
    except sqlite3.Error as exc:
        raise Problem(503, "旧版数据库暂时无法读取") from exc


def import_draft(connection, path, draft_id, revision):
    key = f"lab-v1.2:{draft_id}:{revision}"
    imported = connection.exec_driver_sql("SELECT id FROM projects WHERE legacy_key=?", (key,)).scalar()
    if imported:
        return imported
    try:
        with legacy_database(path) as db:
            draft = db.execute("SELECT title,brief,body,revision FROM drafts WHERE id=?", (draft_id,)).fetchone()
    except sqlite3.Error as exc:
        raise Problem(503, "旧版数据库暂时无法读取") from exc
    if draft is None:
        raise Problem(404, "旧版草稿不存在")
    title, brief, body, current = draft
    if revision != current:
        raise Problem(409, "旧版草稿已更新，请刷新清单")
    project = create_project(connection, title, brief, key)
    create_chapter(connection, project, "导入正文", clean_body(body), "legacy")
    return project
