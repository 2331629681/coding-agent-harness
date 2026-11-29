"""阶段 4：上下文管理策略（项目重点）。

所有策略实现同一个接口 prepare(messages, llm) -> messages，在每次调用 LLM 前执行；评测只换策略不改代码。

- NoCompaction      基线：全量历史
- TruncateStrategy  超过 trigger 后，把"旧"工具输出按 tier 分级裁剪，直到降到 target 以下
- SummarizeStrategy 先裁剪；仍超标就把旧轮次交给 LLM 生成结构化摘要（滚动合并旧摘要）
- SpillStrategy     缓存友好版：大块工具输出在"进入上下文时"就落盘、只留预览，之后不再改写历史；
                    超过 trigger 才退回 Summarize 的裁剪 + 摘要（v1 评测发现：改写历史让缓存失效、被裁内容会被整段重读）
- SpillAppendStrategy 在 spill 基础上让回退压缩也尽量保住缓存前缀：裁剪从"离最近轮最近"的旧输出开始，
                    旧摘要冻结不再重写，新摘要追加在后面

设计要点：
- 高低水位（trigger / target）：一次压到 target，避免每步都压缩——每次改动历史前缀都会让 prompt cache 失效
- 最近 keep_recent_turns 轮原样保留：模型正在用的信息不能动
- 按"轮"切分：assistant(tool_calls) 和它的 tool 结果要么一起保留要么一起摘要，否则 API 报错
- 原始任务（第一条 user 消息）永远不摘要
- 每次压缩记录一条事件（前后 token 数、裁了几条），评测时可以复盘
"""
from __future__ import annotations

import uuid
from functools import lru_cache
from pathlib import Path

from harness.tools import TIER_BULKY, TIER_KEEP

try:
    import tiktoken
    _enc = tiktoken.get_encoding("cl100k_base")  # DeepSeek 分词器不同，这里只做预算估计，计费以 API usage 为准
except Exception:  # 离线拿不到编码表时退化为按字符估计
    _enc = None


@lru_cache(maxsize=50000)
def count_text(text: str) -> int:
    if not text:
        return 0
    return len(_enc.encode(text, disallowed_special=())) if _enc else len(text) // 3


def message_tokens(m: dict) -> int:
    n = 4 + count_text(m.get("content") or "")
    for tc in m.get("tool_calls") or []:
        n += count_text(tc["function"]["name"]) + count_text(tc["function"]["arguments"])
    return n


def total_tokens(messages: list[dict]) -> int:
    return sum(message_tokens(m) for m in messages)


def turn_starts(messages: list[dict]) -> list[int]:
    """每个 assistant 消息开启一轮；返回各轮起点下标。"""
    return [i for i, m in enumerate(messages) if m["role"] == "assistant"]


class ContextStrategy:
    name = "none"

    def __init__(self):
        self.events: list[dict] = []

    def prepare(self, messages: list[dict], llm) -> list[dict]:
        return messages

    def fresh(self) -> "ContextStrategy":
        """给 Subagent 用：同配置的新实例（事件独立）。"""
        return type(self)()


NoCompaction = ContextStrategy


