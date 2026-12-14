"""Versioned author guidance and descriptive evidence from approved writing tasks."""
import json
from statistics import median
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from .db import Problem, many, now, one


class Profile(BaseModel):
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True)
    project_id:str|None=None
    base:int=Field(ge=0)
    mode:Literal["inherit","apply","off"]
    guidance:str=Field(max_length=1500)
    source:str=Field(min_length=1,max_length=180)


def version(connection,scope):
    row=connection.exec_driver_sql("""SELECT * FROM author_profiles WHERE scope=?
        ORDER BY revision DESC LIMIT 1""",(scope,)).mappings().first()
    return dict(row) if row else None


def guidance(connection,project):
    local = version(connection,project) if project else None
    selected = local if local and local["mode"]!="inherit" else version(connection,"global")
    if not selected or selected["mode"]!="apply":
        return None
    return {key:selected[key] for key in ("scope","revision","guidance")}


def decisions(connection,project):
    outcomes=many(connection,"""SELECT p.state,length(p.original) AS original,length(p.replacement) AS replacement
        FROM proposals p JOIN tasks t ON t.id=p.task_id JOIN chapters c ON c.id=t.chapter_id JOIN projects book ON book.id=c.project_id
        WHERE p.state IN ('accepted','rejected') AND book.state<>'trashed' AND (? IS NULL OR c.project_id=?)
        ORDER BY t.updated DESC,t.rowid DESC LIMIT 80""",(project,project))
    accepted=[item for item in outcomes if item["state"]=="accepted"]
    ratios=[item["replacement"]/item["original"] for item in accepted if item["original"]>=15]
    typical=round(median(ratios),2) if len(ratios)>=3 else None
    suggestion=None
    if typical is not None and (typical<=0.85 or typical>=1.18):
        direction="收紧段落、保留核心动作" if typical<=0.85 else "为关键动作和感官细节留出篇幅"
        suggestion=f"近期采纳的单段提案长度呈现变化。可以验证这一偏好：{direction}。"
    return {"sample":len(outcomes),"accepted":len(accepted),"rejected":len(outcomes)-len(accepted),
            "eligible":len(ratios),"median_length_ratio":typical,"suggestion":suggestion}


def detail(connection,project):
    if project is not None:
        one(connection,"SELECT id FROM projects WHERE id=?",(project,))
    scope=project or "global"
    current=version(connection,scope)
    if current:
        current["evidence"]=json.loads(current["evidence"])
    return {"current":current,"active":guidance(connection,project),"observations":decisions(connection,project),
            "history":many(connection,"""SELECT mode,revision,guidance,source,created FROM author_profiles
                WHERE scope=? ORDER BY revision DESC LIMIT 30""",(scope,))}


def write(connection,data):
    if data.project_id is not None:
        one(connection,"SELECT id FROM projects WHERE id=? AND state<>'trashed'",(data.project_id,))
    elif data.mode=="inherit":
        raise Problem(422,"全局偏好请选择使用或停用")
    if data.mode=="apply" and not data.guidance:
        raise Problem(422,"请填写要用于后续写作任务的偏好")
    scope=data.project_id or "global"
    current=version(connection,scope)
    revision=current["revision"] if current else 0
    if revision!=data.base:
        raise Problem(409,"作者偏好已被修改，请刷新后核对")
    evidence=decisions(connection,data.project_id)
    connection.exec_driver_sql("INSERT INTO author_profiles VALUES(?,?,?,?,?,?,?,?)",
        (scope,data.project_id,revision+1,data.mode,data.guidance,data.source,json.dumps(evidence,ensure_ascii=False),now()))
    return revision+1


def routes(database):
    router=APIRouter(prefix="/author/profile")

    @router.get("")
    def get(project_id:str|None=None):
        with database.engine.connect() as connection:
            connection.exec_driver_sql("BEGIN")
            return detail(connection,project_id)

    @router.put("")
    def put(data:Profile):
        with database.write() as connection:
            return {"revision":write(connection,data)}

    return router
