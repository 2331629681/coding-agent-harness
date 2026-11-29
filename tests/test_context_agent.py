import threading
import time

from harness.agent import Agent
from harness.context import SpillAppendStrategy, SpillStrategy, SummarizeStrategy, TruncateStrategy, total_tokens
from harness.llm import LLMReply, ToolCall
from harness.tools import TIER_BULKY, TIER_KEEP, ToolRegistry

from tests.test_loop import FakeLLM, U


def big(n_words):
    return " ".join(f"w{i}" for i in range(n_words))


def history(n_turns, tool_words=400, tier=TIER_BULKY, error_at=None):
    msgs = [{"role": "system", "content": "sys"}, {"role": "user", "content": "the task"}]
    for t in range(n_turns):
        cid = f"c{t}"
        msgs.append({"role": "assistant", "content": f"thinking {t}", "_meta": {"step": t},
                     "tool_calls": [{"id": cid, "type": "function", "function": {"name": "read_file", "arguments": f'{{"path": "f{t}.py"}}'}}]})
        msgs.append({"role": "tool", "tool_call_id": cid, "content": f"line one {t}\n{big(tool_words)}\nlast line {t}",
                     "_meta": {"tool": "read_file", "args": f'{{"path": "f{t}.py"}}', "tier": tier, "is_error": t == error_at}})
    return msgs


def test_truncate_hysteresis_and_recent_kept():
    msgs = history(10)
    s = TruncateStrategy(trigger=3000, target=4000, keep_recent_turns=3)
    before = total_tokens(msgs)
    out = s.prepare(msgs, llm=None)
    after = total_tokens(out)
    assert before > 3000 and after <= 4000
    tools = [m for m in out if m["role"] == "tool"]
    assert "Re-run the tool" in tools[0]["content"] and "f0.py" in tools[0]["content"]  # 占位符说明了怎么取回
    assert all("compacted" not in m["_meta"] for m in tools[-3:])  # 最近 3 轮原样
    assert s.events[0]["stage"] == "truncate" and s.events[0]["elided"] >= 1
    assert s.prepare(out, llm=None) is out and len(s.events) == 1  # 低于 trigger 不再动


def test_tiers_errors_and_keep():
    msgs = history(8, error_at=0)
    msgs[5]["_meta"]["tier"] = TIER_KEEP  # 第 2 轮的工具输出标记为 keep
    s = TruncateStrategy(trigger=100, target=0, keep_recent_turns=2, error_cap=50)
    s.prepare(msgs, llm=None)
    tools = [m for m in msgs if m["role"] == "tool"]
    assert "truncated" in tools[0]["content"] and "line one 0" in tools[0]["content"]  # 错误保留头尾
    assert "compacted" not in tools[1]["_meta"]  # keep 不裁
    assert "elided" in tools[2]["content"]


def test_pairs_intact_after_summarize():
    msgs = history(10, tool_words=60, tier=TIER_KEEP)  # keep 级别不可裁 -> 逼出摘要
    llm = FakeLLM([LLMReply("## Progress\nread f0..f6", [], U())])
    s = SummarizeStrategy(trigger=1000, target=600, keep_recent_turns=3)
    out = s.prepare(msgs, llm)
    assert out[0]["role"] == "system" and out[1]["content"] == "the task"
    assert out[2]["_meta"]["summary"] and "read f0..f6" in out[2]["content"]
    assert out[3]["role"] == "assistant" and len([m for m in out if m["role"] == "assistant"]) == 3
    ids = {tc["id"] for m in out if m["role"] == "assistant" for tc in m["tool_calls"]}
    assert ids == {m["tool_call_id"] for m in out if m["role"] == "tool"}  # 每个 tool 结果都有来源
    assert "the task" not in llm.seen[0][1]["content"].split("summarize")[0]  # 原始任务不进摘要
    assert s.events[-1]["stage"] == "summarize"


def test_summary_failure_is_soft():
    class Boom:
        def chat(self, *a, **k):
            raise RuntimeError("relay down")
    msgs = history(10, tool_words=60, tier=TIER_KEEP)
    s = SummarizeStrategy(trigger=1000, target=600, keep_recent_turns=3)
    out = s.prepare(msgs, Boom())
    assert len(out) == len(msgs) and s.events[-1]["type"] == "compaction_error"


def slow_registry(log):
    reg = ToolRegistry()

    @reg.tool(readonly=True)
    def slow_read(name: str) -> str:
        """read"""
        log.append(("start", name, threading.get_ident()))
        time.sleep(0.3)
        if name == "bad":
            raise ValueError("bad read")
        return f"content of {name}"

    @reg.tool()
    def write(name: str) -> str:
        """write"""
        log.append(("write", name))
        return "ok"
    return reg


def test_parallel_order_errors_and_barrier():
    log = []
    calls = [ToolCall("a", "slow_read", '{"name": "a"}'), ToolCall("b", "slow_read", '{"name": "bad"}'),
             ToolCall("c", "slow_read", '{"name": "c"}'), ToolCall("w", "write", '{"name": "x"}'),
             ToolCall("d", "slow_read", '{"name": "d"}')]
    agent = Agent(llm=None, tools=slow_registry(log))
    t0 = time.perf_counter()
    res = agent.execute_calls(calls)
    elapsed = time.perf_counter() - t0
    assert [r.call_id for r in res] == ["a", "b", "c", "w", "d"]
    assert res[1].is_error and "bad read" in res[1].content and not res[0].is_error
    assert elapsed < 0.85  # a,b,c 并发(0.3s) + d(0.3s)，串行需要 1.2s
    assert log.index(("write", "x")) == 3  # 写操作在前三个读之后、d 之前


