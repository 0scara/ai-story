"""Turn a raw writing brief into an author-confirmed local creative goal."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Input(BaseModel):
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True)


class Intake(Input):
    request_key:str=Field(min_length=16,max_length=80)
    description:str=Field(min_length=5,max_length=2200)
    source_id:str|None=None
    snapshot_id:str|None=None

    @model_validator(mode="after")
    def scoped_source(self):
        if bool(self.source_id)!=bool(self.snapshot_id):
            raise ValueError("请选择完整的榜单快照")
        return self


class Reading(Input):
    title:str|None=Field(max_length=100)
    objective:str=Field(min_length=1,max_length=1400)
    platform:str|None=Field(max_length=100)
    genre:str|None=Field(max_length=80)
    target:int|None=Field(ge=1,le=5_000_000)
    chapters:int|None=Field(ge=1,le=5000)
    mode:str|None=Field(max_length=80)
    constraints:str=Field(max_length=800)
    external_request:str=Field(max_length=300)


class Approval(Input):
    title:str=Field(min_length=1,max_length=100)
    objective:str=Field(min_length=1,max_length=1400)
    platform:str=Field(min_length=1,max_length=100)
    genre:str=Field(min_length=1,max_length=80)
    target:int=Field(ge=500,le=30000)
    chapters:int=Field(ge=1,le=15)
    mode:Literal["人机协作","仅预览候选"]
    constraints:str=Field(default="",max_length=800)
    local_only:Literal[True]


def preview(result):
    values=result.model_dump()
    defaults={"title":"未命名创作","platform":"待定","genre":"待定","target":20000,
              "chapters":10,"mode":"人机协作"}
    inferred=[]
    for key,default in defaults.items():
        if values[key] is None or values[key]=="":
            values[key]=default
            inferred.append(key)
    supported=values["mode"] in ("人机协作","仅预览候选")
    values["requested_mode"]=None if supported else values["mode"]
    if not supported:
        values["mode"]="人机协作"
    return {**values,"default_fields":inferred,"local_only":True}


INSTRUCTION=("从用户的小说创作描述提取目标。只提取明确提供的书名、目标平台、题材、总字符数、章数和模式，"
             "未给这些项一律填 null；明确要求全自动或其他模式时按原意记录。objective 概括核心目标。"
             "constraints 记录明确限制，未提供填空字符串。external_request 记录联网、发布、上传、"
             "外部账号操作等明确要求，未提供填空字符串。保留大于短篇上限的原始目标数字；只做解析。")
