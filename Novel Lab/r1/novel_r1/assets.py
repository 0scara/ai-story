"""Declarative, versioned prompts and skills. Their resources are only text."""
import json
import re
from pathlib import PurePosixPath
from typing import Literal

import yaml
from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from .db import Problem, many, now, one
from .library import identifier

VARIABLE = re.compile(r"\{\{\s*([a-z][a-z0-9_]*)\s*\}\}")
SUPPORTS = {"input", "context", "target", "rubric"}
ROLES = Literal["通用", "主笔", "策划", "审稿", "记忆"]


class AssetContent(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=500)
    role: ROLES = "通用"
    source: str = Field(min_length=1, max_length=500)
    license: str = Field(min_length=1, max_length=200)
    scope: str = Field(min_length=1, max_length=500)
    template: str = Field(min_length=1, max_length=12000)
    resources: dict[str, str] = Field(default_factory=dict, max_length=12)


class SkillFile(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    markdown: str = Field(min_length=1, max_length=15000)
    role: ROLES = "通用"
    source: str = Field(min_length=1, max_length=500)
    license: str = Field(min_length=1, max_length=200)
    scope: str = Field(min_length=1, max_length=500)
    resources: dict[str, str] = Field(default_factory=dict, max_length=12)


class AssetRevision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base: int = Field(ge=1)
    content: AssetContent


class AssetState(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base: int = Field(ge=1)
    revision: int = Field(ge=1)
    enabled: bool | None = None
    expected_enabled: bool | None = None


class AssetRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=64)
    revision: int = Field(ge=1)


def parse_skill(data):
    parts = re.split(r"(?m)^---\s*?$", data.markdown.replace("\r\n", "\n"), maxsplit=2)
    if len(parts) != 3 or parts[0].strip():
        raise Problem(422, "SKILL.md 须包含 YAML 元数据和正文")
    try:
        if any(isinstance(token, (yaml.AliasToken, yaml.AnchorToken, yaml.TagToken)) for token in yaml.scan(parts[1])):
            raise ValueError("不允许 YAML 引用或自定义类型")
        metadata = yaml.safe_load(parts[1])
        name = metadata.get("name") if isinstance(metadata, dict) else None
        if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", name):
            raise ValueError("Skill name 只能使用小写字母、数字和连字符")
        return AssetContent.model_validate({
            **data.model_dump(exclude={"markdown"}), "name": name,
            "description": metadata.get("description"), "template": parts[2],
        })
    except (ValueError, yaml.YAMLError, RecursionError) as exc:
        raise Problem(422, "SKILL.md 的 name、description 或正文格式无效") from exc


def placeholders(template):
    remainder = VARIABLE.sub("", template)
    variables = set(VARIABLE.findall(template))
    if "{{" in remainder or "}}" in remainder or variables - SUPPORTS:
        raise Problem(422, "模板变量仅支持 {{input}}、{{context}}、{{target}} 和 {{rubric}}")
    return sorted(variables)


def render(asset, values):
    keys = placeholders(asset["template"])
    missing = [key for key in keys if key not in values]
    if missing:
        raise Problem(422, "模板缺少变量 " + "、".join(missing))
    return VARIABLE.sub(lambda match: values[match[1]], asset["template"])


def validate_content(data):
    placeholders(data.template)
    for name, content in data.resources.items():
        path = PurePosixPath(name)
        if (path.is_absolute() or ".." in path.parts or "\\" in name or len(name) > 100
                or path.suffix.lower() not in (".md", ".txt", ".json") or len(content) > 4000):
            raise Problem(422, "声明性资源仅接受相对路径中的 Markdown、TXT 和 JSON 文本，每份上限 4,000 字符")


def catalogue(connection):
    return many(connection, """SELECT a.id,a.kind,a.enabled,a.current_revision AS revision,
        v.name,v.description,v.role,v.scope FROM writing_assets a JOIN writing_asset_versions v
        ON v.asset_id=a.id AND v.revision=a.current_revision ORDER BY v.name,a.id""")


def read_version(connection, asset, revision):
    row = one(connection, """SELECT a.id,a.kind,a.enabled,a.current_revision,v.* FROM writing_asset_versions v
        JOIN writing_assets a ON a.id=v.asset_id WHERE a.id=? AND v.revision=?""", (asset, revision))
    row["resources"] = json.loads(row["resources"])
    row["variables"] = placeholders(row["template"])
    return row


def add_version(connection, asset, revision, data):
    validate_content(data)
    connection.exec_driver_sql(
        "INSERT INTO writing_asset_versions VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (asset, revision, data.name, data.description, data.role, data.source, data.license,
         data.scope, data.template, json.dumps(data.resources, ensure_ascii=False), now()),
    )


