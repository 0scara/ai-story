"""Market snapshots with source, license, collection time, and reproducible rank changes."""
import hashlib
import json
import unicodedata
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit, urlunsplit

import httpx
from fastapi import APIRouter
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from .db import Problem, many, now, one
from .library import identifier


APPLE_BOOKS = "apple-books-us-free"
APPLE_FEED = "https://rss.marketingtools.apple.com/api/v2/us/books/top-free/10/books.json"
APPLE_ALTERNATE = "https://itunes.apple.com/us/rss/topfreeebooks/limit=10/json"
APPLE_HK = "apple-books-hk-free"
APPLE_FEED_HK = "https://rss.marketingtools.apple.com/api/v2/hk/books/top-free/10/books.json"
APPLE_ALTERNATE_HK = "https://itunes.apple.com/hk/rss/topfreeebooks/limit=10/json"
APPLE_REGIONS = {APPLE_BOOKS: ("us","美国区"), APPLE_HK: ("hk","香港区")}
APPLE_DOCS = "https://performance-partners.apple.com/tools"


def evidence_url(value):
    try:
        url=urlsplit(value)
        port=url.port
    except ValueError as exc:
        raise ValueError("来源网址格式错误") from exc
    if (url.scheme not in ("http","https") or not url.hostname or url.username is not None
            or url.password is not None or port==0 or any(char.isspace() for char in value)):
        raise ValueError("请填写有效的 HTTP 或 HTTPS 来源网址")
    return urlunsplit((url.scheme,url.netloc.lower(),url.path or "/",url.query,""))


class Input(BaseModel):
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True)


class Source(Input):
    platform:str=Field(min_length=1,max_length=80)
    chart:str=Field(min_length=1,max_length=100)
    methodology:str=Field(min_length=1,max_length=500)
    url:str=Field(min_length=1,max_length=1000)
    license:str=Field(min_length=1,max_length=300)

    _url=field_validator("url")(evidence_url)


class Evidence(Input):
    rank:int=Field(ge=1,le=10000)
    title:str=Field(min_length=1,max_length=160)
    author:str=Field(default="",max_length=120)
    url:str=Field(min_length=1,max_length=1000)
    genre:str=Field(default="",max_length=120)
    excerpt:str=Field(default="",max_length=1200)

    _url=field_validator("url")(evidence_url)


class Snapshot(Input):
    captured:AwareDatetime
    entries:list[Evidence]=Field(min_length=1,max_length=300)


class SourceState(Input):
    enabled:bool


def identity(item):
    label=unicodedata.normalize("NFKC",item.title).casefold()
    if item.author:
        author=unicodedata.normalize("NFKC",item.author).casefold()
        return "name:"+ " ".join(label.split())+"\n"+" ".join(author.split())
    return "url:"+item.url


def add_snapshot(connection,source,data,source_url=None):
    target=one(connection,"SELECT * FROM market_sources WHERE id=?",(source,))
    if not target["enabled"]:
        raise Problem(409,"该榜单来源已停用")
    if target["connector"] and source_url is None:
        raise Problem(409,"官方在线来源仅接受适配器采集，请登记单独的手工来源")
    captured=data.captured.astimezone(timezone.utc).isoformat(timespec="seconds")
    if captured>now():
        raise Problem(422,"采集时间不能在未来")
    rows=sorted(data.entries,key=lambda row:row.rank)
    if len({item.rank for item in rows})!=len(rows):
        raise Problem(422,"同一快照中的榜单名次须唯一")
    if len({identity(item) for item in rows})!=len(rows) or len({item.url for item in rows})!=len(rows):
        raise Problem(422,"快照包含重复的作品条目或证据网址")
    fingerprint=hashlib.sha256(json.dumps([item.model_dump() for item in rows],ensure_ascii=False,
                                          sort_keys=True).encode()).hexdigest()
    previous=connection.exec_driver_sql("SELECT id,fingerprint FROM market_snapshots WHERE source_id=? AND captured=?",
                                        (source,captured)).mappings().first()
    if previous:
        if previous["fingerprint"]==fingerprint:
            return previous["id"]
        raise Problem(409,"同一采集时刻已有不同快照，请核对实际采集时间")
    key=identifier()
    connection.exec_driver_sql("""INSERT INTO market_snapshots(id,source_id,captured,imported,fingerprint,source_url)
        VALUES(?,?,?,?,?,?)""",(key,source,captured,now(),fingerprint,source_url))
    connection.exec_driver_sql("INSERT INTO market_evidence VALUES(?,?,?,?,?,?,?,?)",
        [(key,row.rank,identity(row),row.title,row.author,row.url,row.genre,row.excerpt) for row in rows])
    return key


