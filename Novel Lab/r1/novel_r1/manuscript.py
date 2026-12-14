"""Manual chapter quality gates, formal versions and exports."""
import hashlib
import json
from collections import Counter
from io import BytesIO
from pathlib import Path
from urllib.parse import quote
from zipfile import ZIP_DEFLATED, ZipFile

from docx import Document
from fastapi import APIRouter
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from . import debt, knowledge
from . import covers, editions
from .db import Problem, many, now, one
from .library import chapter_at, identifier, read_version


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ContractContent(Input):
    pov: str = Field(min_length=1,max_length=100)
    setting: str = Field(min_length=1,max_length=300)
    goal: str = Field(min_length=1,max_length=500)
    required: list[str] = Field(default_factory=list,max_length=12)
    forbidden: list[str] = Field(default_factory=list,max_length=12)
    information: str = Field(max_length=800)
    emotion: str = Field(min_length=1,max_length=300)
    foreshadowing: str = Field(max_length=800)
    ending: str = Field(min_length=1,max_length=500)


class Contract(ContractContent):
    base: int = Field(ge=0)

class Fact(Input):
    key: str = Field(min_length=1,max_length=160)
    value: str = Field(min_length=1,max_length=600)
    evidence: str = Field(min_length=1,max_length=600)
    replaces: str | None = Field(default=None,max_length=600)


class Commit(Input):
    base: str = Field(min_length=1,max_length=80)
    contract_revision: int = Field(ge=1)
    request_key: str = Field(min_length=16,max_length=80)
    review: str = Field(min_length=1,max_length=2000)
    facts: list[Fact] = Field(default_factory=list,max_length=50)


def contract(connection, chapter):
    row = connection.exec_driver_sql("""SELECT revision,content,created FROM chapter_contracts
        WHERE chapter_id=? ORDER BY revision DESC LIMIT 1""",(chapter,)).mappings().first()
    return None if row is None else {**row,"content":json.loads(row["content"])}


def save_contract(connection, chapter, data):
    one(connection,"SELECT id FROM chapters WHERE id=?",(chapter,))
    previous=contract(connection,chapter)
    revision=(previous or {}).get("revision",0)
    if revision!=data.base:
        raise Problem(409,"创作合同已在其他窗口更新")
    normalized={}
    for field in ("required","forbidden"):
        terms=[s.strip() for s in getattr(data,field)]
        if any(not term or len(term)>120 for term in terms) or len(terms)!=len(set(terms)):
            raise Problem(422,"合同检查词须非空、互不重复，每项最多 120 字符")
        normalized[field]=terms
    if set(normalized["required"])&set(normalized["forbidden"]):
        raise Problem(422,"同一检查词不能同时要求出现和禁止出现")
    content={**data.model_dump(exclude={"base"}),**normalized}
    if previous and content==previous["content"]:
        return revision
    connection.exec_driver_sql("INSERT INTO chapter_contracts VALUES(?,?,?,?)",
                               (chapter,revision+1,json.dumps(content,ensure_ascii=False),now()))
    # Changing the currently bound contract requires reviewing this chapter and its downstream chapters.
    if connection.exec_driver_sql("SELECT 1 FROM official_chapters WHERE chapter_id=?",(chapter,)).scalar():
        mark_review(connection,chapter,include_current=True)
    return revision+1


def mark_review(connection, chapter, include_current=False):
    cmp=">=" if include_current else ">"
    connection.exec_driver_sql(f"""UPDATE official_chapters SET needs_review=1 WHERE chapter_id IN (
        SELECT c.id FROM chapters c JOIN chapters origin ON c.project_id=origin.project_id
        WHERE origin.id=? AND c.position {cmp} origin.position)""",(chapter,))


def confirmed_facts(connection, project, before=None):
    rows=many(connection,"""SELECT fact_key,value,evidence,chapter_id,version_id,chapter_title,commit_id FROM (
        SELECT f.*,c.id AS chapter_id,c.title AS chapter_title,p.version_id,
            ROW_NUMBER() OVER(PARTITION BY f.fact_key ORDER BY c.position DESC) AS ranking
        FROM formal_facts f JOIN official_chapters o ON o.commit_id=f.commit_id
        JOIN chapters c ON c.id=o.chapter_id JOIN formal_commits p ON p.id=o.commit_id
        WHERE c.project_id=? AND o.needs_review=0 AND (? IS NULL OR c.position<?))
        WHERE ranking=1 ORDER BY fact_key""",(project,before,before))
    return rows