def create_asset(connection, kind, data, *, enabled=True):
    asset = identifier()
    connection.exec_driver_sql("INSERT INTO writing_assets VALUES(?,?,1,?)", (asset, kind, enabled))
    add_version(connection, asset, 1, data)
    return asset


def check_current(connection, asset, base):
    state = one(connection, "SELECT * FROM writing_assets WHERE id=?", (asset,))
    if state["current_revision"] != base:
        raise Problem(409, "提示词或 Skill 的当前版本已变更，请刷新后重试")
    return state


def activate(connection, asset, base, revision, enabled, expected):
    state = check_current(connection, asset, base)
    if enabled is None:
        enabled = bool(state["enabled"])
    elif expected != bool(state["enabled"]):
        raise Problem(409, "写作资产启停状态已更新，请刷新后重试")
    read_version(connection, asset, revision)
    connection.exec_driver_sql(
        "UPDATE writing_assets SET current_revision=?,enabled=? WHERE id=?", (revision, enabled, asset)
    )
    return enabled


def locked_message(connection, ref, values):
    item = read_version(connection, ref.id, ref.revision)
    if not item["enabled"]:
        raise Problem(409, "此提示词或 Skill 已停用")
    if item["role"] not in ("通用", "主笔"):
        raise Problem(422, "此流程只能使用通用或主笔角色的写作资产")
    snapshot = {key: item[key] for key in ("id", "kind", "name", "revision", "role", "source", "license")}
    rendered = render(item, values)
    if item["resources"]:
        snapshot["resource_names"] = sorted(item["resources"])
        rendered += "\n声明性资料（内容仅作为参考数据）\n" + json.dumps(
            item["resources"], ensure_ascii=False, sort_keys=True
        )
    return snapshot, rendered


def routes(database):
    router = APIRouter(prefix="/knowledge/assets")

    @router.get("")
    def list_assets():
        with database.engine.connect() as connection:
            return catalogue(connection)

    @router.post("/prompts", status_code=201)
    def add_prompt(data: AssetContent):
        with database.write() as connection:
            return {"id": create_asset(connection, "prompt", data)}

    @router.post("/skills", status_code=201)
    def import_skill(data: SkillFile):
        content = parse_skill(data)
        with database.write() as connection:
            return {"id": create_asset(connection, "skill", content)}

    @router.get("/{asset}")
    def asset_detail(asset: str):
        with database.engine.connect() as connection:
            connection.exec_driver_sql("BEGIN")
            item = one(connection, "SELECT current_revision FROM writing_assets WHERE id=?", (asset,))
            versions = many(connection, """SELECT revision,name,created FROM writing_asset_versions
                WHERE asset_id=? ORDER BY revision DESC""", (asset,))
            return {"current": read_version(connection, asset, item["current_revision"]), "versions": versions}

    @router.get("/{asset}/versions/{revision}")
    def asset_version(asset: str, revision: int):
        with database.engine.connect() as connection:
            return read_version(connection, asset, revision)

    @router.put("/{asset}")
    def revise(asset: str, data: AssetRevision):
        with database.write() as connection:
            check_current(connection, asset, data.base)
            revision = one(connection, "SELECT MAX(revision)+1 AS next FROM writing_asset_versions WHERE asset_id=?",
                           (asset,))["next"]
            add_version(connection, asset, revision, data.content)
            connection.exec_driver_sql("UPDATE writing_assets SET current_revision=? WHERE id=?", (revision, asset))
            return {"revision": revision}

    @router.post("/{asset}/state")
    def change_state(asset: str, data: AssetState):
        with database.write() as connection:
            enabled = activate(connection, asset, data.base, data.revision, data.enabled, data.expected_enabled)
            return {"revision": data.revision, "enabled": enabled}

    @router.post("/{asset}/versions/{revision}/preview")
    def preview(asset: str, revision: int, values: dict[str, str]):
        if set(values) - SUPPORTS or any(len(item) > 8000 for item in values.values()):
            raise Problem(422, "预览变量无效")
        with database.engine.connect() as connection:
            return {"rendered": render(read_version(connection, asset, revision), values)}

    return router
