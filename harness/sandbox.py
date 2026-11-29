"""阶段 3：进程级沙箱 + 权限确认 + 内置工具。

没有 Docker，这里是"进程级"隔离，边界如下（面试要如实说）：
- 文件工具：所有路径 resolve 后必须落在工作区内，挡住 ../ 和绝对路径逃逸
- Shell：cwd 锁在工作区、超时杀进程树、输出截断、环境变量去掉 KEY/TOKEN/SECRET
- 命令分三级：allow 直接执行 / confirm 需人工确认 / deny 永远拒绝
- 做不到的：shell 里的程序（如 python -c）仍能访问工作区外文件和网络；真正隔离需要容器/虚拟机。
  Sandbox 只暴露 run()，以后可以换成 docker exec 后端而不改工具层。
"""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Annotated, Callable

from pydantic import Field

from harness.tools import TIER_BULKY, TIER_KEEP, ToolError, ToolRegistry

ALLOW, CONFIRM, DENY = "allow", "confirm", "deny"

DENY_PATTERNS = [
    r"\brm\s+-[a-zA-Z]*r[a-zA-Z]*f?\s+(/|~|\.\.|\*|/\*)(\s|$)",   # rm -rf / ~ .. *
    r"\brm\s+-[a-zA-Z]*f[a-zA-Z]*r\s+(/|~|\.\.|\*)(\s|$)",
    r"\bsudo\b", r"\bmkfs", r"\bdd\s+if=", r"\bshutdown\b", r"\breboot\b", r":\(\)\s*\{",
    r"\b(curl|wget)\b[^|]*\|\s*(ba|z)?sh\b",                       # 远程脚本直接执行
    r"\bgit\s+push\b", r"\bgit\s+reset\s+--hard\b", r"\bgit\s+clean\s+-[a-z]*f",
    r"\bchmod\s+-R\s+777\b", r"\bformat\s+[a-z]:", r"\bdel\s+/s\b", r"Remove-Item\b.*-Recurse",
    r"rm\s+.*\.git(\s|/|$)",
]
# 首个命令词在白名单里、且不含重定向/命令替换，才算只读
READONLY_CMDS = {"ls", "cat", "head", "tail", "wc", "grep", "rg", "pwd", "echo", "sort", "uniq", "diff",
                 "file", "stat", "du", "tree", "which", "true", "cut", "awk", "nl"}
READONLY_GIT = {"status", "diff", "log", "show", "branch", "ls-files"}


def classify_command(cmd: str) -> str:
    for p in DENY_PATTERNS:
        if re.search(p, cmd):
            return DENY
    if re.search(r"[>`]|\$\(", cmd) or re.search(r"\bsed\s+-i", cmd) or re.search(r"\bfind\b.*-(delete|exec)", cmd):
        return CONFIRM
    for seg in re.split(r"&&|\|\||;|\|", cmd):
        try:
            words = shlex.split(seg)
        except ValueError:
            return CONFIRM
        if not words:
            continue
        head = words[0]
        if head in READONLY_CMDS or head == "find":
            continue
        if head == "git" and len(words) > 1 and words[1] in READONLY_GIT:
            continue
        if head in ("python", "python3", "pytest") and ("pytest" in words[:3]):
            continue  # 跑测试视为只读（测试本身可能写文件，这是有意的放宽）
        return CONFIRM
    return ALLOW


def find_bash() -> str:
    if os.getenv("HARNESS_BASH"):
        return os.environ["HARNESS_BASH"]
    if sys.platform != "win32":
        return shutil.which("bash") or "/bin/bash"
    git = shutil.which("git")  # 不用 shutil.which("bash")：可能命中 System32 下的 WSL bash
    if git:
        for parent in Path(git).resolve().parents:
            for cand in (parent / "usr" / "bin" / "bash.exe", parent / "bin" / "bash.exe"):
                if cand.exists():
                    return str(cand)
    raise RuntimeError("Git Bash not found; set HARNESS_BASH")


