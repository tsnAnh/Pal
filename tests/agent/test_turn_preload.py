"""Post-LLM turn modules are loaded before the first API call so a mid-turn upgrade cannot load a
skewed ``agent.tool_executor`` against older cached modules."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

_CHILD = r'''
import json, pathlib, sys
repo = pathlib.Path(sys.argv[1])
home = pathlib.Path(sys.argv[2])
bypass = sys.argv[3] == "1"
sys.path.insert(0, str(repo))

if bypass:
    import agent.turn_preload as tp
    tp.preload_turn_completion_modules = lambda: None

import run_agent
from persistence_assembly import open_persistence, profile_scope
from tests.fakes.fake_llm_provider import FakeLLMServer, Text, ToolCall

late = []

class FirstImportAfterFirstRequest:
    armed = False

    def find_spec(self, name, path=None, target=None):
        if not self.armed or name in sys.modules:
            return None
        base = repo.joinpath(*name.split("."))
        if base.with_suffix(".py").is_file() or (base / "__init__.py").is_file():
            late.append(name)
        return None

recorder = FirstImportAfterFirstRequest()
sys.meta_path.insert(0, recorder)

sample = home.parent / "sample.txt"
sample.write_text("ok\n", encoding="utf-8")
calls = [0]
saw_tool_result = [False]

def responder(rec):
    calls[0] += 1
    if calls[0] == 1:
        recorder.armed = True
        return ToolCall("read_file", {"path": str(sample)})
    saw_tool_result[0] = any(m.get("role") == "tool" for m in rec["body"].get("messages", []))
    return Text("done")

with FakeLLMServer(responder) as srv:
    db = open_persistence(profile_scope(home=home))
    agent = run_agent.AIAgent(
        provider="custom", base_url=srv.base_url, api_key="sk-fake", model="fake-model",
        persistence=db, session_id="preload-check", quiet_mode=True, platform="cli",
        enabled_toolsets=["file"], skip_context_files=True, skip_memory=True,
    )
    res = agent.run_conversation("read sample")
    recorder.armed = False
    agent.close()
    db.close()

assert calls[0] == 2, f"expected 2 provider calls (tool + final), got {calls[0]}"
assert saw_tool_result[0], "second provider call did not include a tool result"
assert res.get("final_response") == "done", f"unexpected final_response: {res.get('final_response')!r}"
print(json.dumps(sorted(set(late))))
'''

_REQUIRED_PRELOADED = frozenset({
    "agent.tool_executor",
    "agent.tool_dispatch_evidence",
    "agent.tool_batch_publication",
    "agent.turn_finite_completions",
    "agent.tool_call_batches",
    "agent.tool_attempts",
    "agent.kanban_stop",
    "agent.verification_stop",
    "agent.reply_delivery",
})


def _probe_late_imports(tmp_path: Path, *, bypass: bool) -> set[str]:
    home = tmp_path / ("bypass" if bypass else "normal") / ".hermes"
    home.mkdir(parents=True)
    env = {k: v for k, v in os.environ.items() if k not in {"PYTEST_CURRENT_TEST", "HERMES_RUNTIME_DIR"}}
    env.update(
        HOME=str(home.parent),
        HERMES_HOME=str(home),
        HERMES_DISABLE_LAZY_INSTALLS="1",
        HERMES_STATE_DB_GUARD_BYPASS="1",
    )
    script = tmp_path / f"probe_{int(bypass)}.py"
    script.write_text(_CHILD, encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(script), str(REPO), str(home), "1" if bypass else "0"],
        cwd=tmp_path, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120, check=False,
    )
    assert proc.returncode == 0, proc.stderr[-3000:]
    return set(json.loads(proc.stdout.strip().splitlines()[-1]))


def test_post_llm_turn_modules_are_preloaded_before_first_api_call(tmp_path):
    late_normal = _probe_late_imports(tmp_path, bypass=False)
    missing = sorted(_REQUIRED_PRELOADED & late_normal)
    assert not missing, f"post-LLM modules imported lazily after first API call: {missing}"


def test_bypassing_preload_exposes_late_tool_executor_import(tmp_path):
    late_bypass = _probe_late_imports(tmp_path, bypass=True)
    assert {"agent.tool_executor", "agent.turn_finite_completions"} <= late_bypass


def test_gateway_warmup_parses_the_text_catalog_before_the_first_turn_needs_it(monkeypatch, tmp_path):
    """The first model call reads the spinner's words; parsing the catalog there delayed the first reply ~30 ms."""
    from agent import i18n, turn_preload

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.setattr("agent.process_bootstrap.warm_openai_sdk", lambda: None)
    monkeypatch.setattr("agent.skill_commands.warm_auto_load_lookup", lambda: None)
    i18n.reset_language_cache()
    turn_preload.finish_boot_warmup()

    def parsed_late(lang):
        raise AssertionError(f"catalog {lang} parsed after the warm-up")
    monkeypatch.setattr(i18n, "_load_bundled", parsed_late)
    assert i18n.t("display.thinking_verbs") != "display.thinking_verbs"
