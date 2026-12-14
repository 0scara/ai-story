"""Summarize project history from recorded audits, approvals and provider usage."""
import json
from collections import Counter

from fastapi import APIRouter

from .db import many, one


def report(connection,project):
    one(connection,"SELECT id FROM projects WHERE id=?",(project,))
    decisions=Counter()
    samples=[]
    locked_styles=Counter()
    revisions=many(connection,"""SELECT t.id,t.chapter_id,CASE WHEN t.state IN ('cancelled','paused') THEN t.state ELSE p.state END AS state,
        p.model_result,t.snapshot
        FROM tasks t JOIN chapters c ON c.id=t.chapter_id JOIN proposals p ON p.task_id=t.id
        WHERE c.project_id=? ORDER BY t.rowid DESC""",(project,))
    for row in revisions:
        decisions[row["state"]]+=1
        snapshot=json.loads(row["snapshot"])
        baseline=snapshot.get("style_baseline")
        if baseline and row["state"] in ("accepted","rejected"):
            locked_styles[(baseline["revision"],row["state"])]+=1
        samples.append(("rewrite",row["id"],json.loads(row["model_result"])))
    outputs=many(connection,"""WITH RECURSIVE linked(id) AS (
        SELECT id FROM creative_jobs WHERE project_id=?
        UNION
        SELECT upstream.id FROM creative_jobs upstream JOIN linked downstream ON
            COALESCE(json_extract(upstream.accepted,'$.idea_job'),json_extract(upstream.accepted,'$.outline_job'))=downstream.id
        )
        SELECT j.id,j.kind,j.output FROM creative_jobs j JOIN linked l ON l.id=j.id
        WHERE j.output IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM draft_segments s WHERE s.job_id=j.id AND s.result IS NOT NULL
        ) ORDER BY j.rowid DESC""",(project,))
    for row in outputs:
        variant=json.loads(row["output"])
        kind="goal" if "goal_preview" in variant["data"] else row["kind"]
        samples.append((kind,row["id"],variant.get("model_result",{})))
    partial=many(connection,"""SELECT j.id,s.result FROM draft_segments s JOIN creative_jobs j ON j.id=s.job_id
        WHERE j.project_id=? AND s.result IS NOT NULL ORDER BY j.rowid DESC,s.position""",(project,))
    for row in partial:
        samples.append(("draft-segment",row["id"],json.loads(row["result"])))
    measures={}
    for metric in ("elapsed_ms","input_tokens","output_tokens"):
        available=[meta[metric] for _,_,meta in samples if isinstance(meta.get(metric),int)]
        measures[metric]={"reported":len(available),"sum":sum(available) if available else None}
    audits=many(connection,"""SELECT a.job_id,a.chapter_id,c.title,a.content,a.version_id,
        a.version_id=c.head_id AS same_head
        FROM chapter_audits a JOIN chapters c ON c.id=a.chapter_id WHERE c.project_id=?
        ORDER BY a.rowid DESC""",(project,))
    audit_links=[]
    counts=Counter()
    for row in audits:
        issues=json.loads(row["content"])["issues"]
        tally=Counter(item["severity"] for item in issues)
        counts.update(tally)
        if len(audit_links)<20:
            audit_links.append({"job_id":row["job_id"],"chapter_id":row["chapter_id"],"title":row["title"],
                "version_id":row["version_id"],"same_head":bool(row["same_head"]),"issues":dict(tally)})
    approved=sum(decisions[state] for state in ("accepted","rejected"))
    style_breakdown=[{"revision":rev,"accepted":locked_styles[(rev,"accepted")],
                      "rejected":locked_styles[(rev,"rejected")]} for rev in sorted({rev for rev,_ in locked_styles})]
    hypotheses=[]
    if approved>=3 and decisions["rejected"]*2>=approved:
        hypotheses.append({"inference":"这批改写的作者接受率偏低，改写范围可能过宽。",
                           "next":"在同一段上对照自由改写和只改一处，保持模型与输入一致后进行盲评。"})
    if counts["阻断"]>=3:
        hypotheses.append({"inference":"历史审稿多次标为阻断，部分问题可能来自重复复核同一章节。",
                           "next":"按章节和正文版本打开原审稿，先确认重复项，再比较修订前后。"})
    return {"observations":{"audit_runs":len(audits),"findings":dict(counts),"rewrite_decisions":dict(decisions),
             "style_breakdown":style_breakdown,"outputs":len(samples),"usage":measures},
            "sources":{"audits":audit_links,"rewrites":[{"id":x["id"],"chapter_id":x["chapter_id"],
                "state":x["state"]} for x in revisions[:20]],"outputs":[{"kind":kind,"id":key} for kind,key in dict.fromkeys((kind,key) for kind,key,_ in samples[:20])]},
            "hypotheses":hypotheses}


def routes(database):
    router=APIRouter()
    @router.get("/projects/{project}/retrospective")
    def read(project:str):
        with database.engine.connect() as connection:
            connection.exec_driver_sql("BEGIN")
            return report(connection,project)
    return router
