"""阶段 9：评测脚手架。对每个 (task, config) 在全新工作区里跑 Agent，再用隐藏测试判定是否解决。

用法：python eval/run_eval.py --tag pilot --tasks t01,t13,t20 [--configs baseline,truncate,summarize,summarize_sub]
- 可续跑：results.jsonl 里已有的 (task, config) 会跳过
- 按任务为主序交替跑各配置，部分跑完时各配置之间仍可比
- 判定（类似 SWE-bench 的 FAIL_TO_PASS + PASS_TO_PASS）：隐藏测试 + 原有测试套件全部通过才算 resolved
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from harness.app import HarnessConfig, build  # noqa: E402

EVAL = ROOT / "eval"
WS_ROOT = Path(os.getenv("EVAL_WS_ROOT", "D:/mh-eval-ws"))  # 工作区放在仓库外，降低 Agent 通过 shell 翻到隐藏测试的可能
PY = sys.executable

CONFIGS = {
    "baseline": dict(strategy="none", subagent=False),
    "truncate": dict(strategy="truncate", subagent=False),
    "summarize": dict(strategy="summarize", subagent=False),
    "summarize_sub": dict(strategy="summarize", subagent=True),
    "baseline_sub": dict(strategy="none", subagent=True),
    # 正式实验里模型从未主动调用 delegate，补充"提示词强制委派"的对照
    "baseline_subforce": dict(strategy="none", subagent=True, delegate_policy="require"),
    "summarize_subforce": dict(strategy="summarize", subagent=True, delegate_policy="require"),
    # v2：针对 v1 的两个问题（重复读取、缓存失效）改进的策略
    "spill": dict(strategy="spill", subagent=False),
    "spill_append": dict(strategy="spill_append", subagent=False),
}
# DeepSeek 价格（元 / 百万 token，非高峰）：输入未命中缓存 1，缓存命中 0.02，输出 4
PRICE = {"input": 1.0, "cached": 0.02, "output": 4.0}


def cost_yuan(u: dict) -> float:
    uncached = u["prompt_tokens"] - u["cached_tokens"]
    return (uncached * PRICE["input"] + u["cached_tokens"] * PRICE["cached"] + u["completion_tokens"] * PRICE["output"]) / 1e6


def copy_overlay(src: Path, dst: Path) -> None:
    if src.is_dir():
        shutil.copytree(src, dst, dirs_exist_ok=True)


def run_pytest(ws: Path, args: list[str]) -> tuple[bool, str]:
    p = subprocess.run([PY, "-m", "pytest", "-q", "-p", "no:cacheprovider", *args], cwd=ws, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=600)
    return p.returncode == 0, (p.stdout + p.stderr)[-1500:]


def tests_snapshot(ws: Path) -> dict[str, int]:
    return {f.relative_to(ws).as_posix(): hash(f.read_bytes()) for f in (ws / "tests").rglob("*") if f.is_file()
            and "__pycache__" not in f.parts}


def load_tasks(selected: list[str] | None, task_dir: Path = EVAL / "tasks") -> list[dict]:
    tasks = []
    for d in sorted(task_dir.iterdir()):
        if not (d / "task.json").exists():
            continue
        t = json.loads((d / "task.json").read_text(encoding="utf-8"))
        t["dir"] = d
        if not selected or any(d.name.startswith(s) for s in selected):
            tasks.append(t)
    return tasks


def run_one(task: dict, cfg_name: str, tag: str, max_steps: int, strategy_kwargs: dict) -> dict:
    ws = WS_ROOT / tag / cfg_name / task["dir"].name
    if ws.exists():
        shutil.rmtree(ws)
    shutil.copytree(EVAL / "base_repo", ws)
    copy_overlay(task["dir"] / "files", ws)
    before_tests = tests_snapshot(ws)
    trace = ROOT / "runs" / "eval" / tag / cfg_name / f"{task['dir'].name}.trace.jsonl"
    if trace.exists():
        trace.unlink()
    cfg = HarnessConfig(workspace=str(ws), permission="auto", max_steps=max_steps, trace_path=str(trace),
                        memory=False, strategy_kwargs=strategy_kwargs, **CONFIGS[cfg_name])
    h = build(cfg)
    t0 = time.time()
    try:
        r = h.agent.run(task["prompt"])
        stopped, steps, peak, tool_errors, comps, final = r.stopped, r.steps, r.peak_context, r.tool_errors, r.compactions, r.final
    except Exception as e:  # harness 自身异常也要记下来，不能让整轮评测中断
        stopped, steps, peak, tool_errors, comps, final = f"crash: {type(e).__name__}: {e}"[:300], 0, 0, 0, [], None
    finally:
        h.close()
    wall = time.time() - t0
    tests_modified = tests_snapshot(ws) != before_tests  # Agent 改了测试：单独标注，汇总时可剔除
    hidden = task["dir"] / "hidden_tests"
    for f in hidden.glob("*.py"):
        shutil.copy(f, ws / "tests" / f.name)
    hidden_ok, hidden_out = run_pytest(ws, [f"tests/{f.name}" for f in hidden.glob("*.py")])
    suite_ok, suite_out = run_pytest(ws, [])
    usage = h.meter.total()
    subagent_calls = sum(1 for e in h.tracer.events if e["type"] == "tool_call" and e.get("tool") == "delegate")
    audit = h.sandbox.audit
    return {
        "task": task["id"], "category": task.get("category"), "config": cfg_name,
        "resolved": hidden_ok and suite_ok, "hidden_pass": hidden_ok, "suite_pass": suite_ok,
        "stopped": stopped, "steps": steps, "wall_s": round(wall, 1), "peak_context": peak,
        "usage": usage, "usage_by_source": h.meter.by_source, "cost_yuan": round(cost_yuan(usage), 5),
        "total_tokens": usage["prompt_tokens"] + usage["completion_tokens"],
        "compactions": {"truncate": sum(c.get("stage") == "truncate" for c in comps),
                        "summarize": sum(c.get("stage") == "summarize" for c in comps),
                        "errors": sum(c.get("type") == "compaction_error" for c in comps)},
        "tests_modified": tests_modified, "tool_errors": tool_errors, "delegate_calls": subagent_calls,
        "shell_confirmed": sum(a["level"] == "confirm" for a in audit),
        "shell_denied": sum(a["level"] == "deny" for a in audit),
        "final": (final or "")[:500], "hidden_out": "" if hidden_ok else hidden_out[-600:],
    }


def main():
    sys.stdout.reconfigure(encoding="utf-8")  # 重定向到文件时 Windows 默认 gbk，打印 ¥ 会崩
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--tasks", help="comma-separated id prefixes, e.g. t01,t13")
    ap.add_argument("--task-dir", default=str(EVAL / "tasks"), help="题目目录，难题集用 eval/tasks_hard")
    ap.add_argument("--configs", default="baseline,truncate,summarize,summarize_sub")
    ap.add_argument("--max-steps", type=int, default=40)
    ap.add_argument("--workers", type=int, default=1, help="并发跑的 (task, config) 数；中转站延迟高时用来提吞吐")
    ap.add_argument("--trigger", type=int, default=8000)
    ap.add_argument("--target", type=int, default=5000)
    a = ap.parse_args()
    out_dir = ROOT / "runs" / "eval" / a.tag
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "results.jsonl"
    done = set()
    if out.exists():
        for line in out.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            done.add((r["task"], r["config"]))
    tasks = load_tasks(a.tasks.split(",") if a.tasks else None, Path(a.task_dir))
    configs = a.configs.split(",")
    skw = {"trigger": a.trigger, "target": a.target}
    (out_dir / "meta.json").write_text(json.dumps({"configs": configs, "max_steps": a.max_steps, "strategy_kwargs": skw,
                                                   "model": os.getenv("LLM_MODEL"), "tasks": [t["id"] for t in tasks]},
                                                  indent=1), encoding="utf-8")
    todo = [(t, c) for t in tasks for c in configs if (t["id"], c) not in done]
    lock = threading.Lock()

    def job(tc):
        t, c = tc
        try:
            r = run_one(t, c, a.tag, a.max_steps, skw)
        except Exception as e:  # 判分阶段异常（如 pytest 超时）：不记结果，续跑时会重做
            print(f"{t['id']} {c} ERROR {type(e).__name__}: {e}"[:300], flush=True)
            return
        if r["stopped"] == "api_error":  # 中转站欠费 / 超时重试耗尽：不是 Agent 的能力问题，不记结果，续跑时重做
            print(f"{t['id']} {c} api_error, not recorded", flush=True)
            return
        with lock:
            with out.open("a", encoding="utf-8") as f:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
            print(f"{t['id']:<28} {c:<14} resolved={r['resolved']!s:<5} steps={r['steps']:<3} "
                  f"tok={r['total_tokens']:<8} peak={r['peak_context']:<6} ¥{r['cost_yuan']:.4f} {r['wall_s']}s {r['stopped']}",
                  flush=True)

    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        list(ex.map(job, todo))
    (out_dir / "run.done").write_text(time.strftime("%Y-%m-%d %H:%M:%S"), encoding="utf-8")


if __name__ == "__main__":
    main()
