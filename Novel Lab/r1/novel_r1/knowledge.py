"""Author-approved facts, chapter-level disclosure and character belief timelines."""
import json
import re
from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .db import Problem, many, now, one


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


Term = Annotated[str, Field(min_length=2, max_length=80)]


class Belief(Input):
    character: str = Field(min_length=1, max_length=60)
    chapter_id: str
    state: Literal["知道","推测","不知道","误解"]
    perception: str = Field(default="", max_length=240)


class Secret(Input):
    title: str = Field(min_length=1, max_length=100)
    truth: str = Field(min_length=1, max_length=600)
    reveal_at: str | None = None
    public_fact: str = Field(default="", max_length=400)
    reader_evidence: str = Field(default="", max_length=400)
    terms: list[Term] = Field(default_factory=list, max_length=8)
    beliefs: list[Belief] = Field(default_factory=list, max_length=24)

    @model_validator(mode="after")
    def timeline(self):
        if bool(self.reveal_at) != bool(self.public_fact):
            raise ValueError("揭露章节与读者能知道的信息须同时填写")
        if self.reader_evidence and not self.reveal_at:
            raise ValueError("请先选择计划揭露章节")
        keys=[(item.character.casefold(),item.chapter_id) for item in self.beliefs]
        if len(set(keys))!=len(keys):
            raise ValueError("同一人物在同一章只能记录一个知情状态")
        if any(item.state in ("推测","误解") and not item.perception for item in self.beliefs):
            raise ValueError("推测或误解请填写人物的实际判断")
        if len({term.casefold() for term in self.terms})!=len(self.terms):
            raise ValueError("提前揭露检查语句不能重复")
        return self


class Timeline(Input):
    base: int = Field(ge=0)
    secrets: list[Secret] = Field(default_factory=list, max_length=80)


def current(connection, project):
    row=connection.exec_driver_sql("""SELECT revision,content FROM story_knowledge
        WHERE project_id=? ORDER BY revision DESC LIMIT 1""",(project,)).mappings().first()
    return (row["revision"],json.loads(row["content"])) if row else (0,[])


def positions(connection, project):
    return {row["id"]:row["position"] for row in many(connection,
        "SELECT id,position FROM chapters WHERE project_id=?",(project,))}


def write(connection, project, data):
    one(connection,"SELECT id FROM projects WHERE id=? AND state='active'",(project,),"只有在写作品可以保存知情记录")
    previous,prior=current(connection,project)
    if data.base!=previous:
        raise Problem(409,"知情记录已经变更，请刷新并核对")
    chapters=positions(connection,project)
    titles={record.title.casefold() for record in data.secrets}
    if len(titles)!=len(data.secrets):
        raise Problem(422,"秘密名称不能重复")
    for record in data.secrets:
        if (record.reveal_at and record.reveal_at not in chapters
                or any(item.chapter_id not in chapters for item in record.beliefs)):
            raise Problem(422,"揭露和获知章节必须属于当前作品")
    records=[item.model_dump() for item in data.secrets]
    prior_verified=verified_reveals(connection,project,prior)
    new_verified=verified_reveals(connection,project,records)
    payload=json.dumps(records,ensure_ascii=False)
    connection.exec_driver_sql("INSERT INTO story_knowledge VALUES(?,?,?,?)",(project,previous+1,payload,now()))
    official=many(connection,"""SELECT c.position,v.body FROM chapters c
        JOIN official_chapters o ON o.chapter_id=c.id JOIN formal_commits f ON f.id=o.commit_id
        JOIN versions v ON v.id=f.version_id WHERE c.project_id=? ORDER BY c.position""",(project,))
    for row in official:
        lowered=row["body"].casefold()
        old=scope_details(prior,chapters,prior_verified,row["position"])
        new=scope_details(records,chapters,new_verified,row["position"])
        if old[:2]!=new[:2] or any(term.casefold() in lowered for term in new[2]):
            connection.exec_driver_sql("""UPDATE official_chapters SET needs_review=1 WHERE chapter_id IN (
                SELECT id FROM chapters WHERE project_id=? AND position>=?)""",(project,row["position"]))
            break
    return previous+1


def protected_terms(reveal, public_fact, terms, position):
    if reveal is None or reveal>position:
        return terms
    return [term for term in terms if term.casefold() not in public_fact]


