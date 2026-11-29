"""阶段 5：Subagent —— 把"需要大量阅读"的子任务放进独立上下文，只把结论带回主 Agent。

边界划分：
- 只读：子 Agent 只有 read_file / list_dir / grep / 只读 shell（含 pytest），不能改文件。
  写操作留在主 Agent，避免两个上下文对同一文件的认知不一致；也让多个 delegate 可以安全并行。
- 不递归：子 Agent 没有 delegate 工具，防止层层委派失控。
- 独立预算：自己的 max_steps 和上下文策略实例；token 记到同一个 UsageMeter 的 "subagent" 来源下，评测时算总账。
- 回传格式：限定字数的结构化报告（结论 + file:line 证据），不回传原始文件内容。
  超步数时把最后的部分发现也带回去，并明确标注未完成，主 Agent 自己决定是否继续。
"""
from __future__ import annotations

import itertools
from typing import Annotated, Callable

from pydantic import Field

from harness.tools import TIER_KEEP, ToolRegistry

SUBAGENT_SYSTEM = """You are a read-only research subagent for a coding agent. You cannot modify files.
Investigate the question using the tools (grep / list_dir / read_file with offset+limit / read-only shell incl. pytest).
Be efficient: search before reading, read only the relevant line ranges of large files or logs.
Finish with a report (no tool call), at most {max_words} words:
FINDINGS: the direct answer, with evidence as file:line references and short verbatim quotes
RELEVANT CODE: functions/lines the main agent should look at or change
UNCERTAIN: anything you could not confirm
Do not paste whole files."""

DELEGATE_HINT = """
You have a `delegate` tool that runs a read-only subagent in a separate context and returns only its report.
Use it for investigation that would otherwise pull a lot of text into your context: scanning large logs or data files,
searching across many files, or reading long modules to locate a bug. Give it a specific question.
Do the edits and final verification yourself."""


DELEGATE_REQUIRED = """
Delegation policy (mandatory): before reading any log/data file or any source file longer than ~300 lines yourself,
call `delegate` with a specific question about it and work from the report. Only read the exact lines you are going to edit."""


def register_delegate_tool(reg: ToolRegistry, make_child: Callable[[int], "object"], max_words: int = 300) -> None:
    """make_child(n) 返回一个配置好的子 Agent（只读工具、新的上下文策略、独立 tracer 名称）。"""
    counter = itertools.count(1)

    @reg.tool(readonly=True, tier=TIER_KEEP)  # 子 Agent 只读，可与其他只读调用并行
    def delegate(task: Annotated[str, Field(description="a specific, self-contained research question for the subagent")]) -> str:
        """Run a read-only subagent in a fresh context to investigate something; returns only its concise report."""
        child = make_child(next(counter))
        r = child.run(task)
        if r.stopped == "done" and r.final:
            return r.final
        partial = next((m["content"] for m in reversed(r.messages) if m["role"] == "assistant" and m.get("content")), "")
        return f"[subagent stopped early: {r.stopped} after {r.steps} steps; findings may be incomplete]\n{partial[:3000]}"


def subagent_system(max_words: int = 300) -> str:
    return SUBAGENT_SYSTEM.format(max_words=max_words)
