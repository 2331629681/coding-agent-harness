import copy

from harness.llm import LLMReply, ToolCall
from harness.loop import Tool, run_agent


class FakeLLM:
    """按脚本依次返回回复；记录每次收到的 messages 快照。"""

    def __init__(self, replies):
        self.replies = list(replies)
        self.seen = []

    def chat(self, messages, tools=None):
        self.seen.append(copy.deepcopy(messages))
        return self.replies.pop(0)


def U(p=10, c=5):
    return {"prompt_tokens": p, "completion_tokens": c, "cached_tokens": 0}


def make_tools(log):
    def add(a, b):
        log.append(("add", a, b))
        return str(a + b)

    def boom():
        raise RuntimeError("disk on fire")

    schema = lambda n: {"name": n, "description": n, "parameters": {"type": "object", "properties": {}}}
    return {"add": Tool(schema("add"), add), "boom": Tool(schema("boom"), boom)}


def tool_msgs(messages):
    return [m for m in messages if m["role"] == "tool"]


def test_plain_answer():
    llm = FakeLLM([LLMReply("hi", [], U())])
    r = run_agent("say hi", llm, make_tools([]))
    assert (r.final, r.steps, r.stopped) == ("hi", 1, "done")
    assert llm.seen[0][0]["role"] == "system" and llm.seen[0][1] == {"role": "user", "content": "say hi"}


def test_single_tool_then_answer():
    log = []
    llm = FakeLLM([LLMReply(None, [ToolCall("c1", "add", '{"a": 2, "b": 3}')], U()),
                   LLMReply("5", [], U())])
    r = run_agent("2+3", llm, make_tools(log))
    assert log == [("add", 2, 3)] and r.final == "5" and r.steps == 2
    t = tool_msgs(llm.seen[1])
    assert t == [{"role": "tool", "tool_call_id": "c1", "content": "5"}]
    assert llm.seen[1][-2]["tool_calls"][0]["id"] == "c1"  # assistant 消息在 tool 结果之前


def test_parallel_calls_keep_order():
    log = []
    calls = [ToolCall("x", "add", '{"a": 1, "b": 1}'), ToolCall("y", "add", '{"a": 2, "b": 2}')]
    llm = FakeLLM([LLMReply(None, calls, U()), LLMReply("ok", [], U())])
    run_agent("t", llm, make_tools(log))
    assert [(m["tool_call_id"], m["content"]) for m in tool_msgs(llm.seen[1])] == [("x", "2"), ("y", "4")]


def test_errors_are_fed_back():
    calls = [ToolCall("e1", "boom", "{}"), ToolCall("e2", "nope", "{}"), ToolCall("e3", "add", "{bad json")]
    llm = FakeLLM([LLMReply(None, calls, U()), LLMReply("sorry", [], U())])
    r = run_agent("t", llm, make_tools([]))
    assert r.stopped == "done"
    t = tool_msgs(llm.seen[1])
    assert [m["tool_call_id"] for m in t] == ["e1", "e2", "e3"]
    assert "disk on fire" in t[0]["content"]
    assert "nope" in t[1]["content"]
    assert all(m["content"] for m in t)


def test_max_steps():
    loop_reply = lambda i: LLMReply(None, [ToolCall(f"c{i}", "add", '{"a": 1, "b": 1}')], U())
    llm = FakeLLM([loop_reply(i) for i in range(10)])
    r = run_agent("t", llm, make_tools([]), max_steps=3)
    assert (r.stopped, r.steps, len(llm.seen)) == ("max_steps", 3, 3)


def test_usage_accumulates():
    llm = FakeLLM([LLMReply(None, [ToolCall("c1", "add", '{"a": 1, "b": 1}')], U(100, 7)),
                   LLMReply("2", [], U(150, 3))])
    r = run_agent("t", llm, make_tools([]))
    assert r.usage["prompt_tokens"] == 250 and r.usage["completion_tokens"] == 10
