import sys
from pathlib import Path

import pytest

from harness.agent import Agent
from harness.llm import LLMReply, ToolCall
from harness.mcp import McpClient, McpError, register_mcp_tools
from harness.memory import ProjectMemory, SessionStore
from harness.sandbox import Sandbox, auto_approve, register_builtin_tools
from harness.skills import SkillLibrary
from harness.subagent import register_delegate_tool
from harness.tools import ToolRegistry

from tests.test_loop import FakeLLM, U

ROOT = Path(__file__).resolve().parent.parent


def test_skills_progressive_loading():
    lib = SkillLibrary([ROOT / "skills"])
    sec = lib.system_section()
    assert "log-triage:" in sec and "Never read a log top to bottom" not in sec  # 只注入元数据
    reg = ToolRegistry()
    lib.register_tools(reg)
    body = reg.execute(ToolCall("1", "load_skill", '{"name": "log-triage"}')).content
    assert "Never read a log top to bottom" in body and "data-files.md" in body
    ref = reg.execute(ToolCall("2", "read_skill_reference", '{"name": "log-triage", "file": "data-files.md"}'))
    assert "awk" in ref.content
    esc = reg.execute(ToolCall("3", "read_skill_reference", '{"name": "log-triage", "file": "../SKILL.md"}'))
    assert esc.is_error


def test_project_memory_and_sessions(tmp_path):
    pm = ProjectMemory(tmp_path)
    assert pm.system_section() == ""
    pm.remember("tests run with  python -m pytest -q")
    assert pm.remember("tests run with python -m pytest -q") == "already remembered"
    assert "## Learned" in pm.text() and "Project memory" in pm.system_section()
    ss = SessionStore(tmp_path)
    sid = ss.new_id()
    ss.save(sid, [{"role": "user", "content": "hi", "_meta": {"x": 1}}])
    assert ss.load(sid)[0]["_meta"] == {"x": 1} and ss.list() == [sid]


def test_session_resume_continues_history(tmp_path):
    llm = FakeLLM([LLMReply("first", [], U()), LLMReply("second", [], U())])
    a = Agent(llm, ToolRegistry())
    r1 = a.run("task one")
    r2 = a.run("task two", history=r1.messages)
    assert [m["content"] for m in llm.seen[1] if m["role"] == "user"] == ["task one", "task two"]
    assert r2.final == "second"


def test_mcp_client_against_fake_server():
    c = McpClient("fake", sys.executable, [str(ROOT / "tests" / "fake_mcp_server.py")], timeout=10)
    try:
        assert c.initialize()["serverInfo"]["name"] == "fake"
        reg = ToolRegistry()
        names = register_mcp_tools(reg, c)
        assert names == ["mcp__fake__echo", "mcp__fake__fail"]  # 翻页拿全
        assert reg.is_readonly("mcp__fake__echo") and not reg.is_readonly("mcp__fake__fail")
        assert reg.execute(ToolCall("1", "mcp__fake__echo", '{"text": "hi"}')).content == "echo: hi"
        assert reg.execute(ToolCall("2", "mcp__fake__echo", "{}")).is_error  # 缺必填
        r = reg.execute(ToolCall("3", "mcp__fake__fail", "{}"))
        assert r.is_error and "it failed" in r.content
        with pytest.raises(McpError, match="no such method"):
            c.request("bogus/method")
        assert c.notifications  # 通知被单独收集
    finally:
        c.close()


def test_delegate_returns_only_report(tmp_path):
    (tmp_path / "big.log").write_text("noise\n" * 2000 + "ERROR db timeout\n", encoding="utf-8")
    sb = Sandbox(tmp_path, confirmer=auto_approve)
    child_llm = FakeLLM([LLMReply(None, [ToolCall("g", "grep", '{"pattern": "ERROR"}')], U()),
                         LLMReply("FINDINGS: big.log:2001 ERROR db timeout", [], U())])
    ro = register_builtin_tools(ToolRegistry(), sb, write=False)
    reg = ToolRegistry()
    register_delegate_tool(reg, lambda n: Agent(child_llm, ro, name=f"sub{n}"))
    out = reg.execute(ToolCall("d", "delegate", '{"task": "find the error"}'))
    assert out.content == "FINDINGS: big.log:2001 ERROR db timeout"
    assert len(child_llm.seen[0]) == 2