def unreviewed_predecessors(connection, chapter):
    return connection.exec_driver_sql("""SELECT 1 FROM chapters c
        LEFT JOIN official_chapters o ON o.chapter_id=c.id
        WHERE c.project_id=? AND c.position<? AND (o.commit_id IS NULL OR o.needs_review=1) LIMIT 1""",
        (chapter["project_id"],chapter["position"])).scalar()


def earlier_commits(connection,chapter):
    return [row["commit_id"] for row in many(connection,"""SELECT o.commit_id FROM chapters c
        JOIN chapters current ON current.project_id=c.project_id AND c.position<current.position
        JOIN official_chapters o ON o.chapter_id=c.id AND o.needs_review=0
        WHERE current.id=? ORDER BY c.position""",(chapter,))]


def latest_audit(connection,chapter,version,revision):
    row=connection.exec_driver_sql("""SELECT job_id,content,created FROM chapter_audits
        WHERE chapter_id=? AND version_id=? AND contract_revision=? ORDER BY rowid DESC LIMIT 1""",
        (chapter,version,revision)).mappings().first()
    if not row:
        return None
    content=json.loads(row["content"])
    if content["earlier_commits"]!=earlier_commits(connection,chapter):
        return None
    project=one(connection,"SELECT project_id FROM chapters WHERE id=?",(chapter,))["project_id"]
    if content.get("knowledge_revision",0)!=knowledge.current(connection,project)[0]:
        return None
    return {**row,"content":content}


def check(connection, chapter, version, info):
    body=version["body"]
    failures=[]
    if unreviewed_predecessors(connection,chapter):
        failures.append("请先完成前序章节定稿与复核")
    if not body.strip():
        failures.append("正文为空")
    if info is None:
        failures.append("请先保存创作合同")
    else:
        failures.extend("缺少必含文字「"+term+"」" for term in info["content"]["required"] if term not in body)
        failures.extend("发现禁用文字「"+term+"」" for term in info["content"]["forbidden"] if term in body)
        audit=latest_audit(connection,chapter["id"],version["id"],info["revision"])
        if audit:
            failures.extend("审稿阻断："+issue["issue"] for issue in audit["content"]["issues"] if issue["severity"]=="阻断")
        else:
            required_recheck=connection.exec_driver_sql("""WITH RECURSIVE
                approved(id) AS (
                    SELECT f.version_id FROM official_chapters o JOIN formal_commits f ON f.id=o.commit_id
                    WHERE o.chapter_id=?
                ), lineage(id,parent_id) AS (
                    SELECT id,parent_id FROM versions WHERE id=?
                    UNION ALL
                    SELECT v.id,v.parent_id FROM versions v JOIN lineage l ON v.id=l.parent_id
                    WHERE l.id IS NOT (SELECT id FROM approved)
                )
                SELECT 1 FROM lineage l JOIN proposals p ON p.result_id=l.id
                JOIN audit_repairs r ON r.task_id=p.task_id
                WHERE p.state='accepted' AND l.id IS NOT (SELECT id FROM approved)
                  AND NOT EXISTS (SELECT 1 FROM chapter_audits a WHERE a.job_id=r.post_audit_id)
                LIMIT 1""",(chapter["id"],version["id"])).scalar()
            if required_recheck:
                failures.append("定向修订后的工作稿需完成复审")
            priors=many(connection,"""WITH RECURSIVE origin(id,parent_id,depth) AS (
                SELECT id,COALESCE(restored_from,parent_id),0 FROM versions WHERE id=?
                UNION ALL
                SELECT v.id,COALESCE(v.restored_from,v.parent_id),o.depth+1
                FROM versions v JOIN origin o ON v.id=o.parent_id
            ), nearest AS (
                SELECT a.rowid FROM origin o JOIN chapter_audits a ON a.version_id=o.id
                ORDER BY o.depth,a.rowid DESC LIMIT 1
            )
                SELECT content FROM chapter_audits WHERE rowid IN (
                    SELECT max(a.rowid) FROM chapter_audits a WHERE a.chapter_id=?
                    UNION SELECT rowid FROM nearest
                    UNION
                    SELECT max(a.rowid) FROM chapter_audits a JOIN versions v ON a.version_id=v.id
                    WHERE a.chapter_id=? AND v.body=?)""",(version["id"],chapter["id"],chapter["id"],body))
            if not required_recheck and any(item["severity"]=="阻断" for row in priors
                                           for item in json.loads(row["content"])["issues"]):
                failures.append("上一轮审稿有阻断问题，请复审当前正文后定稿")
    failures.extend("发现计划揭露前的原文「"+term+"」" for term in knowledge.leaks(connection,chapter,body))
    repeated=Counter(line.strip() for line in body.splitlines() if len(line.strip())>=12)
    if any(n>1 for n in repeated.values()):
        failures.append("存在完全重复的正文段落")
    if body.strip() and connection.exec_driver_sql("""SELECT 1 FROM official_chapters o
        JOIN chapters c ON c.id=o.chapter_id JOIN formal_commits f ON f.id=o.commit_id
        JOIN versions v ON v.id=f.version_id WHERE c.project_id=? AND c.id<>? AND v.body=? LIMIT 1""",
        (chapter["project_id"],chapter["id"],body)).scalar():
        failures.append("正文与同作品其他正式章节完全重复")
    return failures


