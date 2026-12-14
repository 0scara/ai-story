"""Reviewable style baselines based on descriptive local measurements."""
import hashlib
import json
import re
from statistics import median
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .db import Problem, many, now, one

DIALOGUE=re.compile(r'“[^”]+”|「[^」]+」|『[^』]+』|＂[^＂]+＂|"[^"\n]+"')
SENTENCES=re.compile(r"[。！？!?；;…]+|(?<!\d)\.|\.(?!\d)|\n")
CLAUSES=re.compile(r"[^，、,：:。！？!?；;…\n]+")
CONTENT=re.compile(r"[^\W_]",re.UNICODE)


def length(body):
    return len(CONTENT.findall(body))


def measure(body):
    chars=length(body)
    dialogue=sum(length(hit.group()) for hit in DIALOGUE.finditer(body))
    narrative=DIALOGUE.sub("",body)
    sizes=[size for sentence in SENTENCES.split(body) if (size:=length(sentence))]
    clauses=[size for clause in CLAUSES.findall(narrative) if (size:=length(clause))]
    return {"characters":chars,"sentences":len(sizes),
            "sentence_lengths":{"short":sum(n<=12 for n in sizes),"medium":sum(12<n<=24 for n in sizes),
                                "long":sum(n>24 for n in sizes)},
            "median_sentence":median(sizes) if sizes else 0,
            "dialogue_percent":round(100*dialogue/max(chars,1),1),
            "paragraphs":sum(bool(line.strip()) for line in body.splitlines()),
            "median_narrative_clause":median(clauses) if clauses else 0,
            "punctuation":{mark:body.count(mark) for mark in ("，","。","？","！","；","…","—")}}


class Input(BaseModel):
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True)


class Sample(Input):
    origin:str=Field(min_length=1,max_length=240)
    permission:Literal["原创或自有权利","已获授权","核实为公版"]
    note:str=Field(min_length=1,max_length=350)
    text:str=Field(min_length=120,max_length=28000)

    @model_validator(mode="after")
    def actual_prose(self):
        if length(self.text)<120:
            raise ValueError("样稿至少需要 120 个有效文字字符")
        return self


class Baseline(Input):
    base:int=Field(ge=0)
    title:str=Field(min_length=1,max_length=100)
    viewpoint:str=Field(min_length=1,max_length=200)
    guidance:str=Field(min_length=1,max_length=1000)
    sample:Sample|None=None


class Binding(Input):
    expected:int|None=Field(ge=1)
    revision:int|None=Field(ge=1)


def read(connection,project,revision=None):
    if revision is None:
        row=connection.exec_driver_sql("""SELECT revision,content,created FROM style_baselines
            WHERE project_id=? ORDER BY revision DESC LIMIT 1""",(project,)).mappings().first()
        if not row:
            return None
    else:
        row=one(connection,"SELECT revision,content,created FROM style_baselines WHERE project_id=? AND revision=?",
                (project,revision),"此作品没有该文风基准版本")
    return {"revision":row["revision"],"created":row["created"],**json.loads(row["content"])}


def bound_version(connection,project):
    return connection.exec_driver_sql("SELECT revision FROM style_bindings WHERE project_id=?",(project,)).scalar()


def guidance(connection,project):
    pinned=bound_version(connection,project)
    if pinned is None:
        return None
    row=read(connection,project,pinned)
    return {key:row[key] for key in ("revision","title","viewpoint","guidance")}


def write(connection,project,data):
    active(connection,project)
    previous=read(connection,project)
    head=previous["revision"] if previous else 0
    if head!=data.base:
        raise Problem(409,"文风基准已变化，请刷新后再保存")
    sample=data.sample
    if not sample and not previous:
        raise Problem(422,"首个文风基准需要提交有使用权的样稿")
    evidence={"source":sample.model_dump(exclude={"text"}),"metrics":measure(sample.text),
              "sha256":hashlib.sha256(sample.text.encode()).hexdigest()} if sample else {
              key:previous[key] for key in ("source","metrics","sha256")}
    content={**data.model_dump(exclude={"base","sample"}),**evidence}
    connection.exec_driver_sql("INSERT INTO style_baselines VALUES(?,?,?,?)",
                               (project,head+1,json.dumps(content,ensure_ascii=False),now()))
    return head+1


def active(connection,project):
    one(connection,"SELECT id FROM projects WHERE id=? AND state='active'",(project,),"只有在写作品可调整文风基准")


def routes(database):
    router=APIRouter(prefix="/projects/{project}/style")

    @router.get("")
    def detail(project:str,revision:int|None=None):
        with database.engine.connect() as connection:
            connection.exec_driver_sql("BEGIN")
            one(connection,"SELECT id FROM projects WHERE id=?",(project,))
            head=read(connection,project)
            return {"head":head,"selected":read(connection,project,revision) if revision is not None else head,
                    "bound":bound_version(connection,project),
                    "history":many(connection,"SELECT revision,created FROM style_baselines WHERE project_id=? ORDER BY revision DESC",
                                   (project,))}

    @router.post("/preview")
    def preview(project:str,data:Sample):
        with database.engine.connect() as connection:
            active(connection,project)
        return measure(data.text)

    @router.put("")
    def put(project:str,data:Baseline):
        with database.write() as connection:
            return {"revision":write(connection,project,data)}

    @router.put("/binding")
    def bind(project:str,data:Binding):
        with database.write() as connection:
            active(connection,project)
            if bound_version(connection,project)!=data.expected:
                raise Problem(409,"作品正在使用的基准已变化，请刷新")
            if data.revision is None:
                connection.exec_driver_sql("DELETE FROM style_bindings WHERE project_id=?",(project,))
            else:
                read(connection,project,data.revision)
                connection.exec_driver_sql("""INSERT INTO style_bindings VALUES(?,?)
                    ON CONFLICT(project_id) DO UPDATE SET revision=excluded.revision""",(project,data.revision))
            return {"bound":data.revision}

    return router
