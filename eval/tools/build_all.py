"""Regenerate eval/tasks from the definitions in this directory.

Run with the project venv python:  python eval/tools/build_all.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import framework  # noqa: E402
import tasks_bugfix, tasks_diag, tasks_feature, tasks_refactor  # noqa: E402,E401


def main():
    for mod in (tasks_bugfix, tasks_diag, tasks_feature, tasks_refactor):
        mod.build()
    ids = [t["id"] for t in framework.REGISTRY]
    assert len(ids) == len(set(ids)), "duplicate task ids"
    framework.emit_all()
    print(f"generated {len(ids)} tasks")


if __name__ == "__main__":
    main()
