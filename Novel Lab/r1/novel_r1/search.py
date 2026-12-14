"""Project-scoped text and fact search, with bounded global title lookup."""
from fastapi import APIRouter, Query

from . import manuscript
from .db import many, one


def like_literal(value):
    return "%"+value.replace("\\","\\\\").replace("%","\\%").replace("_","\\_")+"%"


def hits(connection, project, query):
    match=like_literal(query)
    if project:
        one(connection,"SELECT id FROM projects WHERE id=? AND state<>'trashed'", (project,))
    works=many(connection,"""SELECT p.id,v.title,v.brief FROM projects p JOIN project_versions v
        ON v.project_id=p.id AND v.revision=p.current_revision
        WHERE (p.state='active' OR p.id=?) AND (? IS NULL OR p.id=?) AND v.title LIKE ? ESCAPE '\\'
        ORDER BY v.created DESC,p.rowid DESC LIMIT 15""",(project,project,project,match))
    tasks=many(connection,"""SELECT x.id,x.title,x.kind,x.state FROM (
        SELECT t.id,c.title,'rewrite' AS kind,t.state,t.updated,c.project_id
        FROM tasks t JOIN chapters c ON c.id=t.chapter_id
        UNION ALL
        SELECT id,title,kind,state,updated,project_id FROM creative_jobs
    ) x LEFT JOIN projects p ON p.id=x.project_id
    WHERE (x.project_id IS NULL OR p.state='active' OR p.id=?)
      AND (? IS NULL OR x.project_id=?) AND x.title LIKE ? ESCAPE '\\'
    ORDER BY x.updated DESC LIMIT 20""",(project,project,project,match))
    chapters=[]
    facts=[]
    if project:
        if len(query)>=3:
            expression='"'+query.replace('"','""')+'"'
            chapters=many(connection,"""SELECT c.id,c.title,c.head_id AS version,
                snippet(chapter_search,1,'','','…',14) AS excerpt
                FROM chapter_search JOIN chapters c ON c.id=chapter_search.chapter_id
                WHERE c.project_id=? AND chapter_search MATCH ? ORDER BY rank LIMIT 20""",(project,expression))
        else:
            chapters=many(connection,"""SELECT c.id,c.title,c.head_id AS version,
                substr(v.body,max(instr(v.body,?)-25,1),80) AS excerpt
                FROM chapters c JOIN versions v ON v.id=c.head_id WHERE c.project_id=?
                AND v.body LIKE ? ESCAPE '\\' ORDER BY c.position LIMIT 20""",(query,project,match))
        title_hits=many(connection,"""SELECT id,title,head_id AS version,'' AS excerpt FROM chapters
            WHERE project_id=? AND title LIKE ? ESCAPE '\\' ORDER BY position LIMIT 15""",(project,match))
        seen={c["id"] for c in chapters}
        chapters=chapters+[c for c in title_hits if c["id"] not in seen]
        needle=query.casefold()
        facts=[f for f in manuscript.confirmed_facts(connection,project) if any(
            needle in f[field].casefold() for field in ("fact_key","value","evidence")
        )][:20]
    return {"projects":works,"chapters":chapters,"tasks":tasks,"facts":facts}


def routes(database):
    router=APIRouter(prefix="/search")

    @router.get("")
    def search(project:str|None=None,q:str=Query(max_length=120)):
        query=q.strip()
        if not query:
            return {"projects":[],"chapters":[],"tasks":[],"facts":[]}
        with database.engine.connect() as connection:
            connection.exec_driver_sql("BEGIN")
            return hits(connection,project,query)

    return router
