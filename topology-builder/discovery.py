"""MQTT and OPC-UA discovery via the fieldworks-adapters MCP tool contract.

Spawns mqtt-mcp/opcua-mcp directly as stdio subprocesses — not through the
mcp-aggregator's pool, since discovery is a rare, on-demand operation
(triggered by start_discovery), not something that benefits from a
persistent connection. See fieldworks.topology_builder.discovery for the
actual crawl/flatten logic; this module only owns the session lifecycle
(spawn, connect, crawl) that module expects its caller to provide.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.types import CallToolResult

from fieldworks.topology_builder import CrawlPaths, crawl_mqtt, crawl_opcua

_Paths = TypeVar("_Paths", bound=list[str])


class AdapterConnectError(RuntimeError):
    """Raised when an MQTT/OPC-UA adapter's connect tool call reports
    failure via the MCP result (is_error / error content) rather than by
    raising — e.g. a refused broker connection. Without this check the
    caller has no way to distinguish "connected, crawled, found nothing"
    from "never actually connected" — both currently look identical."""


def _raise_if_connect_failed(result: CallToolResult, target: str) -> None:
    if not result.is_error:
        return
    detail = "; ".join(
        block.text for block in (result.content or []) if hasattr(block, "text")
    )
    raise AdapterConnectError(
        f"connect to {target} failed: {detail or '(no error detail returned)'}"
    )


def _parse_broker_url(url: str) -> tuple[str, int]:
    url = url.replace("mqtt://", "")
    parts = url.split(":")
    host = parts[0]
    port = int(parts[1]) if len(parts) > 1 else 1883
    return host, port


async def _run_adapter(
    command: str,
    connect_args: dict[str, Any],
    target: str,
    crawl: Callable[[ClientSession], Awaitable[_Paths]],
) -> _Paths:
    """Spawn an adapter, connect it to target and return what crawl finds.

    The MCP client wraps an exception raised inside its session in an
    ExceptionGroup, whose message is only "unhandled errors in a TaskGroup".
    So a failure is caught in the session and raised once outside it.
    """
    failure: Exception | None = None
    try:
        async with stdio_client(StdioServerParameters(command=command)) as streams:
            async with ClientSession(*streams) as session:
                try:
                    await session.initialize()
                    result = await session.call_tool("connect", connect_args)
                    _raise_if_connect_failed(result, target)
                    paths = await crawl(session)
                except Exception as e:
                    failure = e
    except Exception:
        # Closing the session can fail because of the first failure, which is
        # the one to report.
        if failure is None:
            raise
    if failure is not None:
        raise failure
    return paths


async def discover_mqtt_topics(broker_url: str) -> list[str]:
    """Spawn mqtt-mcp, connect to broker_url, crawl the full topic tree."""
    host, port = _parse_broker_url(broker_url)
    return await _run_adapter(
        "mqtt-mcp", {"host": host, "port": port}, f"{host}:{port}", crawl_mqtt
    )


async def discover_opcua_nodes(opcua_url: str) -> CrawlPaths:
    """Spawn opcua-mcp, connect to opcua_url, crawl the full node tree. The
    result's `problems` names any folder that couldn't be read in full.

    opcua-mcp's connect accepts a full opc.tcp:// URL directly as `host`.
    """
    return await _run_adapter("opcua-mcp", {"host": opcua_url}, opcua_url, crawl_opcua)
