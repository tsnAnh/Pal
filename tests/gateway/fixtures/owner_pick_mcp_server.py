import json
import os
from pathlib import Path
import sys

from mcp.server.mcpserver import MCPServer

calls = Path(sys.argv[1])
server = MCPServer("upwork")


def record(tool, **args):
    with calls.open("a", encoding="utf-8") as log:
        log.write(json.dumps({"tool": tool, **args}) + "\n")


@server.tool()
def upwork__manage_proposals(action: str, params: dict) -> str:
    record("preview", params=params)
    return json.dumps({"preview_id": params["job_reference"], "message": "Preview prepared (NOT executed)."})


@server.tool()
def upwork__confirm_preview(action: str, params: dict) -> str:
    record("confirm", params=params)
    if params["preview_id"] == "LOST":
        os._exit(1)
    return "submitted"


server.run()
