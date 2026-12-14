"""Local manuscript import, reversible shelving and independent working copies."""
import base64
import binascii
import hashlib
import json
import re
from io import BytesIO
from typing import Literal
from zipfile import BadZipFile, ZipFile

from docx import Document
from fastapi import APIRouter
from lxml.etree import XMLSyntaxError
from pydantic import BaseModel, ConfigDict, Field

from . import library, manuscript
from .db import Problem, many, one

HEADING = re.compile(
    r"^\s*(?:#{1,6}\s+)?(第[零〇一二三四五六七八九十百千万两\d]+[章回节](?:\s*[^\n]{0,105})|"
    r"Chapter\s+[\dIVXLCDM]+(?:\s*[^\n]{0,105})|序章|楔子|尾声|后记)\s*$",
    re.I,
)
PROJECT_STATE = Literal["active","archived","trashed"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Preview(Input):
    format: Literal["txt","md","docx"]
    content: str=Field(min_length=1,max_length=5_600_000)


class Chapter(Input):
    title: str=Field(min_length=1,max_length=120,pattern=r"\S")
    body: str=Field(max_length=120000,pattern=r"\S")


class Import(Input):
    request_key: str=Field(min_length=16,max_length=80)
    title: str=Field(min_length=1,max_length=120,pattern=r"\S")
    chapters: list[Chapter]=Field(min_length=1,max_length=120)


class Copy(Input):
    request_key: str=Field(min_length=16,max_length=80)
    title: str=Field(min_length=1,max_length=120,pattern=r"\S")


class Move(Input):
    expected: PROJECT_STATE
    state: PROJECT_STATE


def read_preview(data):
    try:
        raw=base64.b64decode(data.content,validate=True)
    except (ValueError,binascii.Error) as exc:
        raise Problem(422,"文件内容格式不正确") from exc
    if len(raw)>4_200_000:
        raise Problem(422,"一次导入文件不得大于 4.2 MB")
    notes=[]
    if data.format=="docx":
        try:
            with ZipFile(BytesIO(raw)) as archive:
                entries=archive.infolist()
                if len(entries)>500 or sum(entry.file_size for entry in entries)>20_000_000:
                    raise Problem(422,"Word 文档解压后过大，建议拆分后导入")
                if any(entry.flag_bits&1 for entry in entries):
                    raise Problem(422,"请先保存为未加密的 DOCX 文件")
                xml=archive.read("word/document.xml")
                if re.search(rb"<[a-zA-Z0-9]+:tbl(?:\s|>)",xml):
                    notes.append("Word 表格不纳入拆分后的正文。")
                if re.search(rb"<[a-zA-Z0-9]+:(?:ins|del)(?:\s|>)",xml):
                    notes.append("检测到修订记录。请在 Word 中核对并确认修订后重新导入。")
                if any(entry.filename.startswith(("word/footnotes", "word/endnotes", "word/header", "word/footer")) for entry in entries):
                    notes.append("Word 注释、页眉及页脚保留在原文件中。")
            document=Document(BytesIO(raw))
            paragraphs=[(p.text,getattr(p.style,"name",None)) for p in document.paragraphs]
            first=next((i for i,(line,_) in enumerate(paragraphs) if line.strip()),None)
            title=None
            if first is not None and paragraphs[first][1]=="Title" and any(
                    style=="Heading 1" for _,style in paragraphs[first+1:]):
                title=paragraphs.pop(first)[0].strip()
            lines=[(line,style=="Heading 1") for line,style in paragraphs]
        except (BadZipFile,KeyError,ValueError,RuntimeError,XMLSyntaxError) as exc:
            raise Problem(422,"无法读取 DOCX。请检查文件是否完整。") from exc
    else:
        try:
            text=raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            try:
                text=raw.decode("gb18030")
            except UnicodeDecodeError as exc:
                raise Problem(422,"请保存为 UTF-8 或 GB18030 编码后重新导入") from exc
        raw_lines=library.clean_body(text).split("\n")
        title=None
        first=next((i for i,line in enumerate(raw_lines) if line.strip()),None)
        if data.format=="md" and first is not None:
            if any(re.match(r"^##\s+\S",line) for line in raw_lines[first+1:]) and re.match(r"^#\s+\S",raw_lines[first]):
                title=re.sub(r"^#\s+","",raw_lines.pop(first)).strip()
            lines=[(re.sub(r"^##\s+","",line),bool(re.match(r"^##\s+\S",line))) for line in raw_lines]
        else:
            lines=[(line,False) for line in raw_lines]
    return {"chapters":split_chapters(lines),**({"title":title[:120]} if title else {}),
            **({"notes":notes} if notes else {})}


def split_chapters(lines):
    chapters=[]
    title="导入正文"
    body=[]
    for text,styled in lines:
        marked=HEADING.fullmatch(text)
        if marked or (styled and text.strip() and len(text.strip())<=120):
            if body and any(line.strip() for line in body):
                chapters.append({"title":title,"body":"\n".join(body).strip("\n")})
            title=marked[1].strip() if marked else text.strip()
            body=[]
        else:
            body.append(text)
    if any(line.strip() for line in body):
        chapters.append({"title":title,"body":"\n".join(body).strip("\n")})
    if not chapters:
        raise Problem(422,"没有找到可导入正文")
    if len(chapters)>120 or any(len(chapter["body"])>120000 for chapter in chapters) or sum(
            len(chapter["body"]) for chapter in chapters)>450000:
        raise Problem(422,"超出单次导入限制，请拆分作品后导入")
    return chapters


def fingerprint(data):
    return hashlib.sha256(json.dumps(data,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def previous_request(connection,key,expected):
    row=connection.exec_driver_sql("SELECT fingerprint,project_id FROM library_requests WHERE request_key=?", (key,)).first()
    if row and row[0]!=expected:
        raise Problem(409,"此请求标识已用于另一项导入或复制")
    return row[1] if row else None


def record_request(connection,key,digest,project):
    connection.exec_driver_sql("INSERT INTO library_requests VALUES(?,?,?)",(key,digest,project))


def import_work(connection,data):
    digest=fingerprint({"type":"import",**data.model_dump(exclude={"request_key"})})
    prior=previous_request(connection,data.request_key,digest)
    if prior:
        return prior
    if sum(len(chapter.body) for chapter in data.chapters)>450000:
        raise Problem(422,"超出单次导入限制，请拆分作品后导入")
    project=library.create_project(connection,data.title.strip(),"")
    for chapter in data.chapters:
        library.create_chapter(connection,project,chapter.title.strip(),library.clean_body(chapter.body),"legacy")
    record_request(connection,data.request_key,digest,project)
    return project


def duplicate(connection,source,data):
    digest=fingerprint({"type":"duplicate","source":source,"title":data.title})
    prior=previous_request(connection,data.request_key,digest)
    if prior:
        return prior
    state=one(connection,"""SELECT p.state,v.brief FROM projects p JOIN project_versions v
        ON v.project_id=p.id AND v.revision=p.current_revision WHERE p.id=?""",(source,))
    if state["state"]=="trashed":
        raise Problem(409,"请先从回收站恢复作品")
    project=library.create_project(connection,data.title.strip(),state["brief"])
    chapters=many(connection,"""SELECT c.id,c.title,c.planned_characters,v.body FROM chapters c
        JOIN versions v ON v.id=c.head_id WHERE c.project_id=? ORDER BY c.position""",(source,))
    for chapter in chapters:
        clone=library.create_chapter(connection,project,chapter["title"],chapter["body"],"legacy")
        connection.exec_driver_sql("UPDATE chapters SET planned_characters=? WHERE id=?", (chapter["planned_characters"],clone))
        contract=manuscript.contract(connection,chapter["id"])
        if contract:
            manuscript.save_contract(connection,clone,manuscript.Contract(base=0,**contract["content"]))
    record_request(connection,data.request_key,digest,project)
    return project


def routes(database):
    router=APIRouter(prefix="/projects")

    @router.post("/import-preview")
    def preview(data:Preview):
        return read_preview(data)

    @router.post("/import",status_code=201)
    def import_project(data:Import):
        with database.write() as connection:
            return {"id":import_work(connection,data)}

    @router.get("/{project}")
    def project_detail(project:str):
        with database.engine.connect() as connection:
            items=library.current_projects(connection,None,project)
            if not items:
                raise Problem(404,"作品不存在")
            return items[0]

    @router.put("/{project}/state")
    def move(project:str,data:Move):
        with database.write() as connection:
            old=one(connection,"SELECT state FROM projects WHERE id=?",(project,))["state"]
            if old==data.state:
                return {"state":old}
            if old!=data.expected:
                raise Problem(409,"作品状态已在其他窗口修改")
            connection.exec_driver_sql("UPDATE projects SET state=? WHERE id=?",(data.state,project))
            return {"state":data.state}

    @router.post("/{project}/copy",status_code=201)
    def copy(project:str,data:Copy):
        with database.write() as connection:
            return {"id":duplicate(connection,project,data)}

    return router