def comparison(connection,source,snapshot):
    current=one(connection,"SELECT id,captured,imported,source_url FROM market_snapshots WHERE source_id=? AND id=?",(source,snapshot))
    prior=connection.exec_driver_sql("""SELECT id,captured FROM market_snapshots WHERE source_id=? AND captured<?
        ORDER BY captured DESC LIMIT 1""",(source,current["captured"])).mappings().first()
    entries=many(connection,"""SELECT e.rank,e.title,e.author,e.url,e.genre,e.excerpt,p.rank AS previous_rank,
          p.rank-e.rank AS change FROM market_evidence e LEFT JOIN market_evidence p ON p.snapshot_id=?
          AND p.identity=e.identity WHERE e.snapshot_id=? ORDER BY e.rank""",(prior["id"] if prior else None,snapshot))
    return {"current":current,"prior":dict(prior) if prior else None,"entries":entries}


def apple_entries(raw,country="us"):
    feed=json.loads(raw)["feed"]
    if feed["country"]!=country or not isinstance(feed["results"],list):
        raise ValueError("地区或榜单格式已变化")
    entries=[]
    seen=set()
    for position,item in enumerate(feed["results"][:10],1):
        url=evidence_url(item["url"])
        publisher=urlsplit(url)
        if publisher.scheme!="https" or publisher.hostname!="books.apple.com":
            raise ValueError("榜单包含非 Apple Books 的作品地址")
        genres="、".join(str(genre["name"]) for genre in item.get("genres",[]))
        entry=Evidence(rank=position,title=item["name"][:160],author=(item.get("artistName") or "")[:120],
                       url=url,genre=genres[:120])
        sig=identity(entry)
        if sig not in seen and entry.url not in seen:
            seen.update((sig,entry.url))
            entries.append(entry)
    if not entries:
        raise ValueError("来源未返回可用榜单")
    captured=parsedate_to_datetime(feed["updated"])
    return Snapshot(captured=captured,entries=entries)


def apple_alternate_entries(raw,country="us"):
    feed=json.loads(raw)["feed"]
    origin=urlsplit(feed["id"]["label"])
    if origin.hostname!="itunes.apple.com" or not origin.path.startswith(f"/{country}/rss/topfreeebooks/"):
        raise ValueError("备用榜单未标明预期口径")
    entries=[]
    for position,item in enumerate(feed["entry"][:10],1):
        id_=item["id"]["attributes"]["im:id"]
        if not isinstance(id_,str) or not id_.isascii() or not id_.isdigit():
            raise ValueError("备用榜单返回了无效图书标识")
        entries.append(Evidence(rank=position,title=item["im:name"]["label"][:160],
                                author=(item.get("im:artist",{}).get("label") or "")[:120],
                                genre=(item.get("category",{}).get("attributes",{}).get("label") or "")[:120],
                                url=f"https://books.apple.com/{country}/book/id"+id_))
    return Snapshot(captured=datetime.fromisoformat(feed["updated"]["label"]),entries=entries)


def feed_bytes(client,url):
    with client.stream("GET",url,headers={"Accept":"application/json","User-Agent":"NovelLab-Local/1.0"}) as response:
        response.raise_for_status()
        body=bytearray()
        for chunk in response.iter_bytes():
            body.extend(chunk)
            if len(body)>1_000_000:
                raise ValueError("来源响应大小不符合预期")
        return body


def read_apple(country="us"):
    with httpx.Client(timeout=httpx.Timeout(8,connect=5),follow_redirects=False,trust_env=False) as client:
        primary,alternate=(APPLE_FEED_HK,APPLE_ALTERNATE_HK) if country=="hk" else (APPLE_FEED,APPLE_ALTERNATE)
        try:
            return apple_entries(feed_bytes(client,primary),country),primary
        except (httpx.HTTPError,AttributeError,ValueError,KeyError,TypeError):
            return apple_alternate_entries(feed_bytes(client,alternate),country),alternate


