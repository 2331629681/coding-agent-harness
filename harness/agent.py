"""完整版 Agent：在 loop.py 最小循环的基础上加入
- 并行工具调用（只读工具并发、有副作用的工具串行作为屏障，结果按原顺序回填）
- 可切换的上下文策略、统一记账、jsonl 轨迹、会话持久化钩子
- 异常分类：上下文超长 / API 错误 -> 有明确的 stopped 原因，而不是崩溃
"""
from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from harness.context import ContextStrategy, NoCompaction, total_tokens
from harness.llm import assistant_message
from harness.tools import ToolRegistry, ToolResult

DEFAULT_SYSTEM = """You are a careful coding agent working inside a repository (the workspace root is the current directory).
Use the tools to inspect code, make changes and run tests. Work step by step:
1. Understand the task and locate the relevant code (grep / list_dir / read_file with offset+limit for large files).
2. Make minimal, focused edits with edit_file.
3. Verify by running the relevant tests with run_shell (`python -m pytest -q`).
When several independent read-only lookups are needed, issue them as parallel tool calls in one turn.
When finished, reply with a short summary of what you changed (no tool call)."""


class Tracer:
    """线程安全的 jsonl 事件记录器；path=None 时只保存在内存。"""

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else None
        self.events: list[dict] = []
        self._lock = threading.Lock()
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def log(self, type_: str, **data) -> None:
        ev = {"ts": round(time.time(), 3), "type": type_, **data}
        with self._lock:
            self.events.append(ev)
            if self.path:
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(ev, ensure_ascii=False) + "\n")


@dataclass
class AgentResult:
    final: str | None
    messages: list[dict]
    steps: int
    stopped: str  # done | max_steps | context_overflow | api_error
    peak_context: int = 0  # 单次请求的最大估计 token 数
    tool_errors: int = 0
    compactions: list[dict] = field(default_factory=list)


def is_context_overflow(e: Exception) -> bool:
    s = str(e).lower()
    return any(k in s for k in ("context length", "context_length", "maximum context", "too many tokens", "prompt is too long"))


class Agent:
    def __init__(self, llm, tools: ToolRegistry, strategy: ContextStrategy | None = None, system: str = DEFAULT_SYSTEM,
                 max_steps: int = 40, parallel: bool = True, max_workers: int = 4, tracer: Tracer | None = None,
                 name: str = "main", on_messages: Callable[[list[dict]], None] | None = None):
        self.llm, self.tools = llm, tools
        self.strategy = strategy or NoCompaction()
        self.system, self.max_steps = system, max_steps
        self.parallel, self.max_workers = parallel, max_workers
        self.tracer = tracer or Tracer()
        self.name = name
        self.on_messages = on_messages  # 每步结束回调（会话持久化）

    # ---- 工具执行 -------------------------------------------------------------
    def execute_calls(self, calls) -> list[ToolResult]:
        """连续的只读调用组成一批并发执行；遇到有副作用的调用就单独串行执行（屏障）。
        这样既拿到并行收益，又保证"先写后读"这类依赖的语义与顺序执行一致。结果按原顺序返回。"""
        results: list[ToolResult | None] = [None] * len(calls)
        batch: list[int] = []

        def flush():
            if not batch:
                return
            if len(batch) == 1 or not self.parallel:
                for i in batch:
                    results[i] = self.tools.execute(calls[i])
            else:
                with ThreadPoolExecutor(max_workers=min(self.max_workers, len(batch))) as ex:
                    for i, r in zip(batch, ex.map(lambda j: self.tools.execute(calls[j]), batch)):
                        results[i] = r  # execute 内部不抛异常，单个失败不影响其他调用
            batch.clear()

        for i, c in enumerate(calls):
            if self.tools.is_readonly(c.name):
                batch.append(i)
            else:
                flush()
                results[i] = self.tools.execute(c)
        flush()
        return results  # type: ignore[return-value]

    # ---- 主循环 ---------------------------------------------------------------
    def run(self, task: str, history: list[dict] | None = None) -> AgentResult:
        if history:  # 恢复会话：沿用旧历史，追加新的用户消息
            messages = list(history) + [{"role": "user", "content": task}]
        else:
            messages = [{"role": "system", "content": self.system}, {"role": "user", "content": task}]
        schemas = self.tools.schemas()
        peak, tool_errors = 0, 0
        self.tracer.log("start", agent=self.name, task=task[:2000], strategy=self.strategy.name, tools=list(self.tools.tools))

        def finish(final, steps, stopped):
            self.tracer.log("finish", agent=self.name, steps=steps, stopped=stopped, peak_context=peak,
                            final=(final or "")[:2000])
            return AgentResult(final, messages, steps, stopped, peak, tool_errors, list(self.strategy.events))

        for step in range(1, self.max_steps + 1):
            n_events = len(self.strategy.events)
            messages = self.strategy.prepare(messages, self.llm)
            for ev in self.strategy.events[n_events:]:
                self.tracer.log(ev["type"], agent=self.name, step=step, **{k: v for k, v in ev.items() if k != "type"})
            ctx = total_tokens(messages)
            peak = max(peak, ctx)
            try:
                reply = self.llm.chat(messages, schemas)
            except Exception as e:
                stopped = "context_overflow" if is_context_overflow(e) else "api_error"
                self.tracer.log("llm_error", agent=self.name, step=step, error=f"{type(e).__name__}: {e}"[:500])
                return finish(None, step, stopped)
            self.tracer.log("llm_call", agent=self.name, step=step, context_est=ctx, n_messages=len(messages),
                            tool_calls=[c.name for c in reply.tool_calls], **reply.usage)
            msg = assistant_message(reply)
            msg["_meta"] = {"step": step}
            messages.append(msg)
            if not reply.tool_calls:
                self._persist(messages)
                return finish(reply.content, step, "done")
            for c, r in zip(reply.tool_calls, self.execute_calls(reply.tool_calls)):
                tool_errors += r.is_error
                spec = self.tools.tools.get(c.name)
                messages.append({"role": "tool", "tool_call_id": c.id, "content": r.content,
                                 "_meta": {"tool": c.name, "args": c.arguments[:300], "is_error": r.is_error,
                                           "tier": spec.tier if spec else None, "step": step}})
                self.tracer.log("tool_call", agent=self.name, step=step, tool=c.name, args=c.arguments[:500],
                                is_error=r.is_error, out_chars=len(r.content), duration=round(r.duration, 3),
                                preview=r.content[:300])
            self._persist(messages)
        return finish(None, self.max_steps, "max_steps")

    def _persist(self, messages: list[dict]) -> None:
        if self.on_messages:  # 压缩会改写历史，所以每步保存完整快照而不是增量追加
            self.on_messages(messages)
