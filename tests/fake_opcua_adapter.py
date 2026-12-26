"""Stands in for mqtt-mcp and opcua-mcp in test_topology_builder_discovery.py,
so discovery runs through a real MCP session without the Rust adapters.

    python fake_opcua_adapter.py <mode>

refused   connect reports an error, as the real adapters do
lost      connect works, then every read reports an error
partial   one folder of 27 reads, the rest are refused
complete  every folder reads
exits     the process ends before the session starts
"""

import json
import sys

from mcp.server import MCPServer
from mcp.types import CallToolResult, TextContent

MODE = sys.argv[1]
ROOT = "ns=0;i=85"
DENIED = 26

if MODE == "exits":
    sys.exit(3)

mcp = MCPServer("fake-adapter")


def _error(code: str, message: str) -> CallToolResult:
    payload = {"error": {"code": code, "message": message}}
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(payload))],
        structured_content=payload,
        is_error=True,
    )


def _ok(payload: dict) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(payload))],
        structured_content=payload,
    )


def _node(node_id: str, name: str, node_class: str) -> dict:
    return {"node_id": node_id, "display_name": name, "node_class": node_class}


@mcp.tool()
def connect(host: str, port: int | None = None) -> CallToolResult:
    if MODE == "refused":
        return _error("CONNECTION_ERROR", "Connection refused (os error 61)")
    return _ok({"connected": True})


@mcp.tool()
def browse(node_id: str, offset: int | None = None) -> CallToolResult:
    if MODE == "lost":
        return _error("CONNECTION_ERROR", "the server closed the connection")
    if node_id == ROOT:
        entries = [_node("ns=2;s=Pump01", "Pump01", "Object")]
        if MODE == "partial":
            entries += [
                _node(f"ns=2;s=Locked{i:02}", f"Locked{i:02}", "Object")
                for i in range(DENIED)
            ]
        return _ok({"entries": entries, "truncated": False})
    if node_id.startswith("ns=2;s=Locked"):
        return _error("READ_ERROR", "BadUserAccessDenied")
    if node_id == "ns=2;s=Pump01":
        entries = [_node("ns=2;s=Pump01.Flow", "Flow", "Variable")]
        return _ok({"entries": entries, "truncated": False})
    return _ok({"entries": [], "truncated": False})


@mcp.tool()
def get_topic_tree(topic_prefix: str | None = None) -> CallToolResult:
    if MODE == "lost":
        return _error("CONNECTION_ERROR", "the broker closed the connection")
    leaf = {"tag_id": "Plant/WTP/Pump/RawWater_01/Running"}
    return _ok({"Plant": {"WTP": {"Pump": {"RawWater_01": {"Running": leaf}}}}})


mcp.run()
