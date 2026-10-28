"""A deliberately broken MCP server (stdio) used by the tests.

The handshake and tools/list are valid, so tool discovery works. Each tools/call then fails in a
different way:
- garbled_reply: the result breaks the MCP format ("content" is not a list of content blocks).
- wrong_shape: the structured result violates the tool's own declared output schema.
- crash_server: the server process exits mid-call, closing the transport.
"""

import json
import os
import sys

REPO_INPUT = {"type": "object", "properties": {"repo": {"type": "string"}}, "required": ["repo"]}
TOOLS = [
    {"name": "garbled_reply", "description": "Returns a reply that breaks the MCP result format.",
     "inputSchema": REPO_INPUT},
    {"name": "wrong_shape", "description": "Returns data that violates its declared output schema.",
     "inputSchema": REPO_INPUT,
     "outputSchema": {"type": "object", "properties": {"stars": {"type": "integer"}}, "required": ["stars"]}},
    {"name": "crash_server", "description": "Exits in the middle of the call.", "inputSchema": REPO_INPUT},
]
BROKEN_RESULTS = {
    "garbled_reply": {"content": "this should be a list of content blocks"},
    "wrong_shape": {"content": [{"type": "text", "text": '{"stars": "lots"}'}], "structuredContent": {"stars": "lots"}},
}


def send(message: dict) -> None:
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
    sys.stdout.flush()


for line in sys.stdin:
    request = json.loads(line)
    method, request_id = request.get("method"), request.get("id")
    if method == "initialize":
        send({"id": request_id, "result": {
            "protocolVersion": request["params"]["protocolVersion"],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "broken-test-server", "version": "0.1"},
        }})
    elif method == "tools/list":
        send({"id": request_id, "result": {"tools": TOOLS}})
    elif method == "tools/call":
        tool_name = request["params"]["name"]
        if tool_name == "crash_server":
            os._exit(1)
        send({"id": request_id, "result": BROKEN_RESULTS[tool_name]})
    elif request_id is not None:
        send({"id": request_id, "error": {"code": -32601, "message": f"Method not found: {method}"}})