def truncate_middle(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    head, tail = text[: max_chars * 2 // 3], text[-max_chars // 3:]
    return f"{head}\n... [{len(text) - len(head) - len(tail)} chars omitted] ...\n{tail}"


Confirmer = Callable[[str, str], bool]  # (kind, detail) -> approved?


def interactive_confirmer(kind: str, detail: str) -> bool:
    ans = input(f"\n[confirm {kind}] {detail}\nallow? [y/N] ").strip().lower()
    return ans in ("y", "yes")


def auto_approve(kind: str, detail: str) -> bool:
    return True


def auto_deny(kind: str, detail: str) -> bool:
    return False


class Sandbox:
    def __init__(self, root: str | Path, confirmer: Confirmer = interactive_confirmer,
                 max_output_chars: int = 30000, extra_path: list[str] | None = None):
        self.root = Path(root).resolve()
        self.confirmer = confirmer
        self.max_output_chars = max_output_chars
        self.audit: list[dict] = []  # 每次权限判定都记一条，评测时统计
        self.bash = find_bash()
        env = {k: v for k, v in os.environ.items() if not re.search(r"KEY|TOKEN|SECRET|PASSWORD", k, re.I)}
        # shims/python3 -> python：Windows 的 python3 是 Microsoft Store 别名，调用会弹出 Store 且静默返回 49
        env["PATH"] = os.pathsep.join([*(extra_path or []), str(Path(__file__).parent / "shims"),
                                       str(Path(sys.executable).parent), env.get("PATH", "")])
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        self.env = env

    def resolve(self, path: str) -> Path:
        p = (self.root / path).resolve()
        if p != self.root and self.root not in p.parents:
            raise ToolError(f"path '{path}' is outside the workspace")
        return p

    def rel(self, p: Path) -> str:
        return p.relative_to(self.root).as_posix() or "."

    def check(self, kind: str, detail: str, level: str) -> None:
        approved = level == ALLOW or (level == CONFIRM and self.confirmer(kind, detail))
        self.audit.append({"kind": kind, "detail": detail[:300], "level": level, "approved": approved})
        if not approved:
            reason = "blocked by safety policy" if level == DENY else "denied by user"
            raise ToolError(f"{kind} {reason}: {detail[:200]}. Choose a different, safer approach.")

    def run(self, cmd: str, timeout: int = 60) -> tuple[int, str]:
        self.check("shell", cmd, classify_command(cmd))
        proc = subprocess.Popen([self.bash, "-c", cmd], cwd=self.root, env=self.env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        try:
            out, _ = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            self._kill_tree(proc)
            out, _ = proc.communicate()
            return -1, truncate_middle(out.decode("utf-8", "replace"), self.max_output_chars) + \
                f"\n[timed out after {timeout}s, process killed]"
        return proc.returncode, truncate_middle(out.decode("utf-8", "replace"), self.max_output_chars)

    @staticmethod
    def _kill_tree(proc: subprocess.Popen) -> None:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
        else:
            proc.kill()


SKIP_DIRS = {".git", "__pycache__", ".venv", "node_modules", ".pytest_cache", ".harness"}


def register_builtin_tools(reg: ToolRegistry, sb: Sandbox, write: bool = True) -> ToolRegistry:
    """write=False 时只注册只读工具（给 Subagent 用），run_shell 也只允许 allow 级命令。"""

    @reg.tool(readonly=True, tier=TIER_BULKY)
    def read_file(path: Annotated[str, Field(description="file path relative to workspace root")],
                  offset: Annotated[int, Field(ge=1, description="first line to read (1-based)")] = 1,
                  limit: Annotated[int, Field(ge=1, le=2000, description="max lines to read")] = 400) -> str:
        """Read a text file with line numbers. Use offset/limit to page through large files."""
        p = sb.resolve(path)
        if not p.is_file():
            raise ToolError(f"file not found: {path}")
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        chunk = lines[offset - 1: offset - 1 + limit]
        body = "\n".join(f"{i:>5}\t{line}" for i, line in enumerate(chunk, start=offset))
        end = offset + len(chunk) - 1
        note = f"[{sb.rel(p)}: lines {offset}-{end} of {len(lines)}]"
        if end < len(lines):
            note += f" (more: use offset={end + 1})"
        return truncate_middle(body, sb.max_output_chars) + "\n" + note

    @reg.tool(readonly=True, tier=TIER_BULKY)
    def list_dir(path: Annotated[str, Field(description="directory relative to workspace root")] = ".",
                 depth: Annotated[int, Field(ge=1, le=4)] = 2) -> str:
        """List files and directories (skips .git, __pycache__, .venv). Shows file sizes."""
        base = sb.resolve(path)
        if not base.is_dir():
            raise ToolError(f"not a directory: {path}")
        out = []

        def walk(d: Path, level: int):
            for c in sorted(d.iterdir(), key=lambda x: (x.is_file(), x.name)):
                if c.name in SKIP_DIRS:
                    continue
                pad = "  " * (level - 1)
                if c.is_dir():
                    out.append(f"{pad}{c.name}/")
                    if level < depth:
                        walk(c, level + 1)
                else:
                    out.append(f"{pad}{c.name} ({c.stat().st_size} B)")
        walk(base, 1)
        return truncate_middle("\n".join(out) or "(empty)", sb.max_output_chars)

    @reg.tool(readonly=True, tier=TIER_BULKY)
    def grep(pattern: Annotated[str, Field(description="Python regular expression")],
             path: Annotated[str, Field(description="file or directory to search")] = ".",
             glob: Annotated[str | None, Field(description="filename glob filter, e.g. *.py")] = None,
             max_results: Annotated[int, Field(ge=1, le=500)] = 100) -> str:
        """Search file contents with a regex. Returns path:line: text matches."""
        try:
            rx = re.compile(pattern)
        except re.error as e:
            raise ToolError(f"invalid regex: {e}")
        base = sb.resolve(path)
        files = [base] if base.is_file() else [f for f in base.rglob(glob or "*")
                                               if f.is_file() and not (SKIP_DIRS & set(f.relative_to(base).parts))]
        hits, total = [], 0
        for f in sorted(files):
            try:
                text = f.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            for i, line in enumerate(text.splitlines(), 1):
                if rx.search(line):
                    total += 1
                    if len(hits) < max_results:
                        hits.append(f"{sb.rel(f)}:{i}: {line[:300]}")
        if not hits:
            return "no matches"
        more = f"\n[{total - len(hits)} more matches not shown]" if total > len(hits) else ""
        return truncate_middle("\n".join(hits), sb.max_output_chars) + more

    @reg.tool(readonly=False, tier=TIER_BULKY)  # shell 可能有副作用，不参与并行
    def run_shell(command: Annotated[str, Field(description="bash command, runs in workspace root")],
                  timeout: Annotated[int, Field(ge=1, le=600)] = 120) -> str:
        """Run a bash command in the workspace (e.g. `python -m pytest -q`). Dangerous commands need approval."""
        if not write and classify_command(command) != ALLOW:
            raise ToolError("read-only agent: only read-only commands (ls/cat/grep/git diff/pytest ...) are allowed")
        code, out = sb.run(command, timeout)
        return f"exit code: {code}\n{out}"

    if not write:
        return reg

    @reg.tool(tier=TIER_KEEP)
    def write_file(path: Annotated[str, Field(description="file path relative to workspace root")],
                   content: Annotated[str, Field(description="full new file content")]) -> str:
        """Create or overwrite a file with the given content."""
        p = sb.resolve(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        existed = p.exists()
        p.write_text(content, encoding="utf-8", newline="")
        return f"{'overwrote' if existed else 'created'} {sb.rel(p)} ({len(content.splitlines())} lines)"

    @reg.tool(tier=TIER_KEEP)
    def edit_file(path: Annotated[str, Field(description="file path relative to workspace root")],
                  old_string: Annotated[str, Field(description="exact text to replace, must be unique unless replace_all")],
                  new_string: Annotated[str, Field(description="replacement text")],
                  replace_all: bool = False) -> str:
        """Replace an exact string in a file. Read the file first; include enough context to make old_string unique."""
        p = sb.resolve(path)
        if not p.is_file():
            raise ToolError(f"file not found: {path}")
        text = p.read_text(encoding="utf-8")
        n = text.count(old_string)
        if n == 0:
            raise ToolError("old_string not found. Re-read the file and copy the exact text (including indentation).")
        if n > 1 and not replace_all:
            raise ToolError(f"old_string appears {n} times; add surrounding context or set replace_all=true")
        p.write_text(text.replace(old_string, new_string) if replace_all else text.replace(old_string, new_string, 1),
                     encoding="utf-8", newline="")
        return f"edited {sb.rel(p)}: {n if replace_all else 1} replacement(s)"

    return reg
