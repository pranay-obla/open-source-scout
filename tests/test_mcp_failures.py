"""Three MCP failure modes, each triggered against a real MCP server process."""

import asyncio
import shutil

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver

from agent import build_graph
from helpers import ScriptedModel, run_turn, tool_call, tool_results
from mcp_client import load_mcp_tools


# --- 1. Connection / transport failures ---------------------------------------------------------

def test_unreachable_servers_are_skipped_at_startup(write_config, broken_server):
    config = write_config({
        "working": broken_server,
        "dead_http": {"connection": {"transport": "http", "url": "http://127.0.0.1:9/mcp", "timeout": 2},
                      "tools": ["anything"]},
        "dead_stdio": {"connection": {"transport": "stdio", "command": "no-such-mcp-server", "args": []},
                       "tools": ["anything"]},
        "missing_key": {"connection": {"transport": "http", "url": "https://example.com/mcp",
                                       "headers": {"Authorization": "Bearer ${NO_SUCH_TEST_KEY}"}},
                        "tools": ["anything"]},
    })

    _, summary = asyncio.run(load_mcp_tools(config))

    assert summary == {"working": ["garbled_reply", "wrong_shape", "crash_server"]}


def test_transport_closing_mid_call_is_reported_not_raised(write_config, broken_server):
    tools, _ = asyncio.run(load_mcp_tools(write_config({"broken": broken_server})))
    model = ScriptedModel(tool_call("crash_server", {"repo": "a/b"}), AIMessage("That server went away."))

    messages = run_turn(build_graph(model, tools, MemorySaver()), "Check a/b")

    [result] = tool_results(messages)
    assert result.status == "error"
    assert "The tool failed" in result.text
    assert messages[-1].text == "That server went away."


# --- 2. Tool execution errors -------------------------------------------------------------------

@pytest.mark.skipif(shutil.which("mcp-server-filesystem") is None, reason="filesystem MCP server not installed")
def test_tool_execution_error_from_real_filesystem_server(write_config, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    config = write_config({"filesystem": {
        "connection": {"transport": "stdio", "command": "mcp-server-filesystem", "args": [str(workspace)]},
        "tools": ["read_text_file"],
    }})
    tools, _ = asyncio.run(load_mcp_tools(config))
    model = ScriptedModel(
        tool_call("read_text_file", {"path": str(workspace / "missing.txt")}),
        AIMessage("That file does not exist."),
    )

    messages = run_turn(build_graph(model, tools, MemorySaver()), "Read missing.txt")

    [result] = tool_results(messages)
    assert result.status == "error"
    assert "ENOENT" in result.text or "no such file" in result.text.lower()
    assert messages[-1].text == "That file does not exist."


# --- 3. Malformed or invalid responses ----------------------------------------------------------

@pytest.mark.parametrize("tool_name", ["garbled_reply", "wrong_shape"])
def test_malformed_replies_are_reported_not_raised(write_config, broken_server, tool_name):
    tools, _ = asyncio.run(load_mcp_tools(write_config({"broken": broken_server})))
    model = ScriptedModel(tool_call(tool_name, {"repo": "a/b"}), AIMessage("That tool sent back bad data."))

    messages = run_turn(build_graph(model, tools, MemorySaver()), "Check a/b")

    [result] = tool_results(messages)
    assert result.status == "error"
    assert "The tool failed" in result.text
    assert messages[-1].text == "That tool sent back bad data."