class TruncateStrategy(ContextStrategy):
    name = "truncate"

    def __init__(self, trigger: int = 20000, target: int = 10000, keep_recent_turns: int = 4,
                 error_cap: int = 600, normal_cap: int = 300, spill_dir: str | None = None, order: str = "oldest"):
        super().__init__()
        self.order = order  # oldest：先裁最旧的（v1）；newest：先裁靠近最近轮的，改动点越靠后，缓存前缀保住得越多
        self.trigger, self.target, self.keep_recent_turns = trigger, target, keep_recent_turns
        self.error_cap, self.normal_cap = error_cap, normal_cap
        self.spill_dir = Path(spill_dir) if spill_dir else None  # 设置后：被裁的原文落盘，占位符给出路径

    def fresh(self):
        return type(self)(self.trigger, self.target, self.keep_recent_turns, self.error_cap, self.normal_cap,
                          spill_dir=self.spill_dir, order=self.order)

    def spill(self, content: str) -> str | None:
        """把原文写到工作区的 .harness/spill/ 下，返回给模型用的相对路径（grep / list_dir 默认跳过 .harness）。"""
        if not self.spill_dir:
            return None
        self.spill_dir.mkdir(parents=True, exist_ok=True)
        f = self.spill_dir / f"{uuid.uuid4().hex[:8]}.txt"
        f.write_text(content, encoding="utf-8")
        return f".harness/spill/{f.name}"

    def protected_from(self, messages: list[dict]) -> int:
        starts = turn_starts(messages)
        return starts[-self.keep_recent_turns] if len(starts) >= self.keep_recent_turns else (starts[0] if starts else len(messages))

    def prepare(self, messages, llm):
        before = total_tokens(messages)
        if before <= self.trigger:
            return messages
        n = self.truncate(messages, before)
        if n:
            self.events.append({"type": "compaction", "stage": "truncate", "before": before,
                                "after": total_tokens(messages), "elided": n})
        return messages

    def truncate(self, messages: list[dict], current: int) -> int:
        """从最旧的工具输出开始，按 tier 分级裁剪，直到总量 <= target。原地修改，返回裁剪条数。"""
        limit, n = self.protected_from(messages), 0
        candidates = messages[:limit] if self.order == "oldest" else messages[limit - 1::-1] if limit else []
        for m in candidates:
            if current <= self.target:
                break
            meta = m.get("_meta") or {}
            if m["role"] != "tool" or meta.get("compacted"):
                continue
            old = message_tokens(m)
            new_content = self.shrink(m["content"], meta)
            if new_content is None:
                continue
            m["content"] = new_content
            m["_meta"] = {**meta, "compacted": True, "orig_tokens": old}
            current += message_tokens(m) - old
            n += 1
        return n

    def shrink(self, content: str, meta: dict) -> str | None:
        tokens = count_text(content)
        tier = meta.get("tier")
        if meta.get("is_error"):
            # 错误信息告诉模型"哪条路走不通"，价值高：保留，只截长
            return None if tokens <= self.error_cap else head_tail(content, self.error_cap)
        if tier == TIER_KEEP:
            return None
        if tier == TIER_BULKY:
            # 原始数据可以重新获取：换成占位符，留下"是什么、怎么拿回来"
            lines = content.splitlines()
            gist = " | ".join(x.strip()[:160] for x in (lines[:1] + lines[-2:]) if x.strip())
            where = meta.get("spilled") or self.spill(content)
            how = (f"Full output saved to {where} ({len(lines)} lines): read_file it with offset/limit or grep it "
                   f"for just the part you need" if where else "Re-run the tool if you need the full content")
            return (f"[old output elided ({tokens} tokens) from {meta.get('tool')}({meta.get('args', '')[:160]}). "
                    f"Gist: {gist}. {how}.]")
        return None if tokens <= self.normal_cap else head_tail(content, self.normal_cap)


