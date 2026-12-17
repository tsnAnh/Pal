import json
import logging
import threading

import pytest

from agent import bot_chain
from tools import bot_dm_language
from bots import dm_delivery as bot_mode_dm
from tools.message_agent_tool import message_agent_tool
from tools.bot_dm_language import COUNTER_FILE, is_english

from tests.fixtures.bot_dm_translator import (
    ENGLISH_LEAD, ENGLISH_PROSE, FAILED, MARKER, VIETNAMESE_LEAD, VIETNAMESE_PROSE, in_english, provider_down,
)
from tests.tools.test_bot_mode_dm import _FakeAgent, _canonical_target, _capture_spawn, _fresh_probe_cache, _managed_home
from tests.tools.test_bot_mode_dm_chain import _bot_turn, chains

pytest_plugins = ["tests.fixtures.bot_dm_translator"]

ENGLISH_BLOCK = "Reply for the chief:\n- Same unit: chat-drop-reliable, card t_0f8967d5."
OWNER_WORDS = "Chữ phải nhỏ hơn một bậc, không được có nền."
SPANISH = ("El equipo ha terminado la revisión del diseño y ahora necesitamos que alguien confirme los cambios antes de "
           "publicar la versión final porque todavía quedan algunos detalles pendientes por resolver con calma.")
FRENCH = ("Nous avons terminé la révision complète du dessin et il faut maintenant que quelqu'un confirme les "
          "modifications avant la publication finale parce que plusieurs détails restent encore à régler ensemble.")

@pytest.mark.parametrize("text", [
    ENGLISH_PROSE,
    f'Owner said (verbatim): "{VIETNAMESE_PROSE}" Please act on it.',
    f"Owner said (verbatim): “{VIETNAMESE_PROSE}” Please act on it.",
    f'Quoting the owner\'s words, "{VIETNAMESE_PROSE}" exactly.',
    f'Owner said (verbatim): "{VIETNAMESE_PROSE}\n\n{VIETNAMESE_PROSE}"',
    f"```\n{VIETNAMESE_PROSE}\n```",
    f"Run `{VIETNAMESE_PROSE}` now.",
    "See https://example.com/đã/cập/nhật and www.example.com/chữ/nhỏ and example.dev/hơn/một.",
    "Edit tools/bot_mode_dm.py, docs\\đã\\cập.md and mockup-đã-cập.png.",
    "Commit 3511e4b and c3511e4b5ebfa750c5d2 landed.",
    "Ping @ben.nguyen and @pal-chief about it.",
    "Cards t_0f8967d5 and PAL-123 are done.",
    "The new venue is in Hà Nội next week.",
])
def test_english_text_passes(text):
    verdict = is_english(text)
    assert verdict.ok, verdict.reason


@pytest.mark.parametrize("text, rule", [
    (VIETNAMESE_PROSE, "a"),
    (f'"{VIETNAMESE_PROSE}"', "a"),
    (f'Owner said (verbatim): {VIETNAMESE_PROSE}', "a"),
    (f'Owner said (verbatim):\n"{VIETNAMESE_PROSE}"', "a"),
    (f'Owner said (verbatim): {"x" * 90} "{VIETNAMESE_PROSE}"', "a"),
    (f"{ENGLISH_PROSE}\n\n{VIETNAMESE_PROSE}", "a"),
    ("Dả xông rồi, cập nhật đã xong.", "a"),
    ("今日は新しいデザインを確認しました。", "b"),
    ("Привет, дизайн готов к проверке.", "b"),
    (SPANISH, "c"),
    (FRENCH, "c"),
])
def test_non_english_text_fails_with_the_rule_that_fired(text, rule):
    verdict = is_english(text)
    assert not verdict.ok and verdict.rule == rule
    assert verdict.reason.startswith(f"rule {rule}:") and 1 <= len(verdict.samples) <= 3


def test_one_vietnamese_word_in_english_text_is_accepted_but_two_are_not():
    assert is_english("Meet at Hà Nội tomorrow.").ok
    assert not is_english("Meet at Hà Nội and Đà Nẵng tomorrow.").ok


def test_short_foreign_runs_below_the_letter_floor_are_accepted():
    assert is_english("Use π and µs here; ok ✅ 🙂.").ok


def test_an_untagged_translation_keeps_a_first_line_that_is_not_a_preface(tmp_path, translator):
    translator.answer = lambda _document: f"Sure, the plan is:\n{ENGLISH_PROSE}"
    delivery = _translate(tmp_path, VIETNAMESE_PROSE)
    assert delivery.text.endswith(f"\nSure, the plan is:\n{ENGLISH_PROSE}")


