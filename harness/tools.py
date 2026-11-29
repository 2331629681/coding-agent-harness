"""阶段 2：工具注册与参数校验。

- 用函数签名 + 类型注解自动生成 pydantic 参数模型和 OpenAI schema，避免手写 schema 与实现不一致
- 执行前用 pydantic 校验参数，校验失败把字段级错误回传给模型
- 每个工具标注 readonly（能否并行）和 tier（上下文管理时的保留级别）
"""
from __future__ import annotations

import inspect
import json
import time
from dataclasses import dataclass
from typing import Any, Callable

from pydantic import BaseModel, ValidationError, create_model

# 工具输出的保留级别，供 context.py 分级裁剪使用
TIER_KEEP = "keep"      # 结果短且关键（编辑结果、记忆写入），尽量不裁
TIER_NORMAL = "normal"  # 一般输出，旧了可以掐头去尾
TIER_BULKY = "bulky"    # 大块原始数据（读文件、搜索、shell 输出），旧了可以整段替换为占位符，需要时重新获取


@dataclass
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel] | None  # None 表示外部工具（MCP），直接使用 json_schema
    fn: Callable[..., Any]
    readonly: bool = False
    tier: str = TIER_NORMAL
    json_schema: dict | None = None

    def schema(self) -> dict:
        if self.args_model is None:
            params = self.json_schema or {"type": "object", "properties": {}}
            return {"type": "function", "function": {"name": self.name, "description": self.description, "parameters": params}}
        params = self.args_model.model_json_schema()
        params.pop("title", None)
        for p in params.get("properties", {}).values():
            p.pop("title", None)
        return {"type": "function", "function": {"name": self.name, "description": self.description, "parameters": params}}


@dataclass
class ToolResult:
    call_id: str
    name: str
    content: str
    is_error: bool
    duration: float = 0.0


def _model_from_signature(name: str, fn: Callable) -> type[BaseModel]:
    fields = {}
    for p in inspect.signature(fn, eval_str=True).parameters.values():
        ann = p.annotation if p.annotation is not inspect.Parameter.empty else Any
        default = p.default if p.default is not inspect.Parameter.empty else ...
        fields[p.name] = (ann, default)
    return create_model(f"{name}_args", **fields)


class ToolRegistry:
    def __init__(self):
        self.tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> ToolSpec:
        if spec.name in self.tools:
            raise ValueError(f"duplicate tool name: {spec.name}")
        self.tools[spec.name] = spec
        return spec

    def tool(self, name: str | None = None, readonly: bool = False, tier: str = TIER_NORMAL):
        """装饰器：参数描述写在 Annotated[..., Field(description=...)] 里，工具描述取 docstring。"""
        def deco(fn):
            n = name or fn.__name__
            self.register(ToolSpec(n, inspect.getdoc(fn) or n, _model_from_signature(n, fn), fn, readonly, tier))
            return fn
        return deco

    def subset(self, names: list[str]) -> "ToolRegistry":
        r = ToolRegistry()
        for n in names:
            if n in self.tools:
                r.register(self.tools[n])
        return r

    def schemas(self) -> list[dict]:
        return [t.schema() for t in self.tools.values()]

    def is_readonly(self, name: str) -> bool:
        t = self.tools.get(name)
        return bool(t and t.readonly)

    def execute(self, call) -> ToolResult:
        """不抛异常：未知工具 / 非法 JSON / 校验失败 / 执行异常都转成 is_error 的结果。"""
        t0 = time.perf_counter()

        def done(content, is_error):
            return ToolResult(call.id, call.name, content, is_error, time.perf_counter() - t0)

        spec = self.tools.get(call.name)
        if spec is None:
            return done(f"Error: unknown tool '{call.name}'. Available tools: {', '.join(self.tools)}", True)
        try:
            raw = json.loads(call.arguments or "{}")
        except json.JSONDecodeError as e:
            return done(f"Error: arguments are not valid JSON ({e}). Retry with a valid JSON object.", True)
        if not isinstance(raw, dict):
            return done("Error: arguments must be a JSON object.", True)
        if spec.args_model is None:  # 外部 schema：只检查必填字段，类型校验交给服务端
            missing = [k for k in (spec.json_schema or {}).get("required", []) if k not in raw]
            if missing:
                return done(f"Error: invalid arguments for '{call.name}': missing required {missing}", True)
            kwargs = raw
        else:
            try:
                kwargs = spec.args_model.model_validate(raw).model_dump()
            except ValidationError as e:
                problems = "; ".join(f"{'.'.join(map(str, err['loc'])) or '(root)'}: {err['msg']}" for err in e.errors())
                return done(f"Error: invalid arguments for '{call.name}': {problems}", True)
        try:
            out = spec.fn(**kwargs)
        except ToolError as e:
            return done(f"Error: {e}", True)
        except Exception as e:
            return done(f"Error: {type(e).__name__}: {e}", True)
        return done(out if isinstance(out, str) else json.dumps(out, ensure_ascii=False), False)


class ToolError(Exception):
    """工具主动报告的可预期错误（文件不存在、权限拒绝等），消息直接给模型看。"""
