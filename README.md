<div align="center">

# mini-harness

**A framework-free Python Coding Agent Harness focused on switchable context/Prompt-Cache strategies and statistically rigorous evaluation across 30 base + 10 >1MB-log hard tasks.**

<p>
  <a href="README_ZH.md">简体中文（含完整实验数据与逐项结论）</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#evaluation-results">Evaluation Results</a> ·
  <a href="#quick-start">Quick Start</a>
</p>

<p>
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/Core-OpenAI_SDK_%7C_Pydantic_%7C_MCP-0f766e?style=flat-square" alt="Core" />
  <img src="https://img.shields.io/badge/Eval-350%2B_Runs_%7C_Paired_Bootstrap-2563eb?style=flat-square" alt="Eval" />
  <img src="https://img.shields.io/badge/License-MIT-475569?style=flat-square" alt="MIT License" />
</p>

</div>

---

## Overview

Built without LangChain or heavy agent frameworks (pure Python + `openai` SDK + `pydantic` + `tiktoken`), **`mini-harness`** implements a Claude Code–style CLI coding agent and systematically measures the real cost, Prompt Cache, and solve-rate boundaries of context compaction and subagent delegation.

---

## Architecture

```mermaid
flowchart TB
    Entry["CLI (harness/__main__.py) / Eval Runner (eval/run_eval.py)"] --> Build["harness/app.py::build(HarnessConfig)"]
    Build --> Agent["Agent Loop (harness/agent.py)<br/>prepare context -> LLM -> tools -> append results"]

    Agent --> Ctx["ContextStrategy (harness/context.py)<br/>none | truncate | summarize | spill | spill_append"]
    Agent --> Reg["ToolRegistry (harness/tools.py)<br/>Read-Only Parallel · Write Serial Barrier · Pydantic Self-Healing"]
    Agent --> Meter["MeteredLLM & JSONL Tracer (harness/llm.py)<br/>main / summary / subagent usage ledger"]

    Reg --> SB["Process Sandbox (harness/sandbox.py)<br/>Path lock, 3-tier command policy, tree kill, env scrub"]
    Reg --> Sub["Read-Only Subagent (harness/subagent.py)"]
    Reg --> Skills["Progressive Skills (harness/skills.py)"]
    Reg --> MCP["Hand-written stdio JSON-RPC MCP (harness/mcp.py)"]
```

---

## Key Engineering Findings (350+ Runs, Paired Bootstrap 95% CI)

Evaluated with SWE-bench–style hidden tests on a 3.5k-LOC Python repository (`30` base tasks + `10` hard tasks with `>1MB` logs/CSVs):

### 1. Compaction Thrashing & Summary Reduction (`v2 spill` vs `v1 summarize`)

| Strategy (2 × 30 base tasks) | Resolved | Avg Cost | Avg Peak Ctx | Compaction Steps | Back-to-Back Thrashing | LLM Summaries |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `baseline` | 60/60 | ¥0.0242 | 8,148 | 0 | 0 | 0 |
| `summarize` | 60/60 | ¥0.0323 | 6,986 | 33 / 30 | 15 / 10 | 27 / 19 |
| `spill` (artifact offload + hysteresis) | 60/60 | ¥0.0295 | 7,173 | 18 / 21 | **0 / 0** | **4 / 6 (−78%)** |

### 2. Hard Task Suite (10 Multi-Module & >1MB Log Tasks, `trigger=8k`)

| Strategy | Resolved | Avg Cost | Avg Peak Ctx | Avg Steps | Hit `max_steps` |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **`baseline` (no compaction)** | **8/10** | **¥0.122** | 29,661 | 28.1 | 3 |
| `summarize` | 4/10 | ¥0.448 (+268%) | 17,145 (−42%) | 33.7 | 7 |
| `spill` | 6/10 | ¥0.293 (+140%) | 17,909 (−40%) | 34.8 | 5 |
| `spill_append` (newest-first) | 6/10 | ¥0.261 (+115%) | 18,994 (−36%) | 38.6 | 9 |

### Core Takeaway
> **Context compaction is not a "better default" — it is a last-resort guardrail when context genuinely overflows the window.** When Prompt Cache hit pricing is 1/50th of uncached prefill, premature compaction destroys prefix cache hits and triggers re-reads (2.1–3.7× higher cost). Prioritize **disk artifact offloading** for bulky outputs and reserve LLM summarization strictly for high-watermark overflow with hysteresis. Forced Subagent delegation reduces main-agent input by **36%**, while total tokens remain flat.

See [README_ZH.md](README_ZH.md) for full statistical tables, confidence intervals, and design trade-offs.

---

## Quick Start

```bash
python -m pip install -r requirements.txt
# Configure .env with LLM_BASE_URL / LLM_API_KEY / LLM_MODEL (OpenAI-compatible)

python -m harness "Fix failing tests in repo" --workspace path/to/repo --strategy spill --mcp-config mcp.json --trace runs/trace.jsonl
python -m pytest -q
python eval/validate_tasks.py
```

## License

Released under the [MIT License](LICENSE).