def verified_reveals(connection,project,records):
    if not any(record.get("reader_evidence") for record in records):
        return set()
    bodies={row["id"]:row["body"] for row in many(connection,"""SELECT c.id,v.body FROM chapters c
        JOIN official_chapters o ON o.chapter_id=c.id AND o.needs_review=0
        JOIN formal_commits f ON f.id=o.commit_id JOIN versions v ON v.id=f.version_id
        WHERE c.project_id=?""",(project,))}
    return {row["title"] for row in records if row.get("reader_evidence")
            and row["reader_evidence"] in bodies.get(row["reveal_at"],"")}


def chapter_scope(connection, project, position):
    revision,records=current(connection,project)
    if not records:
        return revision,[],[],[]
    chapters=positions(connection,project)
    verified=verified_reveals(connection,project,records)
    return (revision,*scope_details(records,chapters,verified,position))


def scope_details(records,chapters,verified,position):
    visible=[]
    characters=[]
    hidden=[]
    for index,record in enumerate(records,1):
        reveal=chapters.get(record["reveal_at"])
        reader_visible=reveal is not None and (reveal==position or (reveal<position and record["title"] in verified))
        if reader_visible:
            visible.append({"信息":record["public_fact"],"本章计划揭露":reveal==position,
                            "前文已有正式原文证据":reveal<position and record["title"] in verified})
        hidden.extend(protected_terms(reveal if reader_visible else None,record["public_fact"].casefold(),record["terms"],position))
        eligible=sorted((item for item in record["beliefs"] if chapters.get(item["chapter_id"],position+1)<=position),
                        key=lambda item:chapters[item["chapter_id"]])
        latest={item["character"].casefold():item for item in eligible}
        for item in latest.values():
            # An informed actor can use only the in-scope account recorded for that actor.
            perception=item["perception"]
            characters.append({"人物":item["character"],"状态":item["state"],"信息编号":index,
                "对应的公开信息":record["public_fact"] if reader_visible else "",
                "其掌握的信息":perception if item["state"]!="不知道" else ""})
    return visible,characters,list(dict.fromkeys(hidden))


def masked(value,terms):
    if isinstance(value,str):
        for term in sorted(terms,key=len,reverse=True):
            value=re.sub(re.escape(term),"〔未揭露〕",value,flags=re.IGNORECASE)
        return value
    if isinstance(value,list):
        return [masked(item,terms) for item in value]
    if isinstance(value,dict):
        return {key:masked(item,terms) for key,item in value.items()}
    return value


def context(connection, chapter, payload, *, audit=False):
    revision,visible,beliefs,hidden=chapter_scope(connection,chapter["project_id"],chapter["position"])
    if audit and revision:
        facts=[{"名称":key,"值":value} for key,value in payload["earlier_facts"].items()]
        payload={**payload,"earlier_facts":facts}
    result=masked(payload,hidden)
    if audit:
        result["body"]=payload["body"]
    if revision:
        result["知情范围"]={"读者在本章可知":masked(visible,hidden),"人物本章的认知":masked(beliefs,hidden)}
    return revision,result


def leaks(connection,chapter,body):
    *_,hidden=chapter_scope(connection,chapter["project_id"],chapter["position"])
    lowered=body.casefold()
    return [term for term in hidden if term.casefold() in lowered]


def routes(database):
    router=APIRouter(prefix="/projects/{project}/story-knowledge")

    @router.get("")
    def get(project:str,revision:int|None=None):
        with database.engine.connect() as connection:
            connection.exec_driver_sql("BEGIN")
            one(connection,"SELECT id FROM projects WHERE id=?",(project,))
            head,secrets=current(connection,project)
            if revision is not None:
                saved=one(connection,"SELECT content FROM story_knowledge WHERE project_id=? AND revision=?",(project,revision))
                secrets=json.loads(saved["content"])
            history=many(connection,"SELECT revision,created FROM story_knowledge WHERE project_id=? ORDER BY revision DESC LIMIT 30",(project,))
            return {"head":head,"revision":revision if revision is not None else head,"secrets":secrets,"history":history,
                    "verified":sorted(verified_reveals(connection,project,secrets))}

    @router.put("")
    def put(project:str,data:Timeline):
        with database.write() as connection:
            return {"revision":write(connection,project,data)}

    return router
