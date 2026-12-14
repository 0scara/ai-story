"""Loopback-only Ollama and OpenAI-compatible model adapters."""
import fcntl
import json
import re
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .db import Problem

DEFAULT_URL = "http://127.0.0.1:11434"


class LocalModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    provider: Literal["ollama", "openai"] = "ollama"
    url: str = DEFAULT_URL
    model: str = Field(min_length=1, max_length=160)
    context: int = Field(default=8192, ge=1024, le=65536)
    max_output: int = Field(default=640, ge=64, le=4096)
    temperature: float = Field(default=0.35, ge=0, le=2)
    timeout: int = Field(default=120, ge=5, le=300)
    local_server_confirmed: bool = False

    @model_validator(mode="after")
    def require_local_server(self):
        if self.provider == "openai" and not self.local_server_confirmed:
            raise ValueError("请确认兼容服务由本机运行且不代理到云端")
        if self.max_output >= self.context:
            raise ValueError("输出上限必须小于上下文上限")
        return self

    @field_validator("url")
    @classmethod
    def local_url(cls, value):
        try:
            url = urlsplit(value)
            port = url.port
        except ValueError as exc:
            raise ValueError("模型地址无效") from exc
        if (url.scheme != "http" or url.hostname not in ("127.0.0.1", "localhost", "::1")
                or url.username is not None or url.password is not None or url.query or url.fragment
                or url.path.rstrip("/") not in ("", "/v1") or port == 0):
            raise ValueError("仅允许本机 HTTP 模型服务，路径可为 /v1")
        host = "[::1]" if url.hostname == "::1" else "127.0.0.1"
        return "http://" + host + (f":{port}" if port else "")


def profile_for(connection, role, project=None):
    row = connection.exec_driver_sql("""SELECT config,scope FROM model_bindings
        WHERE role=? AND scope IN ('global',?) ORDER BY CASE WHEN scope='global' THEN 1 ELSE 0 END LIMIT 1""",
        (role, project)).first()
    if row:
        return LocalModel.model_validate_json(row[0]), row[1]
    default = connection.exec_driver_sql("SELECT config FROM model_profiles WHERE id=1").scalar()
    if not default:
        raise Problem(422, "请先在设置中保存本机写作模型或配置适用的角色绑定")
    return LocalModel.model_validate_json(default), "default"


class ModelFailure(Exception):
    def __init__(self, message, transient=False):
        self.transient = transient
        super().__init__(message)


@contextmanager
def local_inference(database_path: Path):
    lock = database_path.with_suffix(".inference.lock")
    with lock.open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Problem(409, "已有本地模型调用，请稍后重试") from exc
        yield


def request(url, path, timeout, payload=None):
    try:
        with httpx.Client(timeout=timeout, trust_env=False, follow_redirects=False) as client:
            response = client.request("GET" if payload is None else "POST", url + path, json=payload)
            response.raise_for_status()
            return response.json()
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        raise ModelFailure(f"模型服务返回 HTTP {code}", code in (429, 502, 503, 504)) from exc
    except httpx.TimeoutException as exc:
        raise ModelFailure("模型服务调用超时", True) from exc
    except httpx.RequestError as exc:
        raise ModelFailure("无法连接本机模型服务", True) from exc
    except ValueError as exc:
        raise ModelFailure("模型服务返回了无效 JSON") from exc


def discover(provider, url):
    if provider not in ("ollama", "openai"):
        raise ValueError("模型提供方无效")
    url = LocalModel.local_url(url)
    started = time.monotonic()
    payload = request(url, "/api/tags" if provider == "ollama" else "/v1/models", 8)
    try:
        if provider == "ollama":
            models = [
                {"id": item["name"], "declared_capabilities": item.get("capabilities", []),
                 "declared_context": (item.get("details") or {}).get("context_length")}
                for item in payload["models"]
            ]
        else:
            models = [{"id": item["id"]} for item in payload["data"]]
    except (TypeError, KeyError) as exc:
        raise ModelFailure("模型清单格式无效") from exc
    return {"models": models, "elapsed_ms": round((time.monotonic() - started) * 1000)}


def check_budget(config, messages):
    # UTF-8 bytes plus framing are a conservative estimate for these local tokenizers.
    estimate = sum(len(msg["content"].encode()) + 64 for msg in messages) + 128
    if estimate + config.max_output > config.context:
        raise ModelFailure("输入与输出预留超过本任务配置的上下文预算，建议缩短正文或调整同一模型的配置")
    return estimate


def check_ollama_model(config):
    if re.search(r"(?:^|[-:/.])cloud(?:[-:/.]|$)", config.model, re.I):
        raise ModelFailure("此写作任务禁止使用 Ollama 云端模型")
    details = request(config.url, "/api/show", 8, {"model": config.model})
    if (not isinstance(details, dict) or not details.get("model_info")
            or any(details.get(key) for key in ("remote_model", "remote_host"))):
        raise ModelFailure("无法确认该 Ollama 模型为本机模型")
    if "completion" not in (details.get("capabilities") or ()):
        raise ModelFailure("该模型未声明文本生成能力")


def generate(config, messages, schema):
    check_budget(config, messages)
    started = time.monotonic()
    payload = {"model": config.model, "messages": messages, "stream": False}
    if config.provider == "ollama":
        check_ollama_model(config)
        payload.update(think=False, keep_alive=0, format=schema,
                       options={"num_ctx": config.context, "num_predict": config.max_output, "temperature": config.temperature})
        path = "/api/chat"
    else:
        # MLX LM and other local compatible servers differ in schema support.
        payload.update(max_tokens=config.max_output, temperature=config.temperature)
        path = "/v1/chat/completions"
    result = request(config.url, path, config.timeout, payload)
    try:
        if config.provider == "ollama":
            if result.get("done") is not True:
                raise ModelFailure("Ollama 尚未确认生成结束")
            content = result["message"]["content"]
            stop = result.get("done_reason")
            usage = {"input_tokens": result.get("prompt_eval_count"), "output_tokens": result.get("eval_count")}
        else:
            choice = result["choices"][0]
            content = choice["message"]["content"]
            stop = choice.get("finish_reason")
            reported = result.get("usage") or {}
            usage = {"input_tokens": reported.get("prompt_tokens"), "output_tokens": reported.get("completion_tokens")}
    except (KeyError, TypeError, IndexError, AttributeError) as exc:
        raise ModelFailure("模型返回格式无效") from exc
    if stop != "stop":
        raise ModelFailure("模型输出被截断" if stop == "length" else "模型未报告正常结束")
    if not isinstance(content, str) or not content.strip():
        raise ModelFailure("模型未返回可用文本")
    return content, {**usage, "model": config.model, "provider": config.provider, "finish_reason": stop,
                     "elapsed_ms": round((time.monotonic() - started) * 1000)}


def probe(config):
    schema = {"type": "object", "properties": {"ready": {"type": "boolean"}},
              "required": ["ready"], "additionalProperties": False}
    messages = [{"role": "user", "content": '只输出 JSON 对象 {"ready":true}，不要输出其他内容。'}]
    content, result = generate(config, messages, schema)
    try:
        parsed = json.loads(content)
    except ValueError:
        parsed = None
    verified = type(parsed) is dict and parsed.keys() == {"ready"} and parsed["ready"] is True
    return {**result, "text_generation": True, "structured_output": verified, "streaming": None,
            "effective_context": None}