def sync_apple(database,key):
    with database.write() as connection:
        source=one(connection,"SELECT * FROM market_sources WHERE id=?",(key,))
        if source["connector"] not in APPLE_REGIONS or not source["enabled"]:
            raise Problem(409,"无法采集此来源，请检查来源适配器和启用状态")
        last=source["last_attempt"]
        if last and datetime.now(timezone.utc)-datetime.fromisoformat(last)<timedelta(minutes=1):
            raise Problem(429,"采集过于频繁，请在一分钟后重试")
        connection.exec_driver_sql("""UPDATE market_sources SET last_attempt=?,last_status='collecting',
            last_error=NULL WHERE id=?""",(now(),key))
    try:
        data,source_url=read_apple("hk") if source["connector"]==APPLE_HK else read_apple()
        with database.write() as connection:
            snapshot=add_snapshot(connection,key,data,source_url)
            connection.exec_driver_sql("UPDATE market_sources SET last_status='ok',last_error=NULL WHERE id=?",(key,))
            return {"id":snapshot,"count":len(data.entries)}
    except (httpx.HTTPError,AttributeError,ValueError,KeyError,TypeError,Problem) as exc:
        reason=("Apple Books 响应超时" if isinstance(exc,httpx.TimeoutException) else
                f"Apple Books 返回 HTTP {exc.response.status_code}" if isinstance(exc,httpx.HTTPStatusError) else
                "Apple Books 榜单已变化或暂时不可用")
        with database.write() as connection:
            connection.exec_driver_sql("UPDATE market_sources SET last_status='failed',last_error=? WHERE id=?",(reason,key))
        raise Problem(502,reason) from exc


def routes(database):
    router=APIRouter(prefix="/market")

    @router.post("/connectors/{connector}",status_code=201)
    def register_apple(connector:str):
        if connector not in APPLE_REGIONS:
            raise Problem(404,"榜单适配器不存在")
        country,region=APPLE_REGIONS[connector]
        with database.write() as connection:
            present=connection.exec_driver_sql("SELECT id FROM market_sources WHERE connector=?",(connector,)).scalar()
            if present:
                return {"id":present}
            key=identifier()
            connection.exec_driver_sql("""INSERT INTO market_sources(id,platform,chart,methodology,url,license,enabled,connector)
                VALUES(?,?,?,?,?,?,1,?)""",(key,f"Apple Books（{region}）","免费图书 Top 10",
                f"{region} Apple Books 免费图书官方榜单顺序。记录榜单更新时间和可见元数据，排名基于同一地区口径。",
                f"https://books.apple.com/{country}/charts","Apple 官方 RSS 榜单使用说明 "+APPLE_DOCS,connector))
            return {"id":key}

    @router.post("/sources/{source}/sync")
    def collect(source:str):
        return sync_apple(database,source)

    @router.get("/sources")
    def list_sources():
        with database.engine.connect() as connection:
            return many(connection,"""SELECT s.*,(SELECT count(*) FROM market_snapshots m WHERE m.source_id=s.id) AS snapshots
                FROM market_sources s ORDER BY platform,chart""")

    @router.post("/sources",status_code=201)
    def create_source(data:Source):
        with database.write() as connection:
            previous=connection.exec_driver_sql("""SELECT id FROM market_sources
                WHERE platform=? AND chart=? AND methodology=? AND url=?""",
                (data.platform,data.chart,data.methodology,data.url)).scalar()
            if previous:
                raise Problem(409,"该平台、榜单、采集口径和来源已登记")
            key=identifier()
            connection.exec_driver_sql("""INSERT INTO market_sources(id,platform,chart,methodology,url,license,enabled)
                VALUES(?,?,?,?,?,?,1)""",
                                       (key,data.platform,data.chart,data.methodology,data.url,data.license))
            return {"id":key}

    @router.put("/sources/{source}/state")
    def source_state(source:str,data:SourceState):
        with database.write() as connection:
            one(connection,"SELECT id FROM market_sources WHERE id=?",(source,))
            connection.exec_driver_sql("UPDATE market_sources SET enabled=? WHERE id=?",(data.enabled,source))
            return {"enabled":data.enabled}

    @router.get("/sources/{source}/snapshots")
    def snapshots(source:str):
        with database.engine.connect() as connection:
            one(connection,"SELECT id FROM market_sources WHERE id=?",(source,))
            return many(connection,"""SELECT s.id,s.captured,s.imported,(SELECT count(*) FROM market_evidence e
                WHERE e.snapshot_id=s.id) AS count FROM market_snapshots s WHERE s.source_id=? ORDER BY s.captured DESC""",(source,))

    @router.post("/sources/{source}/snapshots",status_code=201)
    def import_snapshot(source:str,data:Snapshot):
        with database.write() as connection:
            return {"id":add_snapshot(connection,source,data)}

    @router.get("/sources/{source}/snapshots/{snapshot}")
    def compare(source:str,snapshot:str):
        with database.engine.connect() as connection:
            connection.exec_driver_sql("BEGIN")
            return comparison(connection,source,snapshot)

    return router
