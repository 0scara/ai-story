"""Generate a long chapter in resumable sections before creating a single proposal."""
import json
import math
import re

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import knowledge
from .db import many, now, one
from .models import LocalModel, ModelFailure, check_budget, generate

SEGMENT_TARGET = 700
LONG_THRESHOLD = 700
MAX_ATTEMPTS = 3


class Segment(BaseModel):
    model_config = ConfigDict(extra="forbid",str_strip_whitespace=True)
    body:str=Field(min_length=1,max_length=1500)


def counts(text):
    return sum(not char.isspace() for char in text)


def full_sentences(text,minimum,maximum):
    saved=None
    for end in re.finditer(r'[。！？!?]+[”’」』）】]*',text):
        prefix=text[:end.end()]
        length=counts(prefix)
        if length>maximum:
            break
        if length>=minimum:
            saved=prefix
    return saved


def rows(connection,job):
    return many(connection,"SELECT * FROM draft_segments WHERE job_id=? ORDER BY position",(job,))


def triggered(job):
    return job["kind"]=="draft" and job["snapshot"]["data"]["target"]>LONG_THRESHOLD


def progress(connection,job):
    if not triggered(job):
        return None
    target=job["snapshot"]["data"]["target"]
    chapters=rows(connection,job["id"])
    parts=[row for row in chapters if row["body"] is not None]
    draft="\n\n".join(row["body"] for row in parts)
    return {"planned":math.ceil(target/SEGMENT_TARGET),"completed":len(parts),"characters":counts(draft),
            "preview":draft if job["state"] in ("paused","failed","cancelled") else "",
            "may_resume":len(parts)<math.ceil(target/SEGMENT_TARGET)+2 and (
                not chapters or chapters[-1]["body"] is not None or chapters[-1]["attempts"]<MAX_ATTEMPTS
            )}


def aggregate(rows):
    results=[json.loads(row["result"]) for row in rows]
    aggregate={**results[-1]}
    for key in ("input_tokens","output_tokens","elapsed_ms"):
        values=[r.get(key) for r in results]
        aggregate[key]=sum(values) if all(isinstance(value,int) for value in values) else None
    aggregate["segments"]=len(results)
    aggregate["trimmed_segments"]=sum(bool(row.get("sentence_boundary_trim")) for row in results)
    return aggregate


def update(connection,task,state,error=None):
    connection.exec_driver_sql("UPDATE creative_jobs SET state=?,error=?,updated=? WHERE id=?",
                               (state,error,now(),task))


