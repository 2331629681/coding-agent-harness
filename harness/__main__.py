"""命令行入口：python -m harness "修复 xxx" --workspace path [--strategy summarize] [--subagent] [--resume ID]"""
from __future__ import annotations

import argparse
import json
import sys

from harness.app import HarnessConfig, build


def main(argv=None):
    ap = argparse.ArgumentParser(prog="harness")
    ap.add_argument("task", nargs="?", help="task text; omit to read from --task-file")
    ap.add_argument("--task-file")
    ap.add_argument("--workspace", default=".")
    ap.add_argument("--strategy", default="summarize", choices=["none", "truncate", "summarize", "spill", "spill_append"])
    ap.add_argument("--subagent", action="store_true")
    ap.add_argument("--permission", default="ask", choices=["ask", "auto", "deny"])
    ap.add_argument("--max-steps", type=int, default=40)
    ap.add_argument("--mcp-config")
    ap.add_argument("--trace")
    ap.add_argument("--resume", help="session id to continue")
    ap.add_argument("--list-sessions", action="store_true")
    a = ap.parse_args(argv)

    h = build(HarnessConfig(workspace=a.workspace, strategy=a.strategy, subagent=a.subagent, permission=a.permission,
                            max_steps=a.max_steps, mcp_config=a.mcp_config, trace_path=a.trace))
    try:
        if a.list_sessions:
            print("\n".join(h.sessions.list()) or "(no sessions)")
            return 0
        task = a.task or (open(a.task_file, encoding="utf-8").read() if a.task_file else None)
        if not task:
            ap.error("task required")
        sid = a.resume or h.sessions.new_id()
        history = h.sessions.load(a.resume) if a.resume else None
        h.agent.on_messages = lambda msgs: h.sessions.save(sid, msgs)
        r = h.agent.run(task, history=history)
        h.sessions.save(sid, r.messages)
        print(r.final or f"[stopped: {r.stopped}]")
        print(json.dumps({"session": sid, "stopped": r.stopped, "steps": r.steps, "peak_context": r.peak_context,
                          "usage": h.meter.by_source, "compactions": len(r.compactions)}, ensure_ascii=False),
              file=sys.stderr)
        return 0 if r.stopped == "done" else 1
    finally:
        h.close()


if __name__ == "__main__":
    sys.exit(main())
