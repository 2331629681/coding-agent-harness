"""阶段 7：最小 MCP 客户端（stdio 传输，手写 JSON-RPC 2.0）。

协议流程：spawn server 进程 -> initialize -> notifications/initialized -> tools/list -> tools/call
- 消息以换行分隔的 JSON 在 stdin/stdout 上传输；stderr 是 server 日志，单独收集
- 后台线程读 stdout，按 id 把响应派发给等待中的请求（支持多线程并发调用）；没有 id 的是通知，记下来忽略
- 每个请求有超时；server 进程退出时唤醒所有等待者，避免永久阻塞
- MCP 工具注册成 mcp__<server>__<tool>，schema 直接用 server 给的 inputSchema
"""
from __future__ import annotations

import json
import shutil
import subprocess
import threading
from typing import Any

from harness.tools import TIER_NORMAL, ToolError, ToolRegistry, ToolSpec

PROTOCOL_VERSION = "2025-06-18"


class McpError(Exception):
    pass


class McpClient:
    def __init__(self, name: str, command: str, args: list[str] | None = None, env: dict | None = None,
                 cwd: str | None = None, timeout: float = 60):
        self.name, self.timeout = name, timeout
        exe = shutil.which(command) or command  # Windows 上 npx 实际是 npx.cmd
        self.proc = subprocess.Popen([exe, *(args or [])], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, env=env, cwd=cwd)
        self._next_id = 0
        self._pending: dict[int, dict] = {}  # id -> {"event", "response"}
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self.notifications: list[dict] = []
        self.stderr_lines: list[str] = []
        self.server_info: dict = {}
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()

    # ---- 传输层 ---------------------------------------------------------------
    def _read_stdout(self):
        for raw in self.proc.stdout:
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue  # 非 JSON 行（有的 server 会往 stdout 打日志），跳过
            if "id" in msg and ("result" in msg or "error" in msg):
                with self._lock:
                    slot = self._pending.get(msg["id"])
                if slot:
                    slot["response"] = msg
                    slot["event"].set()
            else:
                self.notifications.append(msg)
        with self._lock:  # 进程结束：唤醒所有等待者
            for slot in self._pending.values():
                slot["event"].set()

    def _read_stderr(self):
        for raw in self.proc.stderr:
            self.stderr_lines.append(raw.decode("utf-8", "replace").rstrip())
            del self.stderr_lines[:-200]

    def _send(self, msg: dict) -> None:
        data = (json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8")
        with self._write_lock:
            self.proc.stdin.write(data)
            self.proc.stdin.flush()

    def request(self, method: str, params: dict | None = None, timeout: float | None = None) -> Any:
        with self._lock:
            self._next_id += 1
            rid = self._next_id
            slot = {"event": threading.Event(), "response": None}
            self._pending[rid] = slot
        try:
            self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}})
            if not slot["event"].wait(timeout or self.timeout):
                raise McpError(f"{self.name}: {method} timed out")
            resp = slot["response"]
            if resp is None:
                raise McpError(f"{self.name}: server exited. stderr: {' | '.join(self.stderr_lines[-5:])}")
            if "error" in resp:
                e = resp["error"]
                raise McpError(f"{self.name}: {method} failed [{e.get('code')}]: {e.get('message')}")
            return resp["result"]
        finally:
            with self._lock:
                self._pending.pop(rid, None)

    def notify(self, method: str, params: dict | None = None) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": params or {}})

    # ---- MCP 方法 -------------------------------------------------------------
    def initialize(self) -> dict:
        res = self.request("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                                          "clientInfo": {"name": "mini-harness", "version": "0.1"}})
        self.server_info = res
        self.notify("notifications/initialized")
        return res

    def list_tools(self) -> list[dict]:
        tools, cursor = [], None
        while True:
            res = self.request("tools/list", {"cursor": cursor} if cursor else {})
            tools += res.get("tools", [])
            cursor = res.get("nextCursor")
            if not cursor:
                return tools

    def call_tool(self, name: str, arguments: dict) -> str:
        res = self.request("tools/call", {"name": name, "arguments": arguments})
        parts = []
        for c in res.get("content", []):
            if c.get("type") == "text":
                parts.append(c["text"])
            else:
                parts.append(f"[{c.get('type')} content omitted]")
        text = "\n".join(parts) or json.dumps(res.get("structuredContent", {}), ensure_ascii=False)
        if res.get("isError"):
            raise ToolError(text)  # 工具级错误：回传给模型自我修正
        return text

    def close(self) -> None:
        if self.proc.poll() is None:
            try:
                self.proc.stdin.close()
                self.proc.wait(timeout=5)
            except Exception:
                self.proc.kill()


READONLY_HINTS = ("read", "list", "search", "get", "directory_tree", "info")


def register_mcp_tools(reg: ToolRegistry, client: McpClient, allow: list[str] | None = None) -> list[str]:
    names = []
    for t in client.list_tools():
        if allow and t["name"] not in allow:
            continue
        full = f"mcp__{client.name}__{t['name']}"
        ann = t.get("annotations") or {}
        readonly = ann.get("readOnlyHint", any(h in t["name"] for h in READONLY_HINTS))

        def fn(_tool=t["name"], **kwargs):
            try:
                return client.call_tool(_tool, kwargs)
            except McpError as e:
                raise ToolError(str(e))
        reg.register(ToolSpec(full, (t.get("description") or full)[:1000], None, fn, readonly=bool(readonly),
                              tier=TIER_NORMAL, json_schema=t.get("inputSchema") or {"type": "object", "properties": {}}))
        names.append(full)
    return names