def run_segment(database,job):
    task=job["id"]
    target=job["snapshot"]["data"]["target"]
    planned=math.ceil(target/SEGMENT_TARGET)
    with database.write() as connection:
        state=one(connection,"SELECT state FROM creative_jobs WHERE id=?",(task,))["state"]
        if state=="pausing":
            update(connection,task,"paused")
            return
        if state!="running":
            return
        chapter=one(connection,"SELECT project_id,position FROM chapters WHERE id=?",(job["chapter_id"],))
        revision,_,_,protected=knowledge.chapter_scope(connection,chapter["project_id"],chapter["position"])
        if revision!=job["snapshot"]["data"].get("knowledge_revision",0):
            update(connection,task,"failed","作品的知情范围已经变更，请重新建立任务")
            return
        saved=rows(connection,task)
        parts=[row for row in saved if row["body"] is not None]
        current=len(parts)+1
        prior="\n\n".join(row["body"] for row in parts)
        written=counts(prior)
        remaining=target-written
        slots=max(0,planned-current)
        available=math.floor(target*1.10)-written-100*slots
        segment_target=max(90,min(750,math.ceil(remaining/(slots+1))))
        maximum=min(available,math.ceil(segment_target*1.36)) if slots else available
        minimum=max(65,segment_target//2) if slots else max(65,math.ceil(target*0.90)-written)
        if maximum<minimum:
            update(connection,task,"failed",f"已保存 {written} 字符，无法在本章字数上限内继续补写")
            return
        item=saved[-1] if saved and saved[-1]["body"] is None else None
        attempts=(item["attempts"] if item else 0)+1
        if attempts>MAX_ATTEMPTS:
            update(connection,task,"failed","分段调用次数已达上限")
            return
        connection.exec_driver_sql("""INSERT INTO draft_segments(job_id,position,attempts,target) VALUES(?,?,?,?)
            ON CONFLICT(job_id,position) DO UPDATE SET attempts=excluded.attempts""",
            (task,current,attempts,segment_target))
    snapshot=job["snapshot"]
    config=LocalModel.model_validate(snapshot["model"])
    config=config.model_copy(update={"max_output":min(config.max_output,1600,max(240,maximum+120))})
    form={
        "位置":f"第 {current} 段，共 {planned} 个计划段",
        "本段目标字符数":segment_target,
        "本段字数硬范围":f"{minimum} 到 {maximum} 字符。中文标点也计入，禁止超过上限。","已保存字符数":written,
        "行动":("本段推进合同目标并完成本章结尾。" if current==planned else
                "仅推进属于这一段的情节，保持既定视角，不要提前写完整结尾。" if current<planned else
                "补写必要的过渡或结尾余韵。保留原有结局，不开辟新情节。"),
        "已完成正文末尾":prior[-1800:],
        "要求":"接续末尾，禁止复述已写的情节、章名和说明。用动作与对白展开，输出足量的正文段落。",
    }
    if item and item["error"]:
        form["校验提示"]=item["error"]
    if item and item["overflow"]:
        form["上一版待压缩正文"]=item["overflow"]
        form["修订要求"]="缩短上版，保留关键事件及结尾，减少环境描写和反复解释，再输出压缩后的完整本段。"
    form=knowledge.masked(form,protected)
    overflow=None
    try:
        while True:
            messages=[*snapshot["messages"],{"role":"user","content":json.dumps(form,ensure_ascii=False)}]
            try:
                check_budget(config,messages)
                break
            except ModelFailure:
                tail=form["已完成正文末尾"]
                if tail:
                    form["已完成正文末尾"]=tail[len(tail)//2+1:]
                elif "上一版待压缩正文" in form:
                    del form["上一版待压缩正文"]
                else:
                    raise
        schema=Segment.model_json_schema()
        schema["properties"]["body"]["maxLength"]=min(1500,maximum+50)
        payload,metadata=generate(config,messages,schema)
        body=Segment.model_validate_json(payload).body
        if any(term.casefold() in body.casefold() for term in protected):
            raise ValueError("本段提前揭露了受保护信息，请重写本段")
        actual=counts(body)
        if actual>maximum:
            overflow=body
            trimmed=full_sentences(body,minimum,maximum) if slots else None
            if trimmed:
                body=trimmed
                metadata["sentence_boundary_trim"]=True
                metadata["generated_characters"]=actual
                metadata["retained_characters"]=counts(trimmed)
                overflow=None
            else:
                raise ValueError(f"上次正文 {actual} 字符，本次必须为 {minimum} 至 {maximum} 字符")
        elif actual<minimum:
            raise ValueError(f"上次正文 {actual} 字符，本次必须为 {minimum} 至 {maximum} 字符")
        if any(row["body"].strip()==body.strip() for row in parts):
            raise ValueError("此段与前面已经保存的段落完全重复")
        error=None
        retry=False
    except ModelFailure as exc:
        body=metadata=None
        error=str(exc)
        retry=attempts<MAX_ATTEMPTS and (exc.transient or error=="模型输出被截断")
    except (ValidationError,ValueError) as exc:
        body=metadata=None
        error="本段未返回有效的正文 JSON" if isinstance(exc,ValidationError) else str(exc)
        retry=attempts<MAX_ATTEMPTS
    with database.write() as connection:
        state=one(connection,"SELECT state FROM creative_jobs WHERE id=?",(task,))["state"]
        connection.exec_driver_sql("""UPDATE draft_segments SET body=?,result=?,error=?,overflow=?
            WHERE job_id=? AND position=?""",(body,json.dumps(metadata) if metadata else None,error,overflow,task,current))
        if state=="cancelled":
            return
        if body is None:
            update(connection,task,"paused" if state=="pausing" else "queued" if retry else "failed",error)
            return
        actual=counts(prior)+counts(body)
        if current>=planned and math.ceil(target*0.9)<=actual<=math.floor(target*1.10):
            all_saved=rows(connection,task)
            result={"data":{"body":"\n\n".join(row["body"] for row in all_saved)},
                    "model_result":aggregate(all_saved)}
            connection.exec_driver_sql("UPDATE creative_jobs SET output=? WHERE id=?",
                                       (json.dumps(result,ensure_ascii=False),task))
            next_state="review"
        elif current>=planned+2:
            next_state="failed"
            error=f"已保存 {actual} 字符，未达到当前章节目标的 90%"
        else:
            next_state="queued"
        update(connection,task,"paused" if state=="pausing" else next_state,error)
