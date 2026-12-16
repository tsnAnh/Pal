"""Test-only: the ordinary daemon with a fake MCP server in its own registry (no MCP SDK, no network).

``probe-mcp`` answers every tool with the call and the pid of the process holding the registry, so a
test sees that a plugin's ``ctx.call_mcp`` reached THIS gateway's MCP registry.
"""
from tools.mcp.models import get_runtime_store as _get_mcp_runtime_store
_mcp_store = _get_mcp_runtime_store()
import asyncio
import json
import os
import runpy
from types import SimpleNamespace

from tools.mcp.runtime import _ensure_mcp_loop
from tools.mcp_tool_rpc_gate import InFlightCalls, RpcGate


class _Session:
    async def call_tool(self, name, arguments=None, **_sdk_kwargs):
        text = json.dumps({'tool': name, 'arguments': arguments, 'registry_pid': os.getpid()})
        return SimpleNamespace(is_error=False, content=[SimpleNamespace(type='text', text=text)],
                               structured_content=None, meta=None)


class _Server:
    def __init__(self):
        self.session = _Session()
        self._rpc_lock = RpcGate()
        self._inflight_calls = InFlightCalls()


_ensure_mcp_loop()
_mcp_store.servers['probe-mcp'] = _Server()
runpy.run_module('gateway.run', run_name='__main__')
