"""OpenAI 兼容接口的薄封装：统一返回结构，记录 token 用量。"""
from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str  # 原始 JSON 字符串，解析/校验交给调用方（模型可能给出非法 JSON）


@dataclass
class LLMReply:
    content: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict = field(default_factory=dict)  # prompt_tokens / completion_tokens / cached_tokens


class LLM:
    def __init__(self, model: str | None = None, temperature: float = 0.0):
        self.client = OpenAI(base_url=os.environ["LLM_BASE_URL"], api_key=os.environ["LLM_API_KEY"],
                             timeout=150, max_retries=6)  # 中转站高峰排队严重，超时多重试几次
        self.model = model or os.environ["LLM_MODEL"]
        self.temperature = temperature
        self.extra_body = {"thinking": {"type": "disabled"}} if os.getenv("LLM_THINKING", "disabled") == "disabled" else {}

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> LLMReply:
        # 以 "_" 开头的键是 harness 自己的元数据（工具名、tier、步数），发给 API 前去掉
        messages = [{k: v for k, v in m.items() if not k.startswith("_")} for m in messages]
        kwargs = dict(model=self.model, messages=messages, temperature=self.temperature, extra_body=self.extra_body)
        if tools:
            kwargs["tools"] = tools
        t0 = time.perf_counter()
        resp = self.client.chat.completions.create(**kwargs)
        latency = time.perf_counter() - t0
        msg = resp.choices[0].message
        calls = [ToolCall(tc.id, tc.function.name, tc.function.arguments or "{}") for tc in (msg.tool_calls or [])]
        u = resp.usage
        usage = {}
        if u:
            details = getattr(u, "prompt_tokens_details", None)
            usage = {"prompt_tokens": u.prompt_tokens, "completion_tokens": u.completion_tokens,
                     "cached_tokens": getattr(details, "cached_tokens", 0) or 0}
        usage["latency"] = round(latency, 2)
        return LLMReply(msg.content, calls, usage)


class UsageMeter:
    """跨主 Agent / 摘要 / Subagent 统一记账，按来源分组。线程安全（Subagent 可能并行）。"""

    KEYS = ("prompt_tokens", "completion_tokens", "cached_tokens")

    def __init__(self):
        self.by_source: dict[str, dict] = {}
        self._lock = threading.Lock()

    def add(self, source: str, usage: dict) -> None:
        with self._lock:
            d = self.by_source.setdefault(source, {k: 0 for k in self.KEYS} | {"calls": 0})
            for k in self.KEYS:
                d[k] += usage.get(k, 0)
            d["calls"] += 1

    def total(self) -> dict:
        t = {k: 0 for k in self.KEYS} | {"calls": 0}
        for d in self.by_source.values():
            for k in t:
                t[k] += d[k]
        return t


class MeteredLLM:
    """给 LLM 套一层记账，source 用来区分 main / summary / subagent。"""

    def __init__(self, llm, meter: UsageMeter, source: str):
        self.llm, self.meter, self.source = llm, meter, source

    def chat(self, messages, tools=None) -> LLMReply:
        reply = self.llm.chat(messages, tools)
        self.meter.add(self.source, reply.usage)
        return reply

    def with_source(self, source: str) -> "MeteredLLM":
        return MeteredLLM(self.llm, self.meter, source)


def assistant_message(reply: LLMReply) -> dict:
    """把 LLMReply 还原成可以追加进 messages 的 assistant 消息（OpenAI 格式）。"""
    m: dict = {"role": "assistant", "content": reply.content}
    if reply.tool_calls:
        m["tool_calls"] = [{"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.arguments}}
                           for c in reply.tool_calls]
    return m
