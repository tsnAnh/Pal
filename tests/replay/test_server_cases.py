from __future__ import annotations

from pathlib import Path

import pytest

from tests.replay.server_cases import cases, red


def _fields(spec: dict) -> dict:
    if spec["role"] == "tool":
        return {"tool_call_id": spec["call"], "tool_name": spec["name"]}
    fields: dict = {}
    if spec.get("commentary"):
        fields["codex_message_items"] = [{
            "type": "message", "role": "assistant", "status": "completed", "phase": "commentary",
            "content": [{"type": "output_text", "text": spec["commentary"]}]}]
        fields["reasoning"] = "made-up reasoning"
    if spec.get("calls"):
        fields["tool_calls"] = [{"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": "{}"}}
                                for c in spec["calls"]]
    return fields


def _words_beside_a_card(rows: list[dict]) -> dict[int, str]:
    waited = {spec["call"] for spec in rows if spec["role"] == "tool" and "approval_required" in spec["result"]}
    return {index: spec.get("text") or spec.get("commentary") for index, spec in enumerate(rows)
            if spec["role"] == "assistant" and (spec.get("text") or spec.get("commentary"))
            and any(c["name"] == "clarify" or c["id"] in waited for c in spec.get("calls") or ())}


@pytest.mark.parametrize("case", cases("stored-vs-sent"))
def test_what_the_server_stored_is_what_it_sent(case, tmp_path: Path):
    from gateway.session_timeline import load_timeline
    from persistence_assembly import open_persistence, profile_scope
    from tests.fixtures.storage_seed import seed_messages, seed_session

    store = open_persistence(profile_scope(home=tmp_path))
    try:
        seed_session(store, "s1", "tui")
        row_ids = [seed_messages(store, "s1", dict(role=spec["role"], content=spec.get("text", spec.get("result")),
                                                   **_fields(spec)))[0] for spec in case["rows"]]
        sent = {entry.get("row_id"): entry for entry in load_timeline(
            str(tmp_path), store.messages, "s1", str(tmp_path)).entries}
    finally:
        store.close()
    stored = _words_beside_a_card(case["rows"])
    assert stored, "the case stores no words beside an owner card"
    for index, words in stored.items():
        shown = (sent.get(row_ids[index]) or {}).get("text") or ""
        if shown != words:
            red(case, f"stored {len(words)} characters beside a card and sent {len(shown)}")
