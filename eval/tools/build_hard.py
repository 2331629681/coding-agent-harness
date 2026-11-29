"""Generate the HARD task set into eval/tasks_hard/ (deterministic, seeded).

Usage: python eval/tools/build_hard.py
Running it twice yields byte-identical output.
"""
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import framework  # noqa: E402  (reuse base_text / patch helpers)

EVAL = os.path.dirname(HERE)
OUT = os.path.join(EVAL, "tasks_hard")
TRAILER = (
    "\n\nYou may run the existing test suite with `python -m pytest -q` "
    "from the repository root."
)
CATEGORIES = ("hard_diagnosis", "hard_multimodule", "hard_feature")

base_text = framework.base_text
patch = framework.patch

REGISTRY = []


def add(tid, category, pressure, prompt, hidden, files=None, solution=None):
    assert category in CATEGORIES, category
    REGISTRY.append(dict(id=tid, category=category, pressure=pressure,
                         prompt=prompt.strip() + TRAILER, hidden=hidden,
                         files=files or {}, solution=solution or {}))


def restore(*rels):
    """Solution overlay that restores the pristine base version of files."""
    return {rel: base_text(rel) for rel in rels}


def _write(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if isinstance(content, str):
        content = content.replace("\r\n", "\n").encode("utf-8")
    with open(path, "wb") as fh:
        fh.write(content)


def emit_all():
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    for t in REGISTRY:
        num = t["id"].split("_")[0]
        d = os.path.join(OUT, t["id"])
        os.makedirs(os.path.join(d, "files"), exist_ok=True)
        os.makedirs(os.path.join(d, "solution"), exist_ok=True)
        meta = {"id": t["id"], "prompt": t["prompt"], "category": t["category"],
                "pressure": t["pressure"]}
        _write(os.path.join(d, "task.json"), json.dumps(meta, indent=2, ensure_ascii=True) + "\n")
        for rel, content in t["files"].items():
            _write(os.path.join(d, "files", rel), content)
        for rel, content in t["solution"].items():
            _write(os.path.join(d, "solution", rel), content)
        _write(os.path.join(d, "hidden_tests", f"test_hidden_{num}.py"), t["hidden"])


def main():
    import importlib
    api = sys.modules[__name__]
    import hard_tasks_1
    hard_tasks_1.register(api)
    for n in range(2, 11):
        path = os.path.join(HERE, f"hard_h{n:02d}.py")
        if os.path.exists(path):
            importlib.import_module(f"hard_h{n:02d}").register(api)
    emit_all()
    for t in REGISTRY:
        size = sum(len(c) if isinstance(c, (bytes, str)) else 0 for c in t["files"].values())
        print(f"{t['id']:34s} {t['category']:18s} files={size / 1024:8.1f} KB")


if __name__ == "__main__":
    main()
