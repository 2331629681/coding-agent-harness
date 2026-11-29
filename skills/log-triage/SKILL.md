---
name: log-triage
description: Find the root cause in large log or data files without reading them whole (grep-first, then targeted ranges)
---
# Log triage

Large logs blow up your context. Never read a log top to bottom.

1. Size it first: `wc -l <file>` and `ls -la logs/`.
2. Find the signal: grep for `ERROR|CRITICAL|Traceback|Exception|FAIL` with max_results ~50.
   If there are too many hits, count by message: `grep -o "ERROR [a-z_.]*" file | sort | uniq -c | sort -rn | head`.
3. Pick the earliest distinct error, not the most frequent one: cascades repeat downstream symptoms.
4. Read only around it: read_file with offset = hit line - 20, limit = 60.
5. Correlate: grep the request/order id or timestamp from that window to follow one failing flow.
6. Map the log message back to code: grep the literal message text (or its format string) in the source.
7. Confirm the hypothesis with a minimal reproduction or a failing test before editing.

For malformed data files (CSV/JSON lines), see references/data-files.md.