def record_commit(connection, chapter, data):
    payload=json.dumps(data.model_dump(exclude={"request_key"}),ensure_ascii=False,sort_keys=True)
    fingerprint=hashlib.sha256(payload.encode()).hexdigest()
    previous=connection.exec_driver_sql("SELECT id,chapter_id,fingerprint FROM formal_commits WHERE request_key=?",
                                       (data.request_key,)).mappings().first()
    if previous:
        if previous["chapter_id"]!=chapter or previous["fingerprint"]!=fingerprint:
            raise Problem(409,"此请求标识已用于另一项定稿")
        return previous["id"]
    row=chapter_at(connection,chapter,data.base)
    working=read_version(connection,chapter,data.base)
    lock=contract(connection,chapter)
    if not lock or lock["revision"]!=data.contract_revision:
        raise Problem(409,"定稿所用的创作合同已变更")
    problems=check(connection,row,working,lock)
    if problems:
        raise Problem(422,"；".join(problems))
    canonical={fact["fact_key"]:fact["value"] for fact in confirmed_facts(connection,row["project_id"],row["position"])}
    if len({f.key for f in data.facts})!=len(data.facts):
        raise Problem(422,"同次提交的事实名称不能重复")
    for fact in data.facts:
        if fact.evidence not in working["body"]:
            raise Problem(422,f"事实「{fact.key}」的证据不在正文中")
        previous_value=canonical.get(fact.key)
        if previous_value is not None and previous_value!=fact.value and previous_value!=fact.replaces:
            raise Problem(409,f"事实「{fact.key}」和前章记录冲突，请填写要替换的确切旧值")
        if fact.replaces is not None and fact.replaces!=previous_value:
            raise Problem(409,f"事实「{fact.key}」替换所用旧值已变更")
    parent=connection.exec_driver_sql("SELECT commit_id FROM official_chapters WHERE chapter_id=?",(chapter,)).scalar()
    commit=identifier()
    connection.exec_driver_sql("INSERT INTO formal_commits VALUES(?,?,?,?,?,?,?,?,?)",
        (commit,chapter,data.base,data.contract_revision,parent,data.request_key,fingerprint,data.review,now()))
    if data.facts:
        connection.exec_driver_sql("INSERT INTO formal_facts VALUES(?,?,?,?)",
            [(commit,f.key,f.value,f.evidence) for f in data.facts])
    connection.exec_driver_sql("""INSERT INTO official_chapters VALUES(?,?,0)
        ON CONFLICT(chapter_id) DO UPDATE SET commit_id=excluded.commit_id,needs_review=0""",(chapter,commit))
    mark_review(connection,chapter)
    return commit