def head_tail(text: str, max_tokens: int) -> str:
    """按 token 预算保留头尾（报错的尾部常是关键行）。"""
    chars = max_tokens * 3
    if len(text) <= chars:
        return text
    return text[: chars // 2] + f"\n...[truncated {len(text) - chars} chars]...\n" + text[-chars // 2:]


SUMMARY_PROMPT = """You are compressing the working history of a coding agent so it can continue the SAME task with a much smaller context. The agent will see: the original task, your summary, and the most recent turns verbatim.

Write a factual summary with these sections:
## Progress
What has been done and verified so far; what remains. Be concrete.
## Files
Every file read or modified: path, what was learned or changed (function names, line numbers, exact edits).
## Key facts
Root-cause findings, error messages, test results, config values, IDs. Quote short strings verbatim.
## Dead ends
Approaches already tried that failed, and why, so they are not repeated.
## Next steps
The immediate next actions.

Rules: do not invent anything that is not in the history; prefer exact identifiers over paraphrase; do not paste file contents (the agent can re-read files); at most {max_words} words."""


def render_for_summary(messages: list[dict], max_tool_chars: int = 4000) -> str:
    out = []
    for m in messages:
        if m["role"] == "assistant":
            if m.get("content"):
                out.append(f"ASSISTANT: {m['content']}")
            for tc in m.get("tool_calls") or []:
                out.append(f"TOOL CALL {tc['function']['name']}({tc['function']['arguments'][:500]})")
        elif m["role"] == "tool":
            c = m["content"]
            out.append(f"TOOL RESULT: {c if len(c) <= max_tool_chars else head_tail(c, max_tool_chars // 3)}")
        else:
            out.append(f"{m['role'].upper()}: {m['content']}")
    return "\n".join(out)


class SummarizeStrategy(TruncateStrategy):
    name = "summarize"

    def __init__(self, *args, max_words: int = 500, min_region_tokens: int = 0, append_summaries: bool = False,
                 summary_budget: int = 2500, **kw):
        super().__init__(*args, **kw)
        self.max_words = max_words
        self.min_region_tokens = min_region_tokens  # 0 = v1 行为（不检查）
        # append：旧摘要冻结在前缀里，只摘要上一个摘要之后的部分；摘要总量超过 summary_budget 才整体合并一次
        self.append_summaries, self.summary_budget = append_summaries, summary_budget

    def fresh(self):
        s = super().fresh()
        s.max_words, s.min_region_tokens = self.max_words, self.min_region_tokens
        s.append_summaries, s.summary_budget = self.append_summaries, self.summary_budget
        return s

    def prepare(self, messages, llm):
        before = total_tokens(messages)
        if before <= self.trigger:
            return messages
        n = self.truncate(messages, before)
        mid = total_tokens(messages)
        if n:
            self.events.append({"type": "compaction", "stage": "truncate", "before": before, "after": mid, "elided": n})
        if mid <= self.target:
            return messages
        # 裁剪后仍超 target：说明大头在推理/编辑轮次本身，交给 LLM 摘要
        cut = self.protected_from(messages)
        n_frozen = 0
        if self.append_summaries:
            while 2 + n_frozen < cut and (messages[2 + n_frozen].get("_meta") or {}).get("summary"):
                n_frozen += 1
            if total_tokens(messages[2:2 + n_frozen]) > self.summary_budget:
                n_frozen = 0  # 摘要本身太多了：整体合并一次（会改写前缀，但很少发生）
        head = messages[:2 + n_frozen]  # system + 原始任务（+ 冻结的旧摘要）
        region = messages[2 + n_frozen:cut]
        if len(region) < 3 or total_tokens(region) < self.min_region_tokens:
            return messages  # 可摘要的部分太小：摘要本身就有几百 token，压不出空间，只会白白打破缓存
        summary = self.summarize(region, llm, segment=n_frozen > 0)
        if summary is None:
            return messages
        new = head + [{"role": "user", "content": f"[Summary of earlier work, older turns were compacted]\n{summary}",
                       "_meta": {"summary": True}}] + messages[cut:]
        mid_new = total_tokens(new)
        if self.min_region_tokens and total_tokens(new) >= mid:
            self.events.append({"type": "compaction", "stage": "summarize_discarded", "before": mid,
                                "after": total_tokens(new)})
            return messages  # 摘要没让上下文变小：丢掉它，至少保住前缀缓存
        self.events.append({"type": "compaction", "stage": "summarize", "before": mid, "after": mid_new,
                            "summarized_messages": len(region), "summary_tokens": count_text(summary),
                            "frozen_summaries": n_frozen})
        return new

    def summarize(self, region: list[dict], llm, segment: bool = False) -> str | None:
        intro = ("This is only the latest segment of the history; earlier summaries are kept separately, so summarize "
                 "only what happens in this segment:" if segment else
                 "History to summarize (any earlier summary is included and must be merged):")
        prompt = [{"role": "system", "content": SUMMARY_PROMPT.format(max_words=self.max_words)},
                  {"role": "user", "content": intro + "\n\n" + render_for_summary(region)}]
        try:
            src = llm.with_source("summary") if hasattr(llm, "with_source") else llm
            reply = src.chat(prompt)
        except Exception as e:  # 摘要失败不能让主任务失败：本轮放弃摘要，只保留裁剪结果
            self.events.append({"type": "compaction_error", "error": f"{type(e).__name__}: {e}"[:300]})
            return None
        return (reply.content or "").strip() or None


class SpillStrategy(SummarizeStrategy):
    """在工具输出第一次进入上下文时就决定它的大小，之后尽量不动历史。

    - 新的 bulky 输出超过 preview_tokens：原文落盘，上下文里只放头部预览 + 路径。
      这些消息还没发给过 LLM，此时改它不影响 prompt cache；历史前缀从此保持不变。
    - 总量仍超过 trigger 时才退回父类的"裁旧输出 + 摘要"，它会改写前缀，但很少发生。
    - 防抖：v1 轨迹里约一半的压缩紧跟在上一次压缩之后（最近 K 轮本身就超过 target，每步都重新触发），
      每次都让缓存失效。这里压缩后把触发线抬到 "压缩后大小 + (trigger - target)"，至少再增长这么多才会再压；
      摘要区太小或摘要后没变小就放弃摘要。
    """
    name = "spill"

    def __init__(self, *args, preview_tokens: int = 3000, min_region_tokens: int = 1500, **kw):
        super().__init__(*args, min_region_tokens=min_region_tokens, **kw)
        self.preview_tokens = preview_tokens  # 3000 ≈ 一个 300 行的源文件能完整放下，大日志 / 大 grep 结果才预览
        self.rearm_at = self.trigger

    def fresh(self):
        s = super().fresh()
        s.preview_tokens = self.preview_tokens
        return s

    def prepare(self, messages, llm):
        n = 0
        for m in messages:
            meta = m.get("_meta") or {}
            if m["role"] != "tool" or meta.get("ingested"):
                continue
            meta = m["_meta"] = {**meta, "ingested": True}
            if meta.get("tier") != TIER_BULKY or meta.get("is_error"):
                continue
            tokens = count_text(m["content"])
            if tokens <= self.preview_tokens:
                continue
            m["content"], meta["spilled"] = self.preview(m["content"], tokens)
            meta["orig_tokens"] = tokens
            n += 1
        if n:
            self.events.append({"type": "compaction", "stage": "spill", "spilled": n})
        if total_tokens(messages) <= self.rearm_at:
            return messages
        n_events = len(self.events)
        out = super().prepare(messages, llm)
        if any(e.get("stage") in ("truncate", "summarize") for e in self.events[n_events:]):
            self.rearm_at = max(self.trigger, total_tokens(out) + self.trigger - self.target)
        return out

    def preview(self, content: str, tokens: int) -> tuple[str, str | None]:
        lines = content.splitlines()
        where = self.spill(content)
        keep, used = [], 0
        for line in lines:
            used += count_text(line) + 1
            if used > self.preview_tokens:
                break
            keep.append(line)
        tail = lines[-1] if lines and len(keep) < len(lines) else ""  # read_file 的最后一行是"第几行到第几行"的说明
        where_txt = (f"Full output ({len(lines)} lines) saved to {where}: read_file it with offset/limit or grep it"
                     if where else "Narrow the command (offset/limit, a more specific pattern) to see the rest")
        return ("\n".join(keep) + f"\n...[output truncated: showing first {len(keep)} of {len(lines)} lines, "
                f"{tokens} tokens total. {where_txt}.]\n" + tail), where


class SpillAppendStrategy(SpillStrategy):
    """spill + 回退压缩也保住缓存前缀。

    一次压缩让缓存失效的范围 = 第一个被改动的消息之后的全部内容。v1/spill 从最旧的输出开始裁，改动点靠前，
    几乎整段历史都要按未命中价格重新计费；这里从靠近最近轮的输出开始裁，旧摘要也不再重写。
    代价：更早读过的内容会留得更久（它们往往是任务开头的全局信息，留着也不亏）。
    """
    name = "spill_append"

    def __init__(self, *args, order: str = "newest", append_summaries: bool = True, **kw):
        super().__init__(*args, order=order, append_summaries=append_summaries, **kw)


STRATEGIES = {"none": NoCompaction, "truncate": TruncateStrategy, "summarize": SummarizeStrategy, "spill": SpillStrategy,
              "spill_append": SpillAppendStrategy}


def make_strategy(name: str, **kw) -> ContextStrategy:
    cls = STRATEGIES[name]
    return cls() if cls is NoCompaction else cls(**kw)
