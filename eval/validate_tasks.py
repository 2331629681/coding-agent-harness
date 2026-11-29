"""Validate every task under eval/tasks.

For each task: base_repo + files/ + hidden test must FAIL; then adding solution/
must make the hidden test AND the whole test suite pass.

Usage: python eval/validate_tasks.py [task_id_prefix ...]
Exit code is non-zero if any task is invalid.
"""
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.join(HERE, "base_repo")
TASKS = os.environ.get("EVAL_TASKS_DIR", os.path.join(HERE, "tasks"))  # 难题集: EVAL_TASKS_DIR=eval/tasks_hard
PYTHON = os.environ.get(
    "EVAL_PYTHON",
    os.path.join(os.path.dirname(HERE), ".venv", "Scripts", "python.exe"),
)
if not os.path.exists(PYTHON):
    PYTHON = sys.executable


def overlay(src, dest):
    if not os.path.isdir(src):
        return
    for root, _dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        target = dest if rel == "." else os.path.join(dest, rel)
        os.makedirs(target, exist_ok=True)
        for name in files:
            shutil.copyfile(os.path.join(root, name), os.path.join(target, name))


def run_pytest(repo, *args):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.run(
        [PYTHON, "-m", "pytest", "-q", "-p", "no:cacheprovider", *args],
        cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace",
        env=env, timeout=300,
    )
    return proc.returncode, proc.stdout + proc.stderr


def tail(text, n=12):
    return "\n".join(text.strip().splitlines()[-n:])


def validate(task_dir):
    tid = os.path.basename(task_dir)
    meta = json.load(open(os.path.join(task_dir, "task.json"), encoding="utf-8"))
    problems = []
    tmp = tempfile.mkdtemp(prefix="evalval_")
    try:
        repo = os.path.join(tmp, "repo")
        shutil.copytree(BASE, repo, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
        overlay(os.path.join(task_dir, "files"), repo)
        hidden = glob.glob(os.path.join(task_dir, "hidden_tests", "test_*.py"))
        if len(hidden) != 1:
            return False, "expected exactly one hidden test file"
        hidden_name = os.path.basename(hidden[0])
        shutil.copyfile(hidden[0], os.path.join(repo, "tests", hidden_name))
        target = f"tests/{hidden_name}"

        code, out = run_pytest(repo, target)
        unfixed = code
        if code == 0:
            problems.append("hidden test PASSES on the unfixed repo")
        elif code not in (1, 2):
            problems.append(f"hidden test did not run properly on unfixed repo (exit {code}): {tail(out, 6)}")

        overlay(os.path.join(task_dir, "solution"), repo)
        code, out = run_pytest(repo, target)
        if code != 0:
            problems.append("hidden test FAILS with solution:\n" + tail(out))
        code, out = run_pytest(repo)
        if code != 0:
            problems.append("full suite FAILS with solution:\n" + tail(out))
        return not problems, "; ".join(problems) if problems else f"{meta['category']} (unfixed exit {unfixed})"
    except Exception as exc:  # noqa: BLE001
        return False, f"validator error: {exc!r}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    sys.stdout.reconfigure(errors="replace")
    prefixes = sys.argv[1:]
    dirs = sorted(d for d in glob.glob(os.path.join(TASKS, "[th]*")) if os.path.isdir(d))
    if prefixes:
        dirs = [d for d in dirs if any(os.path.basename(d).startswith(p) for p in prefixes)]
    bad = 0
    for d in dirs:
        ok, info = validate(d)
        print(f"{'OK     ' if ok else 'INVALID'} {os.path.basename(d)}  {info}", flush=True)
        if not ok:
            bad += 1
    print(f"\n{len(dirs) - bad}/{len(dirs)} tasks valid")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
