"""Inputs and outputs for local planning of release materials."""
from datetime import date

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .market import evidence_url


class Input(BaseModel):
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True)


class PlatformRule(Input):
    url:str=Field(max_length=500)
    checked_on:date
    summary:str=Field(min_length=1,max_length=900)

    @field_validator("url")
    @classmethod
    def web_source(cls,value):
        return evidence_url(value)

    @field_validator("checked_on")
    @classmethod
    def valid_date(cls,value):
        if value>date.today():
            raise ValueError("核验日期不能晚于今天")
        return value


class Plan(Input):
    request_key:str=Field(min_length=16,max_length=80)
    platform:str=Field(min_length=1,max_length=100)
    goal:str=Field(min_length=1,max_length=600)
    rule:PlatformRule|None=None


class ScheduleStep(Input):
    day:int=Field(ge=0,le=29)
    action:str=Field(min_length=1,max_length=150)


class Draft(Input):
    schedule:list[ScheduleStep]=Field(min_length=2,max_length=6)
    promotional_copy:str=Field(min_length=1,max_length=600)
    video:str=Field(min_length=1,max_length=800)

    @model_validator(mode="after")
    def ordered_schedule(self):
        days=[step.day for step in self.schedule]
        if days!=sorted(set(days)):
            raise ValueError("发布安排须按时间升序且日期不重复")
        return self


INSTRUCTION=("为已确认的中文小说生成本地发布草案：30 天内 2–6 个按日安排（day 从 0 开始）、一段推广文案、"
             "一段 30–60 秒短视频脚本，含画面和旁白。使用已确认的成品资料，避免剧透。"
             "不能杜撰平台规则、读者反馈、销量或收益。没有规则记录时继续给出通用操作安排。"
             "仅输出 JSON Schema 所需字段。")
