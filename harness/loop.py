"""阶段 1：最小 Agent Loop（<100 行）。

约定（tests/test_loop.py 按这个约定测试）：
- tools: {工具名: Tool}，Tool.schema 是 OpenAI function schema 里的 "function" 部分
  （{"name", "description", "parameters"}），Tool.fn(**kwargs) -> str
- llm.chat(messages, tools) -> LLMReply（见 harness/llm.py），assistant_message(reply) 可直接追加进 messages
- 每个 tool_call 都必须有一条对应的 {"role": "tool", "tool_call_id": ..., "content": ...}，
  顺序与 reply.tool_calls 一致
- 工具报错 / 工具不存在 / 参数不是合法 JSON：不要抛异常，把错误文本作为 tool 结果回传给模型
- 模型不再调用工具 => 结束，stopped="done"；达到 max_steps 次 LLM 调用仍未结束 => stopped="max_steps"
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Callable

from harness.llm import assistant_message


@dataclass
class Tool:
    schema: dict
    fn: Callable[..., str]


@dataclass
class AgentResult:
    final: str | None
    messages: list[dict]
    steps: int  # LLM 调用次数
    stopped: str  # "done" | "max_steps"
    usage: dict = field(default_factory=dict)  # 累计 prompt_tokens / completion_tokens


SYSTEM_PROMPT = "You are a coding agent. Use the tools to complete the task, then reply with a short summary."


def execute_tool(tools: dict[str, Tool], call) -> str:
    """执行单个工具调用。所有错误都转成文本返回，让模型看到后自我修正，而不是让循环崩掉。"""
    tool = tools.get(call.name)
    if tool is None:
        return f"Error: unknown tool '{call.name}'. Available tools: {', '.join(tools)}"
    try:
        args = json.loads(call.arguments or "{}")
    except json.JSONDecodeError as e:
        return f"Error: arguments for '{call.name}' are not valid JSON ({e}). Please retry with valid JSON."
    if not isinstance(args, dict):
        return f"Error: arguments for '{call.name}' must be a JSON object."
    try:
        return str(tool.fn(**args))
    except Exception as e:  # 工具内部异常也回传，包括参数名不对导致的 TypeError
        return f"Error: {type(e).__name__}: {e}"


def run_agent(task: str, llm, tools: dict[str, Tool], system: str = SYSTEM_PROMPT,
              max_steps: int = 20) -> AgentResult:
    messages = [{"role": "system", "content": system}, {"role": "user", "content": task}]
    schemas = [{"type": "function", "function": t.schema} for t in tools.values()]
    usage = {"prompt_tokens": 0, "completion_tokens": 0, "cached_tokens": 0}

    for step in range(1, max_steps + 1):
        reply = llm.chat(messages, schemas)
        for k in usage:
            usage[k] += reply.usage.get(k, 0)
        # assistant 消息必须先于 tool 结果入列，否则 API 会因 tool_call_id 找不到来源而报错
        messages.append(assistant_message(reply))
        if not reply.tool_calls:
            return AgentResult(reply.content, messages, step, "done", usage)
        # 按 tool_calls 原顺序执行并回填，保证每个 id 都有且只有一条结果
        for call in reply.tool_calls:
            messages.append({"role": "tool", "tool_call_id": call.id, "content": execute_tool(tools, call)})

    return AgentResult(None, messages, max_steps, "max_steps", usage)