def _translate(home, text, **kwargs):
    return bot_dm_language.to_english(text, kind="send", home=home, sender="alpha", recipient="beta", **kwargs)


def _counters(home):
    return json.loads((home / COUNTER_FILE).read_text())


@pytest.mark.parametrize("source, language", [
    (VIETNAMESE_PROSE, "Vietnamese"),
    ("今日は新しいデザインを確認しました。", "Japanese"),
    ("오늘 새로운 디자인을 확인했습니다.", "Korean"),
    ("今天我们确认了新的设计方案。", "Chinese"),
    ("Привет, дизайн готов к проверке.", "Cyrillic script"),
    (SPANISH, "another language"),
])
def test_the_marker_names_the_language_the_rule_saw(tmp_path, translator, source, language):
    translator.answer = lambda _document: "<translation>The design is ready.</translation>"
    delivery = _translate(tmp_path, source)
    assert delivery.outcome == "translated"
    assert delivery.text == f"{MARKER.format(language)}\nThe design is ready."


def test_the_model_call_uses_the_bot_dm_task_and_sets_no_sampling_limits(tmp_path, translator):
    _translate(tmp_path, VIETNAMESE_PROSE)
    [call] = translator.calls
    assert call["task"] == "bot_dm_translate"
    assert [m["role"] for m in call["messages"]] == ["system", "user"]
    assert call.get("temperature") is None and call.get("max_tokens") is None


@pytest.mark.parametrize("protected", [
    f'Owner said (verbatim): "{OWNER_WORDS}"',
    f'Owner said (verbatim):\n\n“{OWNER_WORDS}\n\n{OWNER_WORDS}” {OWNER_WORDS}',
    f"OWNER SAID (verbatim): {OWNER_WORDS}\n{OWNER_WORDS}",
    f'The owner\'s words, "{OWNER_WORDS}"',
    f"```text\n{OWNER_WORDS}\n\n{OWNER_WORDS}\n```",
    f"`{OWNER_WORDS}`",
    "https://example.com/đã/cập/nhật?q=chữ",
    "docs/đã/cập-nhật.md mockup-đã-cập.png 3511e4b5eb @pal-chief t_0f8967d5 PAL-123",
    "A literal ⟦0⟧ and ⟦7⟧ in `⟦1⟧` text",
])
def test_protected_spans_survive_translation_byte_for_byte(tmp_path, translator, protected):
    delivery = _translate(tmp_path, f"{VIETNAMESE_LEAD}\n\n{protected}\n\n{VIETNAMESE_PROSE}")
    assert delivery.outcome == "translated", delivery
    assert delivery.text == f"{MARKER.format('Vietnamese')}\n{ENGLISH_LEAD}\n\n{protected}\n\n{ENGLISH_PROSE}"
    [document] = translator.documents
    assert OWNER_WORDS not in document and "đã/cập" not in document


def test_mixed_prose_and_protected_spans_in_one_paragraph_are_restored_in_place(tmp_path, translator):
    tail = " `make đã` https://example.com/chữ docs/đã.md "
    delivery = _translate(tmp_path, f"{VIETNAMESE_LEAD}{tail}{VIETNAMESE_PROSE}")
    assert delivery.text == f"{MARKER.format('Vietnamese')}\n{ENGLISH_LEAD}{tail}{ENGLISH_PROSE}"


def test_english_paragraphs_never_reach_the_model(tmp_path, translator):
    untouched = "Evidence:\n  - run 42   passed"
    delivery = _translate(tmp_path, f"{untouched}\n\n{VIETNAMESE_PROSE}")
    assert untouched not in translator.documents[0]
    assert delivery.text == f"{MARKER.format('Vietnamese')}\n{untouched}\n\n{ENGLISH_PROSE}"


def test_foreign_text_spread_below_the_floor_in_each_paragraph_is_still_translated(tmp_path, translator):
    translator.answer = lambda _document: "<translation>Yes\n\nNo</translation>"
    delivery = _translate(tmp_path, "да\n\nне")
    assert delivery.outcome == "translated" and translator.documents == ["да\n\nне"]


@pytest.mark.parametrize("text", [
    ENGLISH_BLOCK,
    f'Owner said (verbatim): {OWNER_WORDS}',
    f"```\n{OWNER_WORDS}\n```\nDone.",
    f"{MARKER.format('Vietnamese')}\n{VIETNAMESE_PROSE}",
    f"{MARKER.format('Cyrillic script')}\n{VIETNAMESE_PROSE}",
    f"{FAILED}\n{VIETNAMESE_PROSE}",
])
def test_english_protected_only_and_already_handled_text_makes_no_call(tmp_path, translator, text):
    delivery = _translate(tmp_path, text)
    assert (delivery.text, delivery.outcome) == (text, "unchanged")
    assert not translator.calls and not (tmp_path / COUNTER_FILE).exists()


