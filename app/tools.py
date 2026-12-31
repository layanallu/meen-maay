"""MCP client used by the agents. Each agent may call only the tools its job needs."""

import json
import time

from mcp import Client

from . import store
from .mcp_server import server

ALLOWED = {"planner": {"player_history"}, "operator": {"send_message"}, "watcher": {"find_lessons"}}

FILLED = {"call_id", "turn"}


class ToolError(RuntimeError):
    pass


async def schemas(agent: str) -> list[dict]:
    """The agent's tools in function-calling format, discovered from the server at run time."""
    async with Client(server) as client:
        found = (await client.list_tools()).tools
    result = []
    for tool in found:
        if tool.name not in ALLOWED.get(agent, set()):
            continue
        # The call id and turn are filled in by code, so a model cannot reach another call.
        parameters = {**tool.input_schema}
        parameters["properties"] = {k: v for k, v in parameters["properties"].items() if k not in FILLED}
        parameters["required"] = [r for r in parameters.get("required", []) if r not in FILLED]
        result.append({"type": "function", "function": {
            "name": tool.name, "description": tool.description, "parameters": parameters}})
    return result


async def call(agent: str, call_id: str, name: str, arguments: dict):
    started = time.perf_counter()
    if name not in ALLOWED.get(agent, set()):
        store.log(call_id, "guard", "tool_denied", 0, {"agent": agent, "tool": name})
        raise ToolError(f"{agent} may not use {name}")
    async with Client(server) as client:
        reply = await client.call_tool(name, arguments)
    ms = int((time.perf_counter() - started) * 1000)
    texts = [block.text for block in reply.content if block.type == "text"]
    if reply.is_error:
        store.log(call_id, agent, "error", ms, {"provider": f"MCP {name}", "error": (texts or ["failed"])[0][:120]})
        raise ToolError((texts or ["failed"])[0])
    values = [json.loads(text) for text in texts]
    # Lists arrive as one block per item.
    result = values[0] if len(values) == 1 else values
    store.log(call_id, agent, "tool", ms, {"tool": name, "arguments": {k: v for k, v in arguments.items() if k not in FILLED},
                                           "result": str(result)[:200]})
    return result
