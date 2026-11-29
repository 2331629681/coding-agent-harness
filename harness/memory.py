"""阶段 8：记忆。

- 会话持久化：每步把完整消息快照写进 .harness/sessions/<id>.json（压缩会改写历史，所以存快照而非增量），
  --resume <id> 时加载历史继续对话。写临时文件再 rename，避免进程中途被杀留下半个文件。
- 项目级长期记忆：工作区根目录的 HARNESS.md（类似 CLAUDE.md），启动时注入 system prompt；
  模型可用 remember 工具追加"以后还用得上"的事实（构建命令、约定、坑），人也可以直接编辑。
"""
from __future__ import annotations

import json
import os
import time
import uuid
from datetime import date
from pathlib import Path
from typing import Annotated

from pydantic import Field

from harness.tools import TIER_KEEP, ToolError, ToolRegistry


class SessionStore:
    def __init__(self, root: str | Path):
        self.dir = Path(root) / ".harness" / "sessions"

    def new_id(self) -> str:
        return time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]

    def save(self, session_id: str, messages: list[dict]) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        path = self.dir / f"{session_id}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"id": session_id, "saved_at": time.time(), "messages": messages},
                                  ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)

    def load(self, session_id: str) -> list[dict]:
        path = self.dir / f"{session_id}.json"
        if not path.exists():
            raise FileNotFoundError(f"no session {session_id} in {self.dir}")
        return json.loads(path.read_text(encoding="utf-8"))["messages"]

    def list(self) -> list[str]:
        return sorted(p.stem for p in self.dir.glob("*.json")) if self.dir.exists() else []


class ProjectMemory:
    FILE = "HARNESS.md"
    MAX_CHARS = 6000  # 记忆文件过长时只注入尾部（最新的），防止记忆本身吃掉上下文

    def __init__(self, root: str | Path):
        self.path = Path(root) / self.FILE

    def text(self) -> str:
        return self.path.read_text(encoding="utf-8") if self.path.exists() else ""

    def system_section(self) -> str:
        t = self.text().strip()
        if not t:
            return ""
        if len(t) > self.MAX_CHARS:
            t = "...(older notes omitted)\n" + t[-self.MAX_CHARS:]
        return f"\n\nProject memory ({self.FILE}, notes from earlier sessions):\n{t}"

    def remember(self, note: str) -> str:
        note = " ".join(note.split())
        if not note:
            raise ToolError("empty note")
        if note in self.text():
            return "already remembered"
        existing = self.text()
        header = "" if "## Learned" in existing else ("\n" if existing else "# Project memory\n") + "\n## Learned\n"
        with self.path.open("a", encoding="utf-8", newline="") as f:
            f.write(f"{header}- {note} ({date.today().isoformat()})\n")
        return f"saved to {self.FILE}"

    def register_tools(self, reg: ToolRegistry) -> None:
        @reg.tool(tier=TIER_KEEP)
        def remember(note: Annotated[str, Field(description="one durable fact worth knowing in future sessions")]) -> str:
            """Save a durable project fact (build/test command, convention, pitfall) to project memory. Not for task progress."""
            return self.remember(note)
