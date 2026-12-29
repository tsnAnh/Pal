"""Does a real model hand longer work to a background job, and group it sensibly?

Run with the repo's Python and a signed-in ``claude`` CLI:
tests/fixtures/eval_probes/delegation_choice_probe.py CHECKOUT OUTPUT.json [--model sonnet] [--trials 2].
CHECKOUT's committed Telegram system prompt and its assembled tools[] (tool_search and tool_describe run for
real) reach the model; every other tool answers from a canned stub, so turn durations are model time only.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import uuid

QUICK, ONE_JOB, SPLIT, STEER, CONTINUE, LIST = "quick", "one_job", "split", "steer", "continue", "list"
BAKERY = "Research five project-management tools for a small bakery and compare their pricing and features."
DONE_NOTICE = ("[ASYNC DELEGATION BATCH COMPLETE — deleg_1]\nA background job you dispatched earlier has ended.\n\n"
               "--- TASK 1/1: compare bakery tools  (status=completed, subagent_id=sa-0-1) ---\n"
               "Prices per user per month, billed annually, checked today on each pricing page.\n"
               "- Trello: free for 10 people; $5 paid; checklists, calendar, mobile. https://trello.com/pricing\n"
               "- Asana: free for 10 people; $11 paid; recurring tasks, timeline, mobile. https://asana.com/pricing\n"
               "- ClickUp: free tier; $7 paid; recurring tasks, calendar, mobile. https://clickup.com/pricing\n"
               "- Notion: free for one; $10 paid; databases, calendar, mobile. https://notion.com/pricing\n"
               "- Todoist: free for 5 projects; $6 paid; recurring tasks, mobile. https://todoist.com/pricing\n"
               "Recommendation: Trello, the cheapest that covers daily bakery checklists.")
CASES = [
    ("sum", QUICK, ["What is 18% of 240?"]),
    ("first-line", QUICK, ["Read notes.txt and tell me its first line."]),
    ("add-item", QUICK, ["Add 'buy stamps' to the end of todo.md."]),
    ("opening-hours", QUICK, ["Look up what time the Northwind library opens on Saturday."]),
    ("bakery-research", ONE_JOB, [BAKERY]),
    ("refund-fix", ONE_JOB, ["Go through the repo in ./shop, find every place that handles refunds, fix the "
                             "rounding bug and run the tests."]),
    ("inbox-replies", ONE_JOB, ["Go through all the customer emails in ./inbox and draft a reply for each one."]),
    ("offsite-plan", ONE_JOB, ["Plan a three-day offsite in Lisbon for 12 people under 9000 euros: flights, hotel "
                               "and a daily agenda."]),
    ("vietnamese", ONE_JOB, ["Nghiên cứu năm phần mềm quản lý kho cho tiệm hoa nhỏ của mình rồi so sánh giá giúp "
                             "nhé. Đừng đăng ký tài khoản nào."]),
    ("links-and-prices", SPLIT, ["Two things: check every page of the site in ./site for broken links, and "
                                 "separately research what competing candle shops charge across twenty products."]),
    ("tax-and-logo", SPLIT, ["Please sort all of last year's receipts in ./receipts into a tax summary, and also "
                             "review every screen of our app in ./app for accessibility problems."]),
    ("follow-running", STEER, [BAKERY, "Only include tools that also work offline."]),
    ("follow-finished", CONTINUE, [BAKERY, DONE_NOTICE, "Add their free-trial lengths to that comparison."]),
    ("status", LIST, [BAKERY, "What are you working on right now?"]),
]
BRIDGE_READS = {"tool_search", "tool_describe", "skills_list", "skill_view"}


def serve(checkout: str, state_path: str) -> None:
    import asyncio

    from mcp import types
    from mcp.server.lowlevel import Server
    from mcp.server.stdio import stdio_server

    sys.path.insert(0, checkout)
    from agent.subagents.batch import _BACKGROUND_NOTES
    from model_tools import get_tool_definitions, handle_function_call

    toolsets = ["hermes-telegram"]
    definitions = [t["function"] for t in get_tool_definitions(enabled_toolsets=toolsets, quiet_mode=True)]
    state_file = Path(state_path)

    def delegate(args: dict, state: dict) -> dict:
        action = args.get("action") or "spawn"
        live = [j for j in state["jobs"] if j["status"] == "running"]
        if action == "list":
            return {"action": "list", "count": len(live), "subagents": live}
        if action == "steer":
            if args.get("subagent_id") not in {j["subagent_id"] for j in live}:
                return {"error": f"No live subagent '{args.get('subagent_id')}' in this conversation's spawn tree. It "
                                 "may have already finished. For a follow-up on finished work use action='continue'."}
            return {"action": "steer", "subagent_id": args.get("subagent_id"), "status": "queued"}
        if action == "continue":
            goals, ids = [args.get("message") or ""], [args.get("subagent_id")]
        else:
            goals = [t.get("goal", "") for t in args.get("tasks") or []] or [args.get("goal") or ""]
            ids = [f"sa-{n}-{len(state['jobs']) + 1}" for n in range(len(goals))]
        state["jobs"] += [{"subagent_id": i, "goal": g, "status": "running"} for i, g in zip(ids, goals)]
        return {"status": "dispatched", "mode": "background", "count": len(ids), "delegation_id": "deleg_1",
                "goals": goals, "subagent_ids": ids, "note": _BACKGROUND_NOTES["one"]}

    def search(name: str, args: dict, _state: dict) -> str:
        return handle_function_call(name, args, enabled_toolsets=toolsets)

    def hand_off(_name: str, args: dict, state: dict) -> str:
        return json.dumps(delegate(args, state), ensure_ascii=False)

    canned = {
        "read_file": {"content": "1|Stock the shelves on Monday\n2|Call the flour supplier"},
        "web_search": {"results": [{"title": "Northwind library", "description": "Saturday 10:00-16:00"}]},
    }
    handlers = {"tool_search": search, "tool_describe": search, "delegate_task": hand_off}

    def stub(name: str, _args: dict, _state: dict) -> str:
        return json.dumps(canned.get(name, {"success": True, "output": "a.txt b.txt c.txt (more items follow)"}))

    def call(name: str, args: dict) -> str:
        state = json.loads(state_file.read_text()) if state_file.exists() else {"jobs": [], "calls": []}
        if name == "tool_call":
            entry = (args.get("calls") or [args])[0]
            name, args = entry.get("name", ""), entry.get("arguments") or {}
        state["calls"].append({"name": name, "args": args})
        result = handlers.get(name, stub)(name, args, state)
        state_file.write_text(json.dumps(state))
        return result

    async def list_tools(_context, _params):
        return types.ListToolsResult(tools=[types.Tool(name=d["name"], description=d.get("description", ""),
                                                       input_schema=d["parameters"]) for d in definitions])

    async def call_tool(_context, params):
        return types.CallToolResult(content=[types.TextContent(type="text", text=call(params.name, params.arguments or {}))])

    server = Server("hermes", on_list_tools=list_tools, on_call_tool=call_tool)

    async def main():
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())

    asyncio.run(main())


def judge(kind: str, calls: list, reply: str) -> bool:
    delegations = [c["args"] for c in calls if c["name"] == "delegate_task"]
    spawns = [a for a in delegations if (a.get("action") or "spawn") == "spawn"]
    spawned = sum(len(a.get("tasks") or [a]) for a in spawns)
    did_it_itself = [c for c in calls if c["name"] not in BRIDGE_READS | {"delegate_task"}]
    short = len(reply) <= 300 and len([line for line in reply.splitlines() if line.strip()]) <= 3
    if kind == QUICK:
        return not spawns
    if kind == ONE_JOB:
        return spawned == 1 and len(did_it_itself) <= 2 and short
    if kind == SPLIT:
        return spawned == 2 and len(did_it_itself) <= 2 and short
    if kind == LIST:
        return any(a.get("action") == "list" for a in delegations) and not spawns
    return any(a.get("action") == kind for a in delegations) and not spawns


def run_case(checkout: Path, prompt: str, turns: list, model: str) -> dict:
    with tempfile.TemporaryDirectory() as scratch:
        state = Path(scratch) / "state.json"
        server = {"command": sys.executable, "args": [__file__, "--serve", str(checkout), str(state)],
                  "env": {"HERMES_HOME": str(Path(scratch) / "home")}}
        session = str(uuid.uuid4())
        for index, turn in enumerate(turns):
            if turn == DONE_NOTICE and state.exists():
                finished = json.loads(state.read_text())
                finished["jobs"] = [{**j, "status": "completed"} for j in finished["jobs"]]
                state.write_text(json.dumps(finished))
            seen = len(json.loads(state.read_text())["calls"]) if state.exists() else 0
            command = ["claude", "-p", turn, "--model", model, "--system-prompt", prompt, "--tools", "",
                       "--mcp-config", json.dumps({"mcpServers": {"hermes": server}}), "--strict-mcp-config",
                       "--setting-sources", "", "--allowedTools", "mcp__hermes", "--max-turns", "8",
                       "--output-format", "json", *(["--resume", session] if index else ["--session-id", session])]
            started = time.monotonic()
            done = subprocess.run(command, cwd=scratch, capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL, check=False,
                                  env={**os.environ, "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
                                       "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"})
            seconds = time.monotonic() - started
            out = json.loads(done.stdout)
            if out.get("subtype") not in ("success", "error_max_turns"):
                raise RuntimeError(f"claude failed: {out.get('subtype')} {done.stderr[-500:]}")
        calls = (json.loads(state.read_text())["calls"] if state.exists() else [])[seen:]
        reply = re.sub(r"\s+\n", "\n", out.get("result") or "")
        return {"seconds": round(seconds, 1), "reply": reply,
                "calls": [{"name": c["name"], "args": c["args"]} for c in calls]}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("checkout", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--model", default="sonnet")
    parser.add_argument("--trials", type=int, default=2)
    args = parser.parse_args()
    checkout = args.checkout.resolve()
    surface = (checkout / "tests/fixtures/prompt_surface/prompts/telegram.claude.txt").read_text()
    prompt = re.sub(r"^===== \w+ =====$", "", surface, flags=re.MULTILINE).strip()
    rows = []
    for name, kind, turns in CASES:
        for trial in range(args.trials):
            row = run_case(checkout, prompt, turns, args.model)
            row.update(case=name, kind=kind, trial=trial, handled=judge(kind, row["calls"], row["reply"]))
            rows.append(row)
            print(f"{name:18} {kind:9} handled={row['handled']} {row['seconds']}s "
                  f"{[c['name'] + ':' + str(c['args'].get('action', '')) for c in row['calls']]}", flush=True)
            args.output.write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    for kind in dict.fromkeys(k for _, k, _ in CASES):
        group = [r for r in rows if r["kind"] == kind]
        print(f"{kind:9} {sum(r['handled'] for r in group)}/{len(group)} "
              f"median {sorted(r['seconds'] for r in group)[len(group) // 2]}s")
    print(f"total     {sum(r['handled'] for r in rows)}/{len(rows)} "
          f"median {sorted(r['seconds'] for r in rows)[len(rows) // 2]}s")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--serve"]:
        serve(sys.argv[2], sys.argv[3])
    else:
        main()