def export_manuscript(connection, project, format):
    info,chapters=editions.finished_chapters(connection,project)
    title=info["title"]
    if format=="epub":
        return editions.epub(project,title,chapters,covers.for_export(covers.active(connection,project))),"application/epub+zip",title
    if format=="docx":
        editions.xml_check(title,*(part for c in chapters for part in (c["title"],c["body"])))
        doc=Document()
        doc.add_heading(title,0)
        for chapter in chapters:
            doc.add_heading(chapter["title"],1)
            for line in chapter["body"].split("\n"):
                doc.add_paragraph(line)
        stream=BytesIO()
        doc.save(stream)
        return stream.getvalue(),"application/vnd.openxmlformats-officedocument.wordprocessingml.document",title
    prefix,heading=("# ","## ") if format=="md" else ("","")
    sections=[prefix+title]+[heading+c["title"]+"\n\n"+c["body"] for c in chapters]
    return "\n\n".join(sections).encode(),("text/markdown" if format=="md" else "text/plain"),title


def book_review(connection,project):
    one(connection,"SELECT id FROM projects WHERE id=?",(project,))
    chapters=many(connection,"""SELECT c.title,c.id,c.position,o.needs_review,v.body
        FROM chapters c LEFT JOIN official_chapters o ON o.chapter_id=c.id
        LEFT JOIN formal_commits f ON f.id=o.commit_id LEFT JOIN versions v ON v.id=f.version_id
        WHERE c.project_id=? ORDER BY c.position""",(project,))
    blockers=[{"chapter":row["id"],"title":row["title"],
               "issue":"正式稿待复核" if row["needs_review"] else "章节尚未定稿"}
              for row in chapters if row["body"] is None or row["needs_review"]]
    repeats=[]
    seen={}
    for chapter in chapters:
        if not chapter["body"] or chapter["needs_review"]:
            continue
        for text in dict.fromkeys(line.strip() for line in chapter["body"].splitlines()):
            if len(text)<40:
                continue
            earlier=seen.setdefault(text,chapter)
            if earlier["id"]!=chapter["id"] and len(repeats)<50:
                repeats.append({"first_id":earlier["id"],"first_title":earlier["title"],
                    "second_id":chapter["id"],"second_title":chapter["title"],"evidence":text[:120]})
    _,records=knowledge.current(connection,project)
    verified=knowledge.verified_reveals(connection,project,records)
    chapter_names={row["id"]:row["title"] for row in chapters}
    disclosures=[{"chapter":row["reveal_at"],"title":chapter_names.get(row["reveal_at"],"计划章节")}
        for row in records if row["reveal_at"] and row["title"] not in verified]
    owed=sum(item["state"] in debt.OPEN for item in debt.listing(connection,project))
    return {"chapters":len(chapters),"blockers":blockers,"repeats":repeats,
            "unverified_disclosures":disclosures,"open_debt":owed}


