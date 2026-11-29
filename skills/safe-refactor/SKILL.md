---
name: safe-refactor
description: Rename/move/deduplicate code across modules without breaking callers
---
# Safe refactor

1. Find every reference first: grep the symbol name across the repo (code, tests, __init__ exports, strings).
2. Run the test suite before changing anything to know the baseline.
3. Move/rename in the defining module; keep a backward-compatible alias if old imports must keep working
   (e.g. `old_name = new_name`) — check whether the task asks for that.
4. Update callers one by one with edit_file; re-grep to confirm no stale references remain.
5. Re-run the full suite.
