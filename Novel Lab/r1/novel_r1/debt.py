"""Author-tracked quality work sourced from nonblocking chapter audit findings."""
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from . import knowledge
from .db import Problem, many, now, one
from .library import identifier

OPEN=("待处理","处理中")


class Input(BaseModel):
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True)


class Defer(Input):
    audit_id:str
    issue_index:int=Field(ge=0,le=9)
    due_chapter_id:str
    note:str=Field(min_length=1,max_length=600)


class Update(Input):
    base:int=Field(ge=1)
    state:Literal["待处理","处理中","已修复","已接受","已撤销"]
    note:str=Field(min_length=1,max_length=600)


def listing(connection,project):
    rows=many(connection,"""SELECT d.*,c.title AS chapter_title,c.position AS chapter_position,
        due.title AS due_title,due.position AS due_position,a.version_id AS origin_version,
        e.revision,e.state,e.note,e.version_id,e.created,
        e.state='已修复' AND (instr(work.body,d.evidence)>0 OR instr(COALESCE(public.body,''),d.evidence)>0) AS needs_recheck,
        EXISTS(SELECT 1 FROM official_chapters o WHERE o.chapter_id=due.id AND o.needs_review=0) AS due_reached
        FROM quality_debt d JOIN chapters c ON c.id=d.chapter_id
        JOIN versions work ON work.id=c.head_id
        LEFT JOIN official_chapters o ON o.chapter_id=c.id LEFT JOIN formal_commits f ON f.id=o.commit_id
        LEFT JOIN versions public ON public.id=f.version_id
        JOIN chapters due ON due.id=d.due_chapter_id JOIN chapter_audits a ON a.job_id=d.audit_id
        JOIN quality_debt_events e ON e.debt_id=d.id
        WHERE c.project_id=? AND e.revision=(SELECT max(revision) FROM quality_debt_events WHERE debt_id=d.id)
        ORDER BY due.position,c.position,d.rowid""",(project,))
    for item in rows:
        if item["needs_recheck"]:
            item["state"]="待处理"
    return rows


def list_open_report(connection,project):
    rows=[item for item in listing(connection,project) if item["state"] in OPEN]
    if not rows:
        return None
    lines=["# 未关闭质量债务"]
    for item in rows:
        *_,hidden=knowledge.chapter_scope(connection,project,item["chapter_position"])
        title=knowledge.masked(item["chapter_title"],hidden)
        issue=knowledge.masked(item["issue"],hidden)
        due=knowledge.masked(item["due_title"],hidden)
        lines.extend(["",f"## {title} · {item['severity']} · {item['state']}",
            issue,"期限　"+due+("（已到复核节点）" if item["due_reached"] else "")])
    return "\n".join(lines)


def routes(database):
    from . import manuscript

    router=APIRouter()

    @router.get("/projects/{project}/quality-debt")
    def read(project:str):
        with database.engine.connect() as connection:
            connection.exec_driver_sql("BEGIN")
            one(connection,"SELECT id FROM projects WHERE id=?",(project,))
            rows=listing(connection,project)
            for item in rows:
                item["history"]=many(connection,"""SELECT revision,state,note,version_id,created
                    FROM quality_debt_events WHERE debt_id=? ORDER BY revision DESC""",(item["id"],))
            return rows

    @router.post("/chapters/{chapter}/quality-debt",status_code=201)
    def defer(chapter:str,data:Defer):
        with database.write() as connection:
            row=one(connection,"""SELECT c.* FROM chapters c JOIN projects p ON p.id=c.project_id
                WHERE c.id=? AND p.state='active'""",(chapter,))
            due=one(connection,"SELECT position FROM chapters WHERE id=? AND project_id=?",
                    (data.due_chapter_id,row["project_id"]),"期限章节必须属于当前作品")
            if due["position"]<row["position"]:
                raise Problem(422,"期限不能早于问题所在章节")
            old=connection.exec_driver_sql("""SELECT d.id,d.chapter_id,d.due_chapter_id,e.note
                FROM quality_debt d JOIN quality_debt_events e ON e.debt_id=d.id AND e.revision=1
                WHERE d.audit_id=? AND d.issue_index=?""",(data.audit_id,data.issue_index)).mappings().first()
            if old:
                if (old["chapter_id"],old["due_chapter_id"],old["note"])!=(chapter,data.due_chapter_id,data.note):
                    raise Problem(409,"该审稿问题已登记质量债务")
                return {"id":old["id"]}
            contract=manuscript.contract(connection,chapter)
            audit=manuscript.latest_audit(connection,chapter,row["head_id"],contract["revision"]) if contract else None
            if not audit or audit["job_id"]!=data.audit_id:
                raise Problem(409,"审稿已过时，请重新审稿后登记")
            issues=audit["content"]["issues"]
            if data.issue_index>=len(issues):
                raise Problem(404,"审稿问题不存在")
            issue=issues[data.issue_index]
            if issue["severity"] not in ("一般","建议"):
                raise Problem(422,"阻断问题必须修复，不能延期")
            key=identifier()
            connection.exec_driver_sql("INSERT INTO quality_debt VALUES(?,?,?,?,?,?,?,?)",
                (key,chapter,data.audit_id,data.issue_index,issue["severity"],issue["issue"],issue["evidence"],data.due_chapter_id))
            connection.exec_driver_sql("INSERT INTO quality_debt_events VALUES(?,1,'待处理',?,?,?)",
                                       (key,data.note,row["head_id"],now()))
            return {"id":key}

    @router.put("/projects/{project}/quality-debt/{key}")
    def update(project:str,key:str,data:Update):
        with database.write() as connection:
            row=one(connection,"""SELECT c.head_id,a.version_id AS origin,e.revision,e.state,
                instr(work.body,d.evidence) AS contains_original
                FROM quality_debt d JOIN chapters c ON c.id=d.chapter_id
                JOIN versions work ON work.id=c.head_id
                JOIN projects p ON p.id=c.project_id AND p.state='active'
                JOIN chapter_audits a ON a.job_id=d.audit_id JOIN quality_debt_events e ON e.debt_id=d.id
                WHERE c.project_id=? AND d.id=? ORDER BY e.revision DESC LIMIT 1""",(project,key))
            if data.base!=row["revision"]:
                raise Problem(409,"质量债务已被更新，请刷新")
            if data.state=="已修复" and (row["head_id"]==row["origin"] or row["contains_original"]):
                raise Problem(422,"当前正文仍包含原问题证据，请核对修订或填写理由后接受现状")
            revision=row["revision"]+1
            connection.exec_driver_sql("INSERT INTO quality_debt_events VALUES(?,?,?,?,?,?)",
                                       (key,revision,data.state,data.note,row["head_id"],now()))
            return {"revision":revision}

    return router