def test_agent_run_with_strategy_and_overflow():
    reg = slow_registry([])
    llm = FakeLLM([LLMReply(None, [ToolCall("a", "slow_read", '{"name": "a"}')], U()), LLMReply("done", [], U())])
    r = Agent(llm, reg, strategy=TruncateStrategy()).run("t")
    assert r.stopped == "done" and r.steps == 2 and r.messages[3]["_meta"]["tool"] == "slow_read"

    class Overflow:
        def chat(self, *a, **k):
            raise RuntimeError("This model's maximum context length is 65536 tokens")
    assert Agent(Overflow(), reg).run("t").stopped == "context_overflow"


def test_spill_previews_new_output_and_keeps_prefix_stable(tmp_path):
    msgs = history(2, tool_words=50)
    s = SpillStrategy(trigger=100000, target=50000, preview_tokens=200, spill_dir=str(tmp_path / ".harness" / "spill"))
    s.prepare(msgs, llm=None)
    assert all("truncated" not in m["content"] for m in msgs if m["role"] == "tool")  # 小输出不动
    snapshot = [dict(m) for m in msgs]
    # 新来一条大输出：只改这一条（还没发给过 LLM），旧消息一个字节都不变
    msgs.append({"role": "assistant", "content": "", "tool_calls": [{"id": "cx", "type": "function",
                 "function": {"name": "read_file", "arguments": '{"path": "big.log"}'}}]})
    full = "\n".join(f"row {i} " + big(10) for i in range(300))
    msgs.append({"role": "tool", "tool_call_id": "cx", "content": full,
                 "_meta": {"tool": "read_file", "args": '{"path": "big.log"}', "tier": TIER_BULKY, "is_error": False}})
    out = s.prepare(msgs, llm=None)
    assert [m["content"] for m in out[:len(snapshot)]] == [m["content"] for m in snapshot]
    last = out[-1]
    assert "output truncated" in last["content"] and last["content"].startswith("row 0")
    saved = tmp_path / last["_meta"]["spilled"]
    assert saved.read_text(encoding="utf-8") == full  # 原文落盘，可按需 read_file / grep
    assert s.events[-1]["stage"] == "spill"
    n = len(s.events)
    s.prepare(out, llm=None)
    assert len(s.events) == n  # 已处理过的消息不会再处理


def test_truncate_placeholder_points_to_spill_file(tmp_path):
    msgs = history(10)
    s = TruncateStrategy(trigger=3000, target=4000, keep_recent_turns=3, spill_dir=str(tmp_path / ".harness" / "spill"))
    s.prepare(msgs, llm=None)
    first = next(m for m in msgs if m["role"] == "tool")
    assert ".harness/spill/" in first["content"] and "grep" in first["content"]


def test_spill_does_not_recompact_every_step():
    # 最近几轮本身就超过 target：v1 的策略会每步都压一次；spill 压一次后要等增长够 (trigger - target) 才再压
    s = SpillStrategy(trigger=3000, target=2000, keep_recent_turns=3, preview_tokens=100000)
    msgs = history(8)
    s.prepare(msgs, llm=None)
    first = [e for e in s.events if e["stage"] == "truncate"]
    assert len(first) == 1
    msgs += history(1)[2:]  # 再来一轮，但增长不到 1000 token
    msgs[-1]["content"] = "small"
    s.prepare(msgs, llm=None)
    assert len([e for e in s.events if e["stage"] == "truncate"]) == 1


def first_changed(a, b):
    return next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))


def test_newest_first_truncation_keeps_longer_prefix():
    # 两种顺序都压到 target 以下，但 newest 的第一个改动点更靠后 → 能命中缓存的前缀更长
    res = {}
    for order in ("oldest", "newest"):
        msgs = history(10)
        orig, target = [m["content"] for m in msgs], total_tokens(msgs) - 1500  # 只需裁掉一部分
        s = TruncateStrategy(trigger=3000, target=target, keep_recent_turns=3, order=order)
        out = s.prepare(msgs, llm=None)
        assert total_tokens(out) <= target
        res[order] = first_changed(orig, [m["content"] for m in out])
    assert res["newest"] > res["oldest"]


def test_append_summaries_freeze_old_summary():
    msgs = history(10, tool_words=60, tier=TIER_KEEP)
    llm = FakeLLM([LLMReply("SUMMARY ONE", [], U()), LLMReply("SUMMARY TWO", [], U())])
    s = SpillAppendStrategy(trigger=1000, target=600, keep_recent_turns=3, preview_tokens=100000, min_region_tokens=0)
    out = s.prepare(msgs, llm)
    assert out[2]["content"].endswith("SUMMARY ONE")
    s.rearm_at = 0  # 跳过防抖，直接测第二次摘要
    out += history(6, tool_words=60, tier=TIER_KEEP)[2:]
    out2 = s.prepare(out, llm)
    assert out2[2]["content"].endswith("SUMMARY ONE")  # 旧摘要原样留在前缀里
    assert out2[3]["_meta"]["summary"] and out2[3]["content"].endswith("SUMMARY TWO")
    assert "summarize only what happens in this segment" in llm.seen[1][1]["content"]
    assert "SUMMARY ONE" not in llm.seen[1][1]["content"]  # 冻结的摘要不再送去重写
