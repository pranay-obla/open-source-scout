"""Shared fixtures: MCP server manifests written to temp files."""

import json
import sys
from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).resolve().parent


@pytest.fixture
def write_config(tmp_path):
    """Write an MCP server manifest (same format as mcp_config.json) and return its path."""

    def write(servers: dict) -> Path:
        path = tmp_path / "mcp_config.json"
        path.write_text(json.dumps(servers))
        return path

    return write


@pytest.fixture
def broken_server():
    """Manifest entry for tests/broken_mcp_server.py."""
    return {
        "connection": {"transport": "stdio", "command": sys.executable,
                       "args": [str(TESTS_DIR / "broken_mcp_server.py")]},
        "tools": ["garbled_reply", "wrong_shape", "crash_server"],
    }
