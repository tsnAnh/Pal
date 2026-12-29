"""A queued prompt and the process results that arrived while the user waited run as ONE turn.

Before, ``_drain_queued_prompt`` dispatched the prompt and ``_run_post_turn_followups`` returned at once, so
finished processes sat in the queue until that turn ended and then cost a second turn. A delegated job
reports in a turn of its own.
"""

import queue
import threading
import types

from tui_gateway import server

PROC = {"type": "completion", "session_id": "proc_a", "command": "make test", "exit_code": 0, "output": "ok"}
DELEG = {"type": "async_delegation", "delegation_id": "deleg-1", "goal": "audit docs", "status": "completed",
         "summary": "SUBAGENT DONE"}
TICK = {"type": "heartbeat", "session_id": "proc_h", "seq": 1}
FOREIGN = {"type": "completion", "session_id": "proc_x", "command": "other", "exit_code": 0}


def _rig(monkeypatch, *, accepted=True, notifications_off=False):
    events: queue.Queue = queue.Queue()
    for evt in (PROC, DELEG, TICK, FOREIGN):
        events.put(dict(evt))
    registry = types.SimpleNamespace(
        completion_queue=events, restore_completions=lambda: 0, is_completion_consumed=lambda _sid: False,
        _owns_event=lambda e, _key, _owns, _deleg: e.get("session_id") != "proc_x")
    monkeypatch.setattr("terminal_backends.process_registry.process_registry", registry)
    ledger = []
    bg = "agent.subagents.background."
    monkeypatch.setattr(bg + "claim_event_delivery",
                        lambda e, consumer: f"claim-{e['delegation_id']}" if e.get("delegation_id") else "")
    monkeypatch.setattr(bg + "complete_event_delivery", lambda e, c: ledger.append(("complete", c)))
    monkeypatch.setattr(bg + "defer_completion_delivery", lambda d, c: ledger.append(("defer", c)))
    monkeypatch.setattr(server, "_background_notifications_off", lambda _s: notifications_off)
    status, calls = [], []
    monkeypatch.setattr(server, "_emit", lambda kind, sid, payload=None: status.append(kind))
    monkeypatch.setattr(server, "_run_prompt_submit",
                        lambda rid, sid, sess, text, **kw: calls.append((text, kw.get("turn_author"))) or accepted)
    return events, ledger, status, calls


def _session(*prompts):
    return {"agent": types.SimpleNamespace(), "session_key": "k", "history": [], "history_lock": threading.Lock(),
            "history_version": 0, "running": False, "transport": None, "attached_images": [],
            "queued_prompt": prompts[0], "queued_prompts": list(prompts[1:])}


def _queued(events):
    return sorted(e.get("session_id") or e.get("delegation_id") for e in list(events.queue))


def test_queued_prompt_runs_with_every_ready_process_result_as_one_labelled_turn(monkeypatch):
    events, ledger, status, calls = _rig(monkeypatch)
    session = _session({"text": "hello", "transport": None})

    assert server._drain_queued_prompt("r", "sid", session) is True

    ((text, _author),) = calls
    assert text.startswith("[User message]\nhello\n\n[Internal notification, not user input]\n")
    assert "Background process proc_a" in text
    assert "SUBAGENT DONE" not in text and "proc_h" not in text and "proc_x" not in text
    # A delegated job and the tick keep their own turns and the foreign result its owner: all go back for the poller.
    assert _queued(events) == ["deleg-1", "proc_h", "proc_x"]
    assert ledger == [("complete", "")]
    assert status.count("status.update") == 1  # one row per folded result, emitted once (dedup set)
    assert len(session["_notification_emitted"]) == 1


def test_refused_turn_hands_results_back_and_bot_turns_stay_unfolded(monkeypatch):
    events, ledger, _status, calls = _rig(monkeypatch, accepted=False)
    bot = {"id": "bot-x", "is_bot": True}
    session = _session({"text": "from bot", "transport": None, "turn_author": bot},
                       {"text": "from user", "transport": None})

    assert server._drain_queued_prompt("r1", "sid", session) is True  # a bot sender's turn carries no results
    assert calls == [("from bot", bot)] and len(events.queue) == 4

    session["running"] = False
    assert server._drain_queued_prompt("r2", "sid", session) is True
    text, _author = calls[-1]
    assert "Background process proc_a" in text
    assert ledger == []  # the refused turn returns the result to the queue, never completed
    assert _queued(events) == ["deleg-1", "proc_a", "proc_h", "proc_x"]


def test_opted_out_process_results_stay_a_status_row_and_never_join_the_prompt(monkeypatch):
    events, _ledger, status, calls = _rig(monkeypatch, notifications_off=True)
    session = _session({"text": "from user", "transport": None})

    assert server._drain_queued_prompt("r", "sid", session) is True

    ((text, _author),) = calls
    assert text == "from user"
    assert status.count("status.update") == 1
    assert _queued(events) == ["deleg-1", "proc_h", "proc_x"]
