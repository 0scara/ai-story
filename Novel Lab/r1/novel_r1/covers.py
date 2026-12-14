"""Validate user-selected local images and keep the exact uploaded bytes versioned."""
import base64
import binascii
import hashlib
from io import BytesIO

from fastapi import APIRouter
from fastapi.responses import Response
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field

from .db import Problem, many, now, one

COLUMNS = "project_id,revision,media_type,width,height,sha256,created"


class Upload(BaseModel):
    model_config=ConfigDict(extra="forbid")
    content:str=Field(min_length=1,max_length=7_000_000)


class Select(BaseModel):
    model_config=ConfigDict(extra="forbid")
    revision:int|None=Field(default=None,ge=1)


def parse(content):
    try:
        data=base64.b64decode(content,validate=True)
        if len(data)>5_200_000:
            raise Problem(422,"封面大小不能超过 5.2 MB")
        with Image.open(BytesIO(data),formats=("JPEG","PNG")) as image:
            fmt=image.format
            width,height=image.size
            if width*height>18_000_000 or getattr(image,"is_animated",False):
                raise Problem(422,"请选择不超过 1,800 万像素的静态图像")
            image.verify()
        with Image.open(BytesIO(data),formats=("JPEG","PNG")) as image:
            image.load()
    except (binascii.Error,OSError,ValueError,Image.DecompressionBombError,UnidentifiedImageError) as exc:
        raise Problem(422,"封面文件不是可打开的 PNG 或 JPEG") from exc
    return data,("image/jpeg" if fmt=="JPEG" else "image/png"),width,height


def active(connection,project):
    return connection.exec_driver_sql("""SELECT c.* FROM selected_covers s JOIN project_covers c
        ON c.project_id=s.project_id AND c.revision=s.revision WHERE s.project_id=?""",
        (project,)).mappings().first()


def filename(cover):
    return "cover.jpg" if cover["media_type"]=="image/jpeg" else "cover.png"


def for_export(cover):
    if not cover:
        return None
    raw=BytesIO(cover["data"])
    encoded=BytesIO()
    with Image.open(raw) as original:
        image=ImageOps.exif_transpose(original)
        if cover["media_type"]=="image/jpeg":
            clean=Image.new("RGB",image.size)
            clean.paste(image.convert("RGB"))
            clean.save(encoded,format="JPEG",quality=95)
        else:
            clean=Image.new("RGBA",image.size)
            clean.paste(image.convert("RGBA"))
            clean.save(encoded,format="PNG")
    return {**cover,"data":encoded.getvalue()}


def save(connection,project,data,media,width,height):
    one(connection,"SELECT id FROM projects WHERE id=?",(project,))
    digest=hashlib.sha256(data).hexdigest()
    revision=connection.exec_driver_sql("""SELECT revision FROM project_covers
        WHERE project_id=? AND sha256=?""",(project,digest)).scalar()
    if revision is None:
        revision=connection.exec_driver_sql("""SELECT COALESCE(MAX(revision),0)+1 FROM project_covers
            WHERE project_id=?""",(project,)).scalar()
        connection.exec_driver_sql("INSERT INTO project_covers VALUES(?,?,?,?,?,?,?,?)",
                                   (project,revision,media,width,height,data,digest,now()))
    return revision


def routes(database):
    router=APIRouter(prefix="/projects/{project}/covers")

    @router.get("")
    def list_covers(project:str):
        with database.engine.connect() as connection:
            connection.exec_driver_sql("BEGIN")
            one(connection,"SELECT id FROM projects WHERE id=?",(project,))
            selected=connection.exec_driver_sql(
                "SELECT revision FROM selected_covers WHERE project_id=?",(project,)).scalar()
            return {"selected":selected,"versions":many(connection,f"""SELECT {COLUMNS} FROM project_covers
                WHERE project_id=? ORDER BY revision DESC""",(project,))}

    @router.post("",status_code=201)
    def upload(project:str,item:Upload):
        data,media,width,height=parse(item.content)
        with database.write() as connection:
            return {"revision":save(connection,project,data,media,width,height)}

    @router.get("/{revision}/image")
    def image(project:str,revision:int):
        with database.engine.connect() as connection:
            row=one(connection,"SELECT data,media_type FROM project_covers WHERE project_id=? AND revision=?",
                    (project,revision))
            return Response(row["data"],media_type=row["media_type"])

    @router.put("/selection")
    def select(project:str,item:Select):
        with database.write() as connection:
            one(connection,"SELECT id FROM projects WHERE id=?",(project,))
            if item.revision is None:
                connection.exec_driver_sql("DELETE FROM selected_covers WHERE project_id=?",(project,))
            else:
                one(connection,"SELECT revision FROM project_covers WHERE project_id=? AND revision=?",
                    (project,item.revision))
                connection.exec_driver_sql("""INSERT INTO selected_covers VALUES(?,?)
                    ON CONFLICT(project_id) DO UPDATE SET revision=excluded.revision""",(project,item.revision))
        return {"selected":item.revision}

    return router
