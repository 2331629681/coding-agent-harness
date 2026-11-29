"""Helpers shared by the task definition modules."""
import json
import os
import shutil
import subprocess
import sys
import tempfile

EVAL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.path.join(EVAL, "base_repo")
TASKS = os.path.join(EVAL, "tasks")

TRAILER = (
    "\n\nYou may run the existing test suite with `python -m pytest -q` "
    "from the repository root."
)

REGISTRY = []


def base_text(rel):
    with open(os.path.join(BASE, rel), encoding="utf-8", newline="") as fh:
        return fh.read()


def patch(rel, *pairs, text=None):
    """Return text of base file `rel` with (old, new) replacements applied."""
    src = base_text(rel) if text is None else text
    for old, new in pairs:
        if src.count(old) != 1:
            raise AssertionError(f"{rel}: expected exactly one match for {old[:60]!r}, got {src.count(old)}")
        src = src.replace(old, new)
    return src


def add(tid, category, pressure, prompt, hidden, files=None, solution=None):
    assert category in ("bugfix", "diagnosis", "feature", "refactor")
    REGISTRY.append(
        dict(
            id=tid,
            category=category,
            pressure=pressure,
            prompt=prompt.strip() + TRAILER,
            hidden=hidden,
            files=files or {},
            solution=solution or {},
        )
    )


def bug(tid, category, pressure, prompt, hidden, rel, old, new, *more):
    """Task where `files` holds buggy text and `solution` holds the base file."""
    pairs = [(old, new)] + list(zip(more[::2], more[1::2]))
    buggy = patch(rel, *pairs)
    add(tid, category, pressure, prompt, hidden,
        files={rel: buggy}, solution={rel: base_text(rel)})


def _write(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if isinstance(content, bytes):
        data = content
    else:
        data = content.replace("\r\n", "\n").encode("utf-8")
    with open(path, "wb") as fh:
        fh.write(data)


def overlay_into(dest, overlay):
    for rel, content in overlay.items():
        _write(os.path.join(dest, rel), content)


def run_with(files, solution, code):
    """Run python `code` in a temp copy of base + files + solution; return stdout."""
    tmp = tempfile.mkdtemp(prefix="evalgen_")
    try:
        repo = os.path.join(tmp, "repo")
        shutil.copytree(BASE, repo, ignore=shutil.ignore_patterns("__pycache__"))
        overlay_into(repo, files)
        overlay_into(repo, solution)
        proc = subprocess.run(
            [sys.executable, "-c", code], cwd=repo, capture_output=True,
            text=True, encoding="utf-8",
        )
        if proc.returncode != 0:
            raise RuntimeError("generator snippet failed:\n" + proc.stderr)
        return proc.stdout
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def emit_all():
    if os.path.isdir(TASKS):
        shutil.rmtree(TASKS)
    for i, t in enumerate(REGISTRY, start=1):
        num = t["id"].split("_")[0]
        d = os.path.join(TASKS, t["id"])
        os.makedirs(os.path.join(d, "files"), exist_ok=True)
        meta = {
            "id": t["id"],
            "prompt": t["prompt"],
            "category": t["category"],
            "pressure": t["pressure"],
        }
        _write(os.path.join(d, "task.json"), json.dumps(meta, indent=2, ensure_ascii=True) + "\n")
        overlay_into(os.path.join(d, "files"), t["files"])
        overlay_into(os.path.join(d, "solution"), t["solution"])
        os.makedirs(os.path.join(d, "solution"), exist_ok=True)
        _write(os.path.join(d, "hidden_tests", f"test_hidden_{num}.py"), t["hidden"])