def routes(database):
    router=APIRouter()

    @router.get("/chapters/{chapter}/publication")
    def publication(chapter:str):
        with database.engine.connect() as connection:
            connection.exec_driver_sql("BEGIN")
            row=one(connection,"SELECT * FROM chapters WHERE id=?",(chapter,))
            version=read_version(connection,chapter,row["head_id"])
            current=contract(connection,chapter)
            official=connection.exec_driver_sql("""SELECT o.needs_review,f.* FROM official_chapters o
                JOIN formal_commits f ON f.id=o.commit_id WHERE o.chapter_id=?""",(chapter,)).mappings().first()
            facts=many(connection,"SELECT fact_key,value,evidence FROM formal_facts WHERE commit_id=? ORDER BY fact_key",
                       (official["id"],)) if official else []
            history=many(connection,"SELECT id,version_id,contract_revision,created FROM formal_commits WHERE chapter_id=? ORDER BY rowid DESC",(chapter,))
            audit=latest_audit(connection,chapter,version["id"],current["revision"]) if current else None
            return {"contract":current,"head":row["head_id"],"official":dict(official) if official else None,
                    "audit":audit,"has_unreviewed_predecessors":bool(unreviewed_predecessors(connection,row)),"has_body":bool(version["body"].strip()),"planned_characters":row["planned_characters"],
                    "issues":check(connection,row,version,current),"facts":facts,"history":history}

    @router.put("/chapters/{chapter}/contract")
    def new_contract(chapter:str,data:Contract):
        with database.write() as connection:
            return {"revision":save_contract(connection,chapter,data)}

    @router.post("/chapters/{chapter}/publication",status_code=201)
    def finalize(chapter:str,data:Commit):
        with database.write() as connection:
            return {"id":record_commit(connection,chapter,data)}

    @router.get("/projects/{project}/facts")
    def facts(project:str):
        with database.engine.connect() as connection:
            one(connection,"SELECT id FROM projects WHERE id=?",(project,))
            return confirmed_facts(connection,project)

    @router.get("/projects/{project}/export/{format}")
    def export(project:str,format:str):
        if format not in ("txt","md","docx","epub"):
            raise Problem(404,"未知正文导出格式")
        with database.engine.connect() as connection:
            connection.exec_driver_sql("BEGIN")
            body,media,title=export_manuscript(connection,project,format)
            return Response(body,media_type=media,headers={
                "Content-Disposition":f"attachment; filename*=UTF-8''{quote(title+'.'+format,safe='')}"
            })

    @router.get("/projects/{project}/book-review")
    def review_book(project:str):
        with database.engine.connect() as connection:
            connection.exec_driver_sql("BEGIN")
            return book_review(connection,project)

    @router.get("/projects/{project}/release")
    def release(project:str):
        with database.engine.connect() as connection:
            connection.exec_driver_sql("BEGIN")
            one(connection,"SELECT id FROM projects WHERE id=?",(project,))
            latest=connection.exec_driver_sql("""SELECT revision,signature,content,created FROM release_versions
                WHERE project_id=? ORDER BY revision DESC LIMIT 1""",(project,)).mappings().first()
            if not latest:
                return {"latest":None,"current":False}
            try:
                info,chapters=editions.finished_chapters(connection,project)
                current=editions.signature(info,chapters)==latest["signature"]
            except Problem as exc:
                if exc.status!=409:
                    raise
                current=False
            return {"latest":{**latest,"content":json.loads(latest["content"])},"current":current}

    @router.get("/projects/{project}/release.zip")
    def release_zip(project:str):
        with database.engine.connect() as connection:
            connection.exec_driver_sql("BEGIN")
            info,chapters=editions.finished_chapters(connection,project)
            release=one(connection,"""SELECT signature,content FROM release_versions
                WHERE project_id=? ORDER BY revision DESC LIMIT 1""",(project,),"请先生成并确认成品资料")
            if release["signature"]!=editions.signature(info,chapters):
                raise Problem(409,"正文或设定已变更，请重新确认成品资料")
            metadata=json.loads(release["content"])
            stream=BytesIO()
            with ZipFile(stream,"w",compression=ZIP_DEFLATED) as bundle:
                for fmt in ("txt","md","docx","epub"):
                    bundle.writestr("正文."+fmt,export_manuscript(connection,project,fmt)[0])
                bundle.writestr("发布资料.md","\n\n".join(
                    ["# "+metadata["title"],metadata["summary"],metadata["description"],
                     "标签 "+"、".join(metadata["tags"]),metadata["recommendation"]]))
                bundle.writestr("封面设计.txt",metadata["cover_brief"])
                debt_report=debt.list_open_report(connection,project)
                if debt_report:
                    bundle.writestr("质量复核.md",debt_report)
                cover=covers.for_export(covers.active(connection,project))
                if cover:
                    bundle.writestr("封面"+Path(covers.filename(cover)).suffix,cover["data"])
                else:
                    bundle.writestr("缺失资产.txt","尚未选择正式封面图片。封面设计说明已包含在成品包中。")
            return Response(stream.getvalue(),media_type="application/zip",headers={
                "Content-Disposition":f"attachment; filename*=UTF-8''{quote(info['title']+'.zip',safe='')}"
            })

    return router
