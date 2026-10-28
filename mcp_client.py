"""Connects to the MCP servers in mcp_config.json and loads their tools.

Run `python mcp_client.py` to check which servers are reachable and which tools they expose.
"""

import asyncio
import json
import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.tools import BaseTool
from langchain_mcp_adapters.client import MultiServerMCPClient

logger = logging.getLogger(__name__)

PROJECT_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = Path(os.environ.get("MCP_SERVERS_CONFIG", PROJECT_DIR / "mcp_config.json"))


def describe_error(error: BaseException) -> str:
    """Return the innermost error as one line, unwrapping the exception groups that MCP transports raise."""
    while isinstance(error, BaseExceptionGroup) and error.exceptions:
        error = error.exceptions[0]
    return f"{type(error).__name__}: {error}"


def workspace_dir() -> str:
    """The only folder the filesystem server may touch: $WORKSPACE_DIR, or ./workspace by default."""
    return os.environ.setdefault("WORKSPACE_DIR", str(PROJECT_DIR / "workspace"))


def load_server_config(path: Path) -> dict:
    """Read the server manifest and fill ${VAR} placeholders from the environment.

    Servers whose placeholders cannot be filled (a missing API key, for example) are
    dropped with an error in the log instead of being contacted with a broken config.
    """
    workspace_dir()
    config = json.loads(os.path.expandvars(path.read_text()))
    usable = {}
    for name, server in config.items():
        if "${" in json.dumps(server["connection"]):
            logger.error("Skipping MCP server %r: an environment variable in its config is not set", name)
        else:
            usable[name] = server
    return usable


async def load_mcp_tools(config_path: Path = DEFAULT_CONFIG_PATH) -> tuple[list[BaseTool], dict[str, list[str]]]:
    """Discover each server's tools (MCP tools/list) and keep only the ones allowed in the config.

    Returns the tools for the agent and a {server: [tool names]} summary. A server that
    cannot be reached is skipped, so the agent still starts with the others.
    """
    config = load_server_config(config_path)
    # Adapted from https://github.com/langchain-ai/langchain-mcp-adapters — MultiServerMCPClient + get_tools usage
    client = MultiServerMCPClient({name: server["connection"] for name, server in config.items()})

    tools: list[BaseTool] = []
    summary: dict[str, list[str]] = {}
    for name, server in config.items():
        try:
            offered = await client.get_tools(server_name=name)
        except Exception as error:
            logger.error("Skipping MCP server %r: tool discovery failed (%s)", name, describe_error(error))
            continue
        allowed = set(server["tools"])
        kept = [tool for tool in offered if tool.name in allowed]
        missing = allowed - {tool.name for tool in kept}
        if missing:
            logger.warning("MCP server %r does not offer %s", name, sorted(missing))
        logger.info("MCP server %r: offers %d tools, using %d", name, len(offered), len(kept))
        tools.extend(kept)
        summary[name] = [tool.name for tool in kept]
    return tools, summary


if __name__ == "__main__":
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    _, discovered = asyncio.run(load_mcp_tools())
    for server_name, tool_names in discovered.items():
        print(f"{server_name}: {', '.join(tool_names)}")
