---
name: pytest-debugging
description: Efficient loop for failing tests - run narrowly, read the assertion, fix, re-run the full suite
---
# Pytest debugging

1. Run narrowly and quietly: `python -m pytest -q -x tests/test_x.py::test_name 2>&1 | tail -40`.
   Use `--tb=short` to cut long tracebacks; never paste the full output of a huge suite into your context.
2. Read the assertion diff: expected vs actual tells you which function returns the wrong value.
3. Locate the code under test with grep, read only that function.
4. Write a one-line hypothesis, make the smallest fix, re-run the single test.
5. Finally run the whole suite `python -m pytest -q 2>&1 | tail -15` to check for regressions.
6. Do not edit tests to make them pass unless the task says the test is wrong.
