"""把 results.jsonl 汇总成对比表（markdown）。用法：python eval/summarize_results.py --tag full [--tag rep2 ...] [--out f.md]"""
from __future__ import annotations

import argparse
import json
import sys
import statistics as st
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load(tags):
    rows = []
    for tag in tags:
        p = ROOT / "runs" / "eval" / tag / "results.jsonl"
        rows += [json.loads(l) | {"tag": tag} for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    return rows


def table(rows, order):
    by = defaultdict(list)
    for r in rows:
        by[r["config"]].append(r)
    lines = ["| config | n | resolved | 解决率 | avg total tok | avg prompt tok | avg uncached | cache hit | avg peak ctx | max peak ctx "
             "| avg steps | compactions trunc/sum | delegate | ¥/task |", "|" + "---|" * 14]
    for c in order:
        rs = by.get(c)
        if not rs:
            continue
        n, solved = len(rs), sum(r["resolved"] for r in rs)
        prompt = sum(r["usage"]["prompt_tokens"] for r in rs)
        cached = sum(r["usage"]["cached_tokens"] for r in rs)
        lines.append(
            f"| {c} | {n} | {solved} | {solved / n:.1%} | {st.mean(r['total_tokens'] for r in rs):,.0f} "
            f"| {prompt / n:,.0f} | {(prompt - cached) / n:,.0f} | {cached / max(prompt, 1):.1%} | {st.mean(r['peak_context'] for r in rs):,.0f} "
            f"| {max(r['peak_context'] for r in rs):,} | {st.mean(r['steps'] for r in rs):.1f} "
            f"| {sum(r['compactions']['truncate'] for r in rs)}/{sum(r['compactions']['summarize'] for r in rs)} "
            f"| {sum(r['delegate_calls'] for r in rs)} | {st.mean(r['cost_yuan'] for r in rs):.4f} |")
    return "\n".join(lines)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", action="append", required=True)
    ap.add_argument("--out")
    ap.add_argument("--by-tag", action="store_true", help="同一配置的不同轮次分开统计（看方差）")
    a = ap.parse_args()
    rows = load(a.tag)
    if a.by_tag:
        rows = [r | {"config": f"{r['config']}@{r['tag']}"} for r in rows]
    order = list(dict.fromkeys(r["config"] for r in rows))
    parts = [f"# Results: {', '.join(a.tag)}\n", "## Overall\n", table(rows, order)]
    for cat in sorted({r["category"] for r in rows}):
        parts += [f"\n## category = {cat}\n", table([r for r in rows if r["category"] == cat], order)]
    per = defaultdict(dict)
    for r in rows:
        per[r["task"]][r["config"]] = r
    parts += ["\n## Per task (resolved, total tokens k, stop reason)\n",
              "| task | " + " | ".join(order) + " |", "|" + "---|" * (len(order) + 1)]
    for t in sorted(per):
        cells = []
        for c in order:
            x = per[t].get(c)
            cells.append("-" if x is None else f"{'Y' if x['resolved'] else 'N'} {x['total_tokens'] // 1000}k {x['stopped'][:10]}")
        parts.append(f"| {t} | " + " | ".join(cells) + " |")
    stops = defaultdict(lambda: defaultdict(int))
    for r in rows:
        stops[r["config"]][r["stopped"][:20]] += 1
    parts.append("\n## Stop reasons\n")
    parts += [f"- {c}: " + ", ".join(f"{k}={v}" for k, v in stops[c].items()) for c in order]
    md = "\n".join(parts)
    if a.out:
        Path(a.out).write_text(md, encoding="utf-8")
    print(md)


if __name__ == "__main__":
    main()
