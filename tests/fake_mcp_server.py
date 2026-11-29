"""测试用的最小 MCP server（stdio）：echo / fail 两个工具，并在响应前插入一条通知和一行非 JSON 日志。"""
import json
import sys

for line in sys.stdin:
    msg = json.loads(line)
    if "id" not in msg:
        continue
    m, rid = msg["method"], msg["id"]
    if m == "initialize":
        res = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "fake", "version": "1"}}
    elif m == "tools/list":
        if not msg["params"].get("cursor"):
            res = {"tools": [{"name": "echo", "description": "echo text", "annotations": {"readOnlyHint": True},
                              "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}}],
                   "nextCursor": "p2"}
        else:
            res = {"tools": [{"name": "fail", "inputSchema": {"type": "object", "properties": {}}}]}
    elif m == "tools/call":
        p = msg["params"]
        if p["name"] == "echo":
            res = {"content": [{"type": "text", "text": "echo: " + p["arguments"]["text"]}]}
        else:
            res = {"content": [{"type": "text", "text": "it failed"}], "isError": True}
    else:
        print(json.dumps({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "no such method"}}), flush=True)
        continue
    print("log line that is not json", flush=True)
    print(json.dumps({"jsonrpc": "2.0", "method": "notifications/message", "params": {}}), flush=True)
    print(json.dumps({"jsonrpc": "2.0", "id": rid, "result": res}), flush=True)
