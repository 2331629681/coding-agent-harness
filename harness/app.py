"""把各模块装配成一个可运行的 Agent。CLI 和评测都走这里，保证评测的就是实际产品形态。"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from harness.agent import DEFAULT_SYSTEM, Agent, Tracer
from harness.context import make_strategy
from harness.llm import LLM, MeteredLLM, UsageMeter
from harness.mcp import McpClient, register_mcp_tools
from harness.memory import ProjectMemory, SessionStore
from harness.sandbox import Sandbox, auto_approve, auto_deny, interactive_confirmer, register_builtin_tools
from harness.skills import SkillLibrary
from harness.subagent import DELEGATE_HINT, DELEGATE_REQUIRED, register_delegate_tool, subagent_system
from harness.tools import ToolRegistry

ROOT = Path(__file__).resolve().parent.parent
CONFIRMERS = {"ask": interactive_confirmer, "auto": auto_approve, "deny": auto_deny}


@dataclass
class HarnessConfig:
    workspace: str
    strategy: str = "summarize"
    strategy_kwargs: dict = field(default_factory=dict)
    subagent: bool = False
    delegate_policy: str = "encourage"  # encourage（模型自己决定）| require（提示词强制先委派）
    permission: str = "ask"  # ask | auto | deny（deny 级命令无论如何都会被拒绝）
    max_steps: int = 40
    sub_max_steps: int = 20
    skills_dirs: list[str] = field(default_factory=lambda: [str(ROOT / "skills")])
    mcp_config: str | None = None
    trace_path: str | None = None
    memory: bool = True
    parallel: bool = True


@dataclass
class Harness:
    agent: Agent
    sandbox: Sandbox
    meter: UsageMeter
    tracer: Tracer
    sessions: SessionStore
    mcp_clients: list[McpClient]

    def close(self):
        for c in self.mcp_clients:
            c.close()


def build(cfg: HarnessConfig, llm=None) -> Harness:
    ws = Path(cfg.workspace).resolve()
    meter = UsageMeter()
    base_llm = llm or LLM()
    tracer = Tracer(cfg.trace_path)
    sb = Sandbox(ws, confirmer=CONFIRMERS[cfg.permission])
    reg = register_builtin_tools(ToolRegistry(), sb, write=True)
    system = DEFAULT_SYSTEM

    skills = SkillLibrary([d for d in cfg.skills_dirs if Path(d).is_dir()] + [str(ws / ".harness" / "skills")])
    skills.register_tools(reg)
    system += skills.system_section()

    if cfg.memory:
        pm = ProjectMemory(ws)
        pm.register_tools(reg)
        system += pm.system_section()

    clients = []
    if cfg.mcp_config:
        servers = json.loads(Path(cfg.mcp_config).read_text(encoding="utf-8"))["mcpServers"]
        for name, spec in servers.items():
            c = McpClient(name, spec["command"], [a.replace("${workspace}", str(ws)) for a in spec.get("args", [])],
                          cwd=str(ws))  # 相对路径按工作区解析
            c.initialize()
            register_mcp_tools(reg, c, spec.get("allow"))
            clients.append(c)
            tracer.log("mcp_connected", server=name, info=c.server_info.get("serverInfo"))

    skw = dict(cfg.strategy_kwargs)
    if cfg.strategy in ("spill", "spill_append"):
        skw.setdefault("spill_dir", str(ws / ".harness" / "spill"))
    strategy = make_strategy(cfg.strategy, **skw)

    if cfg.subagent:
        ro = register_builtin_tools(ToolRegistry(), sb, write=False)

        def make_child(n: int) -> Agent:
            return Agent(MeteredLLM(base_llm, meter, "subagent"), ro, strategy=strategy.fresh(),
                         system=subagent_system(), max_steps=cfg.sub_max_steps, tracer=tracer, name=f"sub{n}",
                         parallel=cfg.parallel)
        register_delegate_tool(reg, make_child)
        system += DELEGATE_HINT + (DELEGATE_REQUIRED if cfg.delegate_policy == "require" else "")

    agent = Agent(MeteredLLM(base_llm, meter, "main"), reg, strategy=strategy, system=system,
                  max_steps=cfg.max_steps, tracer=tracer, parallel=cfg.parallel)
    return Harness(agent, sb, meter, tracer, SessionStore(ws), clients)