def test_translating_a_delivery_again_makes_no_second_call(tmp_path, translator):
    first = _translate(tmp_path, VIETNAMESE_PROSE)
    assert _translate(tmp_path, first.text).outcome == "unchanged"
    assert len(translator.calls) == 1


@pytest.mark.parametrize("content", [
    f"Here is the translation:\n<translation>{ENGLISH_PROSE}</translation>\nLet me know if that helps.",
    f"<think>hmm</think><translation>\n{ENGLISH_PROSE}\n</translation>",
    f"Here is the translation:\n{ENGLISH_PROSE}",
    f"Here's the English translation:\n\n{ENGLISH_PROSE}",
    f"Sure, here you go:\n{ENGLISH_PROSE}",
    f"Translation:\n{ENGLISH_PROSE}",
])
def test_chatter_around_the_translation_is_stripped(tmp_path, translator, content):
    translator.answer = lambda _document: content
    assert _translate(tmp_path, VIETNAMESE_PROSE).text == f"{MARKER.format('Vietnamese')}\n{ENGLISH_PROSE}"


SOURCE = f"{VIETNAMESE_PROSE} `make test`"


@pytest.mark.parametrize("answer, finish, reason", [
    (provider_down, "stop", "error:ConnectionError"),
    (lambda d: f"<translation>{d}</translation>", "stop", "not_english"),
    (lambda _d: f"<translation>{ENGLISH_PROSE}</translation>", "stop", "placeholders"),
    (lambda d: f"<translation>{in_english(d)} ⟦0⟧</translation>", "stop", "placeholders"),
    (lambda d: f"<translation>{in_english(d)}{' and more' * 60}</translation>", "stop", "too_long"),
    (lambda d: f"<translation>{in_english(d)}</translation>", "length", "truncated"),
    (lambda _d: "<translation>  </translation>", "stop", "empty"),
    (lambda _d: None, "stop", "empty"),
])
def test_a_translation_that_cannot_be_trusted_delivers_the_original(tmp_path, translator, caplog, answer, finish, reason):
    caplog.set_level(logging.INFO)
    translator.answer, translator.finish_reason = answer, finish
    delivery = _translate(tmp_path, SOURCE)
    assert (delivery.text, delivery.outcome) == (f"{FAILED}\n{SOURCE}", "failed")
    counters = _counters(tmp_path)
    assert (counters["send_failed"], counters["rules"]) == (1, {"a": 1}) and "dropped" not in counters
    [line] = [r.getMessage() for r in caplog.records if r.getMessage().startswith("bot-dm-language:")]
    assert line.startswith("bot-dm-language: send from=alpha to=beta rule=a ") and reason in line
    assert VIETNAMESE_PROSE not in line


