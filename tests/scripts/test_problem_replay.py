"""scripts/problem_replay: a stored problem report turns into one replay case, merged with its duplicates."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gateway import problem_reports
from scripts.problem_replay import Layer, Missing, Outcome, from_file, from_store, merge, replay
from scripts.problem_replay.__main__ import main
from scripts.problem_replay.report import parse_black_box
from scripts.problem_replay.run import _overlay, classify_pytest, classify_swift

REPO = Path(__file__).resolve().parents[2]
REPORTS = REPO / "tests" / "replay" / "reports"
CASES = REPO / "tests" / "replay" / "cases"
BUGS = {
    "clarify-card-vanishes": Layer.TIMELINE,
    "draft-beside-card-vanishes": Layer.TIMELINE,
    "words-beside-card-not-sent": Layer.SERVER,
    "typed-text-stored-expanded": Layer.SERVER,
    "composer-tap-no-keyboard": Layer.TAP,
}


def black_box(entries: list, marks: list | None = None, **extra) -> dict:
    return {"version": 1, "durationMs": 20_000, "entries": entries, "marks": marks or [], **extra}


def server(t: int, name: str, text: int | None = None) -> dict:
    return {"t": t, "event": {"server": {"name": name, **({"text": {"length": text}} if text else {})}}}


def row(t: int, change: str, key: str, kind: str, text: int | None = None) -> dict:
    return {"t": t, "event": {"row": {"change": change, "key": key, "kind": kind,
                                      **({"text": {"length": text}} if text is not None else {})}}}


def card_vanishes(extra_entries: list | None = None, key: str = "prompt:p1") -> dict:
    return black_box([server(500, "message.start"), server(900, "tool.start"), server(1200, "clarify.request"),
                      row(1250, "drawn", key, "clarify"), *(extra_entries or []),
                      server(6000, "clarify.settled"), row(6010, "removed", key, "clarify")],
                     [{"kind": "rowVanished", "at": 6010, "key": key}])


def report_file(tmp_path: Path, name: str, box: dict, problem: dict | None = None) -> Path:
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps({"black_box_version": 1, "black_box": box, "problem": problem}), encoding="utf-8")
    return path


@pytest.mark.parametrize("bug", BUGS)
def test_each_old_bug_report_builds_its_committed_case(bug):
    finding, case = replay(from_file(REPORTS / f"{bug}.json").black_box)
    assert (case.id, case.layer) == (bug, BUGS[bug])
    assert case.to_json() == json.loads((CASES / f"{bug}.json").read_text(encoding="utf-8"))
    assert finding.scenario == bug


def empty_beside_card() -> list:
    return [row(1240, "drawn", "row:u2", "assistant", 0), row(1250, "drawn", "prompt:p1", "clarify")]


def marked_beside_an_empty_row(bug: str) -> dict:
    wire = [server(500, "message.start"), server(900, "tool.start"), server(1200, "clarify.request")]
    if bug == "composer-tap-no-keyboard":
        return black_box([*wire, *empty_beside_card(), {"t": 2000, "event": {"tap": {"input": "composer"}}}],
                         [{"kind": "inputTapNoFocus", "at": 2000, "key": "composer"}])
    if bug == "typed-text-stored-expanded":
        sent = {"t": 0, "event": {"send": {"key": "sub-1", "text": {"length": 18}}}}
        shown = {"t": 100, "event": {"row": {"change": "drawn", "key": "submission:sub-1", "kind": "user",
                                             "submission": "sub-1", "text": {"length": 40}}}}
        return black_box([sent, shown, *wire, *empty_beside_card()], [{"kind": "sentTextChanged", "at": 100, "key": "sub-1"}])
    if bug == "draft-beside-card-vanishes":
        return black_box([server(500, "message.start"), server(800, "message.interim", 20), *wire[1:], *empty_beside_card()],
                         [{"kind": "textNeverDrawn", "at": 800, "key": "seq:2"}])
    return card_vanishes([empty_beside_card()[0]])


@pytest.mark.parametrize("bug", [b for b in BUGS if b != "words-beside-card-not-sent"])
def test_a_marked_bug_beside_an_empty_row_is_replayed_as_what_the_app_marked(bug):
    finding, case = replay(parse_black_box(json.dumps(marked_beside_an_empty_row(bug))))
    assert (finding.scenario, case.layer) == (bug, BUGS[bug])


def test_a_case_holds_made_up_text_and_nothing_from_the_report(tmp_path):
    box = card_vanishes()
    path = tmp_path / "private.json"
    path.write_text(json.dumps({"sentence": "SECRET-SENTENCE", "device": "SECRET-DEVICE", "black_box": box,
                                "chat": "SECRET-CHAT"}), encoding="utf-8")
    _, case = replay(from_file(path).black_box)
    assert "SECRET" not in json.dumps(case.to_json())


def test_two_reports_of_one_bug_become_one_case_and_another_bug_stays_apart(tmp_path):
    first = from_file(report_file(tmp_path, "first", card_vanishes()))
    second = from_file(report_file(tmp_path, "second", card_vanishes([server(2000, "tool.start")], key="prompt:p9")))
    other = from_file(REPORTS / "composer-tap-no-keyboard.json")
    groups, unreplayable = merge([first, second, other])
    assert not unreplayable
    assert sorted((g.case.id, sorted(g.refs)) for g in groups) == [
        ("clarify-card-vanishes", ["first", "second"]), ("composer-tap-no-keyboard", ["composer-tap-no-keyboard"])]


def test_the_same_shape_with_another_stored_problem_is_not_merged(tmp_path):
    problem = {"source": "gateway", "method": "chat.install.status", "reason": "internal", "code": 5001}
    plain = from_file(report_file(tmp_path, "plain", card_vanishes()))
    keyed = from_file(report_file(tmp_path, "keyed", card_vanishes(), problem))
    groups, _ = merge([plain, keyed])
    assert len(groups) == 2
    assert len({g.case.id for g in groups}) == 2


def test_a_normal_chat_with_a_reconnect_has_nothing_to_replay():
    box = parse_black_box(json.dumps(black_box([
        {"t": 0, "event": {"connection": {"state": "attaching"}}}, {"t": 900, "event": {"page": {"cause": "reconnect", "rows": 4}}},
        {"t": 950, "event": {"connection": {"state": "live"}}}, server(2000, "message.complete", 30),
        row(2100, "drawn", "row:a1", "assistant", 30)])))
    with pytest.raises(Missing) as missing:
        replay(box)
    assert missing.value.part == "problem"


def test_a_mark_with_no_scenario_names_the_mark():
    box = parse_black_box(json.dumps(black_box([row(10, "removed", "row:a1", "assistant", 3)],
                                               [{"kind": "rowVanished", "at": 10, "key": "row:a1"}])))
    with pytest.raises(Missing) as missing:
        replay(box)
    assert (missing.value.part, "rowVanished" in missing.value.why) == ("scenario", True)


def test_a_page_the_recording_keeps_as_a_count_cannot_be_rebuilt():
    box = parse_black_box(json.dumps(card_vanishes([{"t": 1500, "event": {"page": {"cause": "resync", "rows": 3}}}])))
    with pytest.raises(Missing) as missing:
        replay(box)
    assert missing.value.part == "stored page"


def test_an_event_with_no_known_wire_shape_is_named():
    box = parse_black_box(json.dumps(card_vanishes([server(1500, "approval.request")])))
    with pytest.raises(Missing) as missing:
        replay(box)
    assert "approval.request" in missing.value.why


def test_a_recording_with_no_clarify_request_says_so():
    entries = [server(500, "message.start"), row(1250, "drawn", "prompt:p1", "clarify"), row(6010, "removed", "prompt:p1", "clarify")]
    box = parse_black_box(json.dumps(black_box(entries, [{"kind": "rowVanished", "at": 6010, "key": "prompt:p1"}])))
    with pytest.raises(Missing) as missing:
        replay(box)
    assert missing.value.part == "clarify request"


@pytest.mark.parametrize("text", ["not json", "[]", json.dumps({"entries": []}), json.dumps({"version": 1})])
def test_an_unreadable_recording_names_the_black_box(text):
    with pytest.raises(Missing) as missing:
        parse_black_box(text)
    assert missing.value.part == "black box"


def test_a_newer_form_than_this_tool_reads_is_refused_with_both_versions():
    with pytest.raises(Missing) as missing:
        parse_black_box(json.dumps({"version": 7, "entries": []}))
    assert "7" in missing.value.why and "1" in missing.value.why


def test_older_and_extended_forms_stay_readable():
    box = card_vanishes([{"t": 1300, "event": {"scroll": {"offset": 4}}}, {"t": 1301, "event": "odd"}, {"t": "x"}])
    box.update(future={"anything": 1}, baseline=None)
    del box["durationMs"]
    parsed = parse_black_box(json.dumps(box))
    assert replay(parsed)[1].id == "clarify-card-vanishes"
    assert {e.kind for e in parsed.entries} >= {"scroll", "row", "server"}


def test_a_recording_with_only_unreadable_events_is_refused():
    with pytest.raises(Missing):
        parse_black_box(json.dumps({"version": 1, "entries": [{"t": 1}, "x"]}))


def test_a_report_in_the_store_is_read_without_its_private_parts(tmp_path):
    report = problem_reports.Report(key="k" * 20, sentence="SECRET-SENTENCE", device="made-up device", app_version="1.0",
                                    black_box_version=1, black_box=json.dumps(card_vanishes()), chat="SECRET-CHAT")
    number = problem_reports.submit(report, root=tmp_path)
    read = from_store(number, tmp_path)
    assert replay(read.black_box)[1].id == "clarify-card-vanishes"
    assert "SECRET" not in repr(read)
    with pytest.raises(Missing) as missing:
        from_store(number + 1, tmp_path)
    assert missing.value.part == "report"


def test_a_report_that_cannot_be_replayed_exits_2_and_is_not_called_reproduced(tmp_path, capsys):
    path = report_file(tmp_path, "quiet", black_box([server(10, "message.start")]))
    assert main(["--file", str(path), "--build-only"]) == 2
    out = capsys.readouterr().out
    assert "CANNOT REPLAY" in out and "missing problem" in out and "not counted as reproduced" in out
    assert "RED" not in out


def test_building_a_case_writes_it_and_exits_0(tmp_path, capsys):
    kept = tmp_path / "kept"
    assert main(["--file", str(REPORTS / "clarify-card-vanishes.json"), "--build-only", "--keep", str(kept), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["case"] == "clarify-card-vanishes"
    assert (kept / "clarify-card-vanishes.json").is_file()


SWIFT_RED = '✘ Test replays("x") recorded an issue: replay red: x: the card vanished at frame 4\n✘ Test run with 2 tests failed after 0.1 seconds'
SWIFT_GREEN = "✔ Test run with 2 tests passed after 0.1 seconds"


@pytest.mark.parametrize(("output", "outcome"), [
    (SWIFT_RED, Outcome.RED), (SWIFT_GREEN, Outcome.GREEN),
    ("error: cannot find 'Timeline' in scope", Outcome.ERROR),
    ("warning: No matching test cases were run", Outcome.ERROR),
    ("✘ Test run with 1 test failed after 0.1 seconds", Outcome.ERROR),
])
def test_swift_output_is_red_only_when_the_replay_itself_failed(output, outcome):
    assert classify_swift(output).outcome is outcome


@pytest.mark.parametrize(("output", "outcome"), [
    ("E replay red: x: stored 48 characters\n=== Summary: 2 files, 0 tests passed, 1 failed (100% complete) in 2s", Outcome.RED),
    ("=== Summary: 2 files, 1 tests passed, 0 failed (100% complete) in 2.3s (12 workers) ===", Outcome.GREEN),
    ("=== Summary: 1 files, 0 tests passed, 1 failed (100% complete) in 2s", Outcome.ERROR),
    ("=== Summary: 1 files, 0 tests passed, 0 failed; FAILED: 1 of 1 file in 120s", Outcome.ERROR),
])
def test_pytest_output_is_red_only_when_the_replay_itself_failed(output, outcome):
    assert classify_pytest(output).outcome is outcome


SERVER_FILES = ("tests/replay/server_cases.py", "tests/replay/test_server_cases.py",
                "tests/tui_gateway/test_replay_typed_cases.py")
SWIFT_FILES = ("apps/apple/Packages/PalKit/Tests/PalKitTests/ReplayCaseTests.swift",)
TAP_FILES = ("apps/apple/UITests/ReplayComposerTapE2ETests.swift",)
VERIFY_IOS = ".agents/skills/verify-ios/scripts"
LAYERS = [("words-beside-card-not-sent", SERVER_FILES), ("clarify-card-vanishes", SWIFT_FILES),
          ("composer-tap-no-keyboard", TAP_FILES)]


def stub(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/usr/bin/env bash\n{body}\n", encoding="utf-8")
    path.chmod(0o755)


def held_tree(tmp_path: Path, monkeypatch, drivers: tuple, suffix: str) -> tuple[Path, Path]:
    tree, seen = tmp_path / "tree", tmp_path / "seen"
    seen.mkdir()
    for name in drivers:
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text((REPO / name).read_text(encoding="utf-8") + suffix, encoding="utf-8")
    copies = " && ".join(f"cp '{tree / name}' '{seen / Path(name).name}'" for name in drivers)
    stub(tree / "scripts/run_tests.sh", f"{copies} && echo '=== Summary: 2 files, 1 tests passed, 0 failed'")
    stub(tmp_path / "bin" / "swift", f"{copies} && echo 'Test run with 1 test passed'")
    stub(tree / VERIFY_IOS / "launch", f"{copies}; exit 1")
    stub(tree / VERIFY_IOS / "drive", "exit 1")
    stub(tree / VERIFY_IOS / "cleanup", "exit 0")
    stub(tree / VERIFY_IOS / "common.sh",
         f"EVIDENCE_ROOT='{tmp_path / 'runs'}' STATE_ROOT='{tmp_path}' IOS_DIR='{tree / 'apps/apple'}'")
    monkeypatch.setenv("PATH", str(tmp_path / "bin"), prepend=":")
    monkeypatch.setenv("TAP_REPLAY_EVIDENCE", str(tmp_path / "evidence"))
    return tree, seen


@pytest.mark.platforms("linux", "macos")
@pytest.mark.parametrize("suffix", ["", "\n// another version\n"], ids=["identical", "differing"])
@pytest.mark.parametrize(("bug", "drivers"), LAYERS, ids=["server", "swift", "tap"])
def test_a_tree_that_holds_the_drivers_is_replayed_and_left_as_it_was(tmp_path, monkeypatch, bug, drivers, suffix):
    tree, seen = held_tree(tmp_path, monkeypatch, drivers, suffix)
    before = {name: (tree / name).read_bytes() for name in drivers}
    written = {name: (tree / name).stat().st_mtime_ns for name in drivers}

    main(["--file", str(REPORTS / f"{bug}.json"), "--tree", str(tree)])

    for name in drivers:
        assert (seen / Path(name).name).read_bytes() == (REPO / name).read_bytes()
        assert (tree / name).read_bytes() == before[name]
        if not suffix:
            assert (tree / name).stat().st_mtime_ns == written[name]


def test_the_overlay_leaves_the_tree_as_it_was_when_the_run_fails(tmp_path):
    source = tmp_path / "driver.py"
    source.write_text("tool", encoding="utf-8")
    added = tmp_path / "tree" / "tests" / "replay" / "driver.py"
    held = tmp_path / "held.py"
    held.write_text("tree", encoding="utf-8")
    with pytest.raises(TimeoutError), _overlay(source, added), _overlay(source, held):
        assert added.read_text(encoding="utf-8") == held.read_text(encoding="utf-8") == "tool"
        raise TimeoutError
    assert held.read_text(encoding="utf-8") == "tree"
    assert not (tmp_path / "tree").exists()


def test_the_normal_chat_with_a_reconnect_fixture_is_never_counted_as_reproduced(capsys):
    assert main(["--file", str(REPORTS / "normal-chat-with-reconnect.json"), "--build-only"]) == 2
    assert "RED" not in capsys.readouterr().out
