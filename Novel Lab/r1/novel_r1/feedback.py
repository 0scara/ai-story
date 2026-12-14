"""Local analysis of attributed aggregates and author-entered reader observations."""
import json
from collections import defaultdict
from datetime import date
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import library
from .db import Problem, many, now, one


class Input(BaseModel):
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True)


class Comment(Input):
    kind:Literal["喜欢","弃读","期待","问题"]
    summary:str=Field(min_length=1,max_length=240)


class Snapshot(Input):
    source:str=Field(min_length=1,max_length=120)
    permission:Literal["本人统计","已获授权"]
    period_start:date
    period_end:date
    starts:int|None=Field(default=None,ge=1,le=1_000_000_000)
    completes:int|None=Field(default=None,ge=0,le=1_000_000_000)
    comments:list[Comment]=Field(default_factory=list,max_length=50)

    @model_validator(mode="after")
    def validate_snapshot(self):
        if self.period_end>date.today():
            raise ValueError("反馈统计止日不能晚于今天")
        if self.period_start>self.period_end:
            raise ValueError("统计起日应早于或等于止日")
        if (self.starts is None)!=(self.completes is None):
            raise ValueError("阅读人数和读完人数请成对填写")
        if self.starts is not None and self.completes>self.starts:
            raise ValueError("读完人数不能大于阅读人数")
        if self.starts is None and not self.comments:
            raise ValueError("至少填写一项指标或一条评论摘要")
        if len({comment.summary for comment in self.comments})!=len(self.comments):
            raise ValueError("同一快照请勿重复录入评论摘要")
        return self


def capture(connection,project,data):
    book=one(connection,"SELECT state FROM projects WHERE id=?",(project,))
    if book["state"]!="active":
        raise Problem(409,"恢复作品后可录入反馈")
    dimensions=(project,data.source,data.period_start.isoformat(),data.period_end.isoformat())
    content=data.model_dump_json(exclude={"source","period_start","period_end"})
    old=connection.exec_driver_sql("""SELECT id,content FROM reader_feedback
        WHERE project_id=? AND source=? AND period_start=? AND period_end=?""",dimensions).mappings().first()
    if old:
        if old["content"]==content:
            return old["id"]
        raise Problem(409,"此作品、来源与统计时段已有不同数据，请先核对原快照")
    key=library.identifier()
    connection.exec_driver_sql("INSERT INTO reader_feedback VALUES(?,?,?,?,?,?,?)",(key,*dimensions,content,now()))
    return key


def overview(connection,project):
    one(connection,"SELECT id FROM projects WHERE id=?",(project,))
    rows=many(connection,"""SELECT * FROM reader_feedback WHERE project_id=?
        ORDER BY period_end DESC,period_start DESC,created DESC,rowid DESC LIMIT 100""",(project,))
    sources=defaultdict(list)
    suggestions={
        "喜欢":"核对读者提到的段落，整理可以延续的写法。",
        "弃读":"定位读者停止阅读的位置，核对前后章的节奏与信息负担。",
        "期待":"对照正式设定与已埋伏笔，列出后续可兑现的期待。",
        "问题":"将重复提到的问题加入下次审稿，涉及剧情变更时核对正式设定。",
    }
    for row in rows:
        row.update(json.loads(row.pop("content")))
        row["completion"]=row["completes"]/row["starts"] if row["starts"] else None
        sources[row["source"]].append(row)
    reports=[]
    for source,history in sources.items():
        comments=next((row for row in history if row["comments"]),None)
        metrics=[row for row in history if row["completion"] is not None]
        latest=metrics[0] if metrics else None
        entries=comments["comments"] if comments else []
        counts={kind:sum(entry["kind"]==kind for entry in entries) for kind in suggestions}
        change=None
        if latest:
            days=(date.fromisoformat(latest["period_end"])-date.fromisoformat(latest["period_start"])).days
            previous=next((row for row in metrics[1:] if row["period_end"]<latest["period_start"]
                and (date.fromisoformat(row["period_end"])-date.fromisoformat(row["period_start"])).days==days),None)
            if previous:
                change={"previous_id":previous["id"],"value":latest["completion"]-previous["completion"]}
        reports.append({"source":source,"comment_snapshot_id":comments["id"] if comments else None,
                        "metric_snapshot_id":latest["id"] if latest else None,"counts":counts,"change":change,
                        "suggestions":[advice for kind,advice in suggestions.items() if counts[kind]]})
    return {"snapshots":rows,"sources":reports}


def routes(database):
    router=APIRouter(prefix="/projects/{project}/reader-feedback")

    @router.get("")
    def get(project:str):
        with database.engine.connect() as connection:
            return overview(connection,project)

    @router.post("",status_code=201)
    def add(project:str,data:Snapshot):
        with database.write() as connection:
            return {"id":capture(connection,project,data)}

    return router