def test_a_translator_past_the_deadline_delivers_the_original(tmp_path, translator, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(bot_dm_language, "TRANSLATE_DEADLINE_S", 0.05)
    translator.gate = threading.Event()
    try:
        delivery = _translate(tmp_path, VIETNAMESE_PROSE)
    finally:
        translator.gate.set()
    assert (delivery.text, delivery.outcome) == (f"{FAILED}\n{VIETNAMESE_PROSE}", "failed")
    assert any("timeout" in r.getMessage() for r in caplog.records if r.getMessage().startswith("bot-dm-language:"))


def test_a_translation_over_the_callers_limit_delivers_the_original(tmp_path, translator):
    fits = len(f"{MARKER.format('Vietnamese')}\n{ENGLISH_PROSE}")
    assert _translate(tmp_path, VIETNAMESE_PROSE, limit=fits).outcome == "translated"
    assert _translate(tmp_path, VIETNAMESE_PROSE, limit=fits - 1).outcome == "failed"


def test_a_secret_outside_protected_spans_never_reaches_or_leaves_the_translator(tmp_path, translator):
    secret = "ghp_" + "A1b2C3d4E5" * 4
    leaked = "ghp_" + "Z9y8X7w6V5" * 4
    translator.answer = lambda d: f"<translation>{in_english(d)} {leaked}</translation>"
    delivery = _translate(tmp_path, f"{VIETNAMESE_PROSE} {secret}")
    assert secret not in translator.documents[0]
    assert delivery.outcome == "translated" and secret not in delivery.text and leaked not in delivery.text


def test_a_protected_span_redaction_would_swallow_is_never_silently_lost(tmp_path, translator):
    source = f"{VIETNAMESE_PROSE}\n\npassword: `see the vault` for it."

    delivery = _translate(tmp_path, f"{source} {VIETNAMESE_PROSE}")

    assert (delivery.text, delivery.outcome) == (f"{FAILED}\n{source} {VIETNAMESE_PROSE}", "failed")


def test_the_counter_counts_a_keyed_delivery_once(tmp_path, translator):
    for _ in range(2):
        _translate(tmp_path, VIETNAMESE_PROSE, key="delivery:1")
    counters = _counters(tmp_path)
    assert (counters["send_translated"], counters["rules"]) == (1, {"a": 1})


def _sender(tmp_path, monkeypatch, teammates=("scribe",)):
    home = _managed_home(tmp_path, teammates=("researcher", *teammates))
    authority = _canonical_target(monkeypatch, *(home / "profiles" / name for name in teammates))
    _capture_spawn(monkeypatch)
    monkeypatch.setattr(bot_mode_dm, "_dm_dir", lambda: tmp_path)
    agent = _FakeAgent(home)
    _bot_turn(agent, "bot:researcher", hops=1)
    return home, authority, agent


def _send(agent, message, target="scribe", **kwargs):
    return json.loads(message_agent_tool(target, message, agent=agent, **kwargs))


@pytest.mark.usefixtures("chains")
def test_a_non_english_send_is_delivered_translated(tmp_path, monkeypatch, translator):
    home, authority, agent = _sender(tmp_path, monkeypatch)
    message = f'{VIETNAMESE_PROSE}\n\nOwner said (verbatim): "{OWNER_WORDS}"'

    ack = _send(agent, message)

    assert not ack.get("error"), ack
    assert "not in English" in ack["translation"] and "translated" in ack["translation"]
    [(_home, params)] = authority.calls
    assert (f"): {MARKER.format('Vietnamese')}\n{ENGLISH_PROSE}\n\nOwner said (verbatim): \"{OWNER_WORDS}\"\n\n"
            in params["message"])
    assert VIETNAMESE_PROSE not in params["message"] and len(translator.calls) == 1
    assert _counters(home)["send_translated"] == 1

    again = _send(agent, message)
    assert "already sent this exact message" in again["error"] and "translation" not in again
    assert len(translator.calls) == 1 and len(authority.calls) == 1


@pytest.mark.usefixtures("chains")
def test_a_send_whose_translation_fails_delivers_the_original(tmp_path, monkeypatch, translator):
    _home, authority, agent = _sender(tmp_path, monkeypatch)
    translator.answer = provider_down

    ack = _send(agent, VIETNAMESE_PROSE)

    assert not ack.get("error") and "failed" in ack["translation"] and "original" in ack["translation"]
    assert f"): {FAILED}\n{VIETNAMESE_PROSE}\n\n" in authority.calls[0][1]["message"]


@pytest.mark.usefixtures("chains")
def test_an_english_send_is_untouched(tmp_path, monkeypatch, translator):
    home, authority, agent = _sender(tmp_path, monkeypatch)

    ack = _send(agent, ENGLISH_BLOCK)

    assert not ack.get("error") and "translation" not in ack and not translator.calls
    assert f"): {ENGLISH_BLOCK}\n\n" in authority.calls[0][1]["message"]
    assert not (home / COUNTER_FILE).exists()


@pytest.mark.usefixtures("chains")
def test_a_notify_only_send_keeps_its_marker_ahead_of_the_translation(tmp_path, monkeypatch, translator):
    _home, authority, agent = _sender(tmp_path, monkeypatch)

    _send(agent, VIETNAMESE_PROSE, expects_reply=False)

    assert f"): [no reply needed] {MARKER.format('Vietnamese')}\n{ENGLISH_PROSE}" in authority.calls[0][1]["message"]


@pytest.mark.usefixtures("chains")
def test_a_fan_out_translates_once_for_every_recipient(tmp_path, monkeypatch, translator):
    _home, authority, agent = _sender(tmp_path, monkeypatch, teammates=("scribe", "coder"))

    ack = _send(agent, VIETNAMESE_PROSE, target="researcher,scribe,coder")

    assert "translation" in ack, ack
    assert len(translator.calls) == 1 and len(authority.calls) == 2
    assert all(ENGLISH_PROSE in params["message"] for _home, params in authority.calls)


@pytest.mark.usefixtures("chains")
def test_the_sender_ledger_keeps_the_original_message(tmp_path, monkeypatch, translator):
    bodies = []
    from tools.bot_mode_dm_threads import Handoff
    original = Handoff.__init__

    def record(self, home, body, *args, **kwargs):
        bodies.append(body)
        original(self, home, body, *args, **kwargs)

    monkeypatch.setattr(Handoff, "__init__", record)
    _home, _authority, agent = _sender(tmp_path, monkeypatch)

    _send(agent, VIETNAMESE_PROSE)

    assert bodies and set(bodies) == {VIETNAMESE_PROSE}
