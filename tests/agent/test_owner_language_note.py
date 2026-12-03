from __future__ import annotations

import copy
from itertools import pairwise
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from agent.owner_language_note import BOT_TURN_NOTE, STATE_FILE, render_note, stage_owner_language_note
from agent.turn_context import consume_owner_language_note
from gateway.session_context import clear_session_vars, set_session_vars
from hermes_constants import reset_hermes_home_override, set_hermes_home_override
from hermes_state import SessionDB
from run_agent import AIAgent
from session_rules.turns import SUMMARY_PREFIX
from tools.bot_dm_wire import format_sender_stamp

VIETNAMESE = render_note("Vietnamese")
TO_A_BOT = BOT_TURN_NOTE.format(that="Vietnamese")
OWNER_ASK = "chuyển hết tasks Pal qua Done"
LONG_ENGLISH_REPLY = "I moved every task for the Pal board to Done and the tests are green, so you can merge it."
BACKGROUND_NOTICE = ("[IMPORTANT: Background process proc_1 finished with exit code 0.\n"
                     "Output: build succeeded in the repo with 3 warnings for this change]")
BOT_MESSAGE = format_sender_stamp("Pal Reviewer", "reviewer", "please review the PR and report back to me")
BOT_AUTHOR = {"id": "bot:reviewer", "name": "Pal Reviewer", "is_bot": True}
SCHEDULED_ANCHOR = '[Scheduled task "nightly" ran. The next message is its output. The user did not type this.]'


def _human(text):
    return {"role": "user", "content": text}


def _assistant(text=LONG_ENGLISH_REPLY):
    return {"role": "assistant", "content": text}


def _note(history, current, *, platform="desktop", author=None, synthetic=False, **attrs):
    agent = SimpleNamespace(**{"session_id": "s", "provider": "openrouter", "api_mode": "chat_completions",
                               "platform": platform, "_turn_author": author, "_synthetic_turn": synthetic, **attrs})
    messages = [*history, current]
    staged = stage_owner_language_note(agent, messages, len(messages) - 1)
    note = consume_owner_language_note(agent)
    assert staged is bool(note)
    return note


@pytest.fixture
def home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    return home


def _stored(home):
    path = home / STATE_FILE
    return path.read_text(encoding="utf-8") if path.exists() else None


@pytest.mark.parametrize("kind", ["background-process", "bot-message", "scheduled-task", "compaction-summary"])
def test_a_turn_a_machine_started_keeps_the_language_of_the_last_human_message(home, kind):
    history = [_human(OWNER_ASK), _assistant(), {"role": "tool", "content": "x " * 400}, _assistant()]
    current, extra = {
        "background-process": (_human(BACKGROUND_NOTICE), {}),
        "bot-message": (_human(BOT_MESSAGE), {"author": BOT_AUTHOR}),
        "scheduled-task": ({**_human(SCHEDULED_ANCHOR), "display_kind": "hidden"}, {"synthetic": True}),
        "compaction-summary": (_human(SUMMARY_PREFIX + "\n## Goal\nMove the tasks and report back to the user"), {}),
    }[kind]
    assert _note(history, current, **extra) == (TO_A_BOT if kind == "bot-message" else VIETNAMESE)


def test_earlier_machine_rows_and_bot_messages_never_decide_the_language(home):
    history = [_human(OWNER_ASK), _assistant(), _human(BACKGROUND_NOTICE), _assistant(), _human(BOT_MESSAGE),
               _assistant(), {**_human(SCHEDULED_ANCHOR), "display_kind": "hidden"}, _assistant()]
    assert _note(history, _human("👍")) == VIETNAMESE


@pytest.mark.parametrize("neutral", ["ok", "👍", "https://example.com/a/b", "/Users/me/app/main.py",
                                     "```python\nprint('hello world')\n```", "what happened?"])
def test_a_message_too_short_or_neutral_to_tell_does_not_change_the_language(home, neutral):
    assert _note([_human(OWNER_ASK), _assistant()], _human(neutral)) == VIETNAMESE


def test_an_english_message_switches_the_note_off_and_it_stays_off_for_machine_turns(home):
    history = [_human(OWNER_ASK), _assistant(), _human("please run the tests again for this change"), _assistant()]
    assert _note(history, _human("thanks")) == ""
    assert _note(history, _human(BACKGROUND_NOTICE)) == ""
    assert _note([*history, _human("sao lại andon, stop for real chớ"), _assistant()], _human(BACKGROUND_NOTICE)) == VIETNAMESE


@pytest.mark.parametrize("request_text", ["merge #320 and #321 in the app for me", "error at the last step of this",
                                          "cái này nữa\n\n[Image attached at: /home/me/the/file for you.png]",
                                          "> I moved every task for you and the tests are green\n\nok"])
def test_a_short_english_request_or_quoted_text_does_not_switch_a_vietnamese_chat(home, request_text):
    history = [_human(OWNER_ASK), _assistant(), _human("sao lại andon, stop for real chớ"), _assistant()]
    assert _note(history, _human(request_text)) == VIETNAMESE


def test_a_bot_the_owner_rarely_writes_to_knows_the_language_from_the_other_bots(tmp_path, monkeypatch):
    root = tmp_path / ".hermes"
    chief, project = root / "profiles" / "chief", root / "profiles" / "project"
    for home in (chief, project):
        home.mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(root))
    seen = []
    for home, text in ((chief, OWNER_ASK), (project, BACKGROUND_NOTICE)):
        token = set_hermes_home_override(home)
        try:
            seen.append(_note([], _human(text)))
        finally:
            reset_hermes_home_override(token)
    assert seen == [VIETNAMESE, VIETNAMESE]
    assert (root / STATE_FILE).exists()


def test_vietnamese_among_english_technical_terms_is_vietnamese(home):
    assert _note([], _human("sao lại andon, stop for real chớ")) == VIETNAMESE


def test_a_quoted_reply_pointer_in_english_does_not_outvote_the_owner(home):
    pointer = '[Replying to your previous message: "I moved the tasks and the tests are green for you"]\n\n'
    assert _note([], _human(pointer + "được rồi")) == VIETNAMESE


def test_history_that_is_only_a_compaction_summary_falls_back_to_the_last_known_language(home):
    summary = _human(SUMMARY_PREFIX + "\n## Goal\nThe user asked to move the tasks and the tests are green")
    assert _note([_human(OWNER_ASK)], _human("tiếp tục đi")) == VIETNAMESE
    assert _note([summary, _assistant()], _human(BACKGROUND_NOTICE)) == VIETNAMESE
    (home / STATE_FILE).unlink()
    assert _note([summary, _assistant()], _human(BACKGROUND_NOTICE)) == ""


def test_a_fresh_session_and_a_scheduled_run_use_the_language_last_known(home):
    _note([], _human(OWNER_ASK))
    assert _note([], _human(BACKGROUND_NOTICE)) == VIETNAMESE
    cron_prompt = _human("Summarize the open pull requests and report the result to the owner")
    assert _note([], cron_prompt, platform="cron", synthetic=True) == VIETNAMESE


def test_a_scheduled_run_never_takes_its_own_prompt_for_the_owners_words(home):
    _note([], _human("please run the tests again for this change"))
    cron_history = [_human("Tóm tắt các pull request đang mở rồi báo cho chủ"), _assistant()]
    assert _note(cron_history, _human("Tóm tắt các pull request đang mở"), platform="cron", synthetic=True) == ""


def test_the_stored_language_is_written_only_when_it_changes(home):
    _note([], _human(OWNER_ASK))
    first = (home / STATE_FILE).stat().st_ino
    _note([_human(OWNER_ASK)], _human("tiếp tục đi, cảm ơn"))
    assert (home / STATE_FILE).stat().st_ino == first
    _note([], _human("please run the tests again for this change"))
    assert "English" in _stored(home) and (home / STATE_FILE).stat().st_ino != first


def test_a_stranger_in_a_shared_chat_does_not_move_the_owners_language(home):
    _note([], _human("please run the tests again for this change"))
    tokens = set_session_vars(platform="discord", chat_id="room", user_id="room", actor_id="stranger-1")
    try:
        assert _note([], _human(OWNER_ASK), platform="discord") == VIETNAMESE
        assert _note([], _human(BACKGROUND_NOTICE), platform="discord") == ""
    finally:
        clear_session_vars(tokens)
    assert "English" in _stored(home)
    assert _note([], _human(BACKGROUND_NOTICE)) == ""


def test_two_installs_in_one_process_keep_their_own_language(tmp_path):
    vietnamese_home, english_home = tmp_path / "vi", tmp_path / "en"
    vietnamese_home.mkdir()
    english_home.mkdir()
    for home, text in ((vietnamese_home, OWNER_ASK), (english_home, "please run the tests again for this change")):
        token = set_hermes_home_override(home)
        try:
            _note([], _human(text))
        finally:
            reset_hermes_home_override(token)
    seen = {}
    for name, home in (("vi", vietnamese_home), ("en", english_home)):
        token = set_hermes_home_override(home)
        try:
            seen[name] = _note([], _human(BACKGROUND_NOTICE))
        finally:
            reset_hermes_home_override(token)
    assert seen == {"vi": VIETNAMESE, "en": ""}


def test_an_english_owner_gets_no_note_and_no_state(home):
    assert _note([_human("please run the tests again for this change"), _assistant()], _human(BACKGROUND_NOTICE)) == ""
    assert _note([], _human("ok")) == ""


@pytest.mark.parametrize("attrs", [{"provider": "moa"}, {"api_mode": "codex_app_server"}, {"_delegate_depth": 1}],
                         ids=["moa", "codex-app-server", "delegated-child"])
def test_runtimes_that_cannot_carry_the_note_or_never_reach_the_owner_get_none(home, attrs):
    assert _note([], _human(OWNER_ASK), **attrs) == ""


def test_staging_leaves_past_messages_untouched(home):
    history = [_human(OWNER_ASK), _assistant(), _human(BACKGROUND_NOTICE), _assistant()]
    before = copy.deepcopy(history)
    assert _note(history, _human("ok")) == VIETNAMESE
    assert history == before


def _response():
    message = SimpleNamespace(content="xong", tool_calls=None)
    return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="stop")], model="test/model",
                           usage=SimpleNamespace(prompt_tokens=5, completion_tokens=2, total_tokens=7))


def _agent(db):
    with (patch("model_tools.get_tool_definitions", return_value=[]),
          patch("model_tools.check_toolset_requirements", return_value={}),
          patch("agent.process_bootstrap.OpenAI")):
        agent = AIAgent(api_key="test-key-1234567890", base_url="https://openrouter.ai/api/v1", quiet_mode=True,
                        skip_context_files=True, skip_memory=True, session_db=db, session_id="language-session",
                        platform="desktop")
    agent.client = MagicMock()
    agent.client.chat.completions.create.side_effect = lambda **_kw: _response()
    return agent


def _turn(db, text, **turn):
    agent = _agent(db)
    history = db.get_messages_as_conversation("language-session")
    agent.run_conversation(text, conversation_history=history or None, **turn)
    return copy.deepcopy(agent.client.chat.completions.create.call_args.kwargs["messages"])


@pytest.fixture
def db(tmp_path):
    return SessionDB(db_path=tmp_path / "state.db")


def test_real_turns_carry_the_note_on_the_user_turn_and_leave_the_prompt_and_prefix_alone(db):
    first = _turn(db, OWNER_ASK)
    wake = _turn(db, BACKGROUND_NOTICE, persist_user_display_kind="process_complete")
    bot = _turn(db, BOT_MESSAGE, turn_author=BOT_AUTHOR)
    ok = _turn(db, "ok")
    for sent, note in ((first, VIETNAMESE), (wake, VIETNAMESE), (bot, TO_A_BOT), (ok, VIETNAMESE)):
        assert sent[-1]["content"].endswith(note) and sent[0]["role"] == "system"
        assert sum(VIETNAMESE in str(m["content"]) for m in sent if m["role"] == "system") == 0
    assert len({sent[0]["content"] for sent in (first, wake, bot, ok)}) == 1
    assert wake[:len(first)] == first
    assert bot[:len(wake)] == wake[:len(wake)] and ok[:len(bot)] == bot


def test_a_real_english_turn_is_sent_exactly_as_typed(db):
    sent = _turn(db, "please run the tests again for this change")
    assert [m["content"] for m in sent if m["role"] == "user"] == ["please run the tests again for this change"]
    later = _turn(db, BACKGROUND_NOTICE, persist_user_display_kind="process_complete")
    assert later[-1]["content"] == BACKGROUND_NOTICE


VIETNAMESE_REPLY = "Em đã chuyển hết các task của Pal qua Done, test đều xanh rồi."


def _answers(db, text, replies, **turn):
    """The final answer, the stored answers and the number of model calls of one real turn."""
    agent = _agent(db)
    pending = iter(replies)

    def answer(**_kw):
        response = _response()
        response.choices[0].message.content = next(pending)
        return response

    agent.client.chat.completions.create.side_effect = answer
    result = agent.run_conversation(
        text, conversation_history=db.get_messages_as_conversation("language-session") or None, **turn)
    stored = [m["content"] for m in db.get_messages_as_conversation("language-session") if m["role"] == "assistant"]
    roles = [m["role"] for m in result["messages"]]
    assert all(a != b for a, b in pairwise(roles))
    return result["final_response"], stored, agent.client.chat.completions.create.call_count


def test_a_reply_in_the_wrong_language_for_its_reader_is_written_again_and_only_the_new_one_is_kept(db):
    owner = _answers(db, OWNER_ASK, [LONG_ENGLISH_REPLY, VIETNAMESE_REPLY])
    assert owner == (VIETNAMESE_REPLY, [VIETNAMESE_REPLY], 2)
    wake = _answers(db, BACKGROUND_NOTICE, [LONG_ENGLISH_REPLY, VIETNAMESE_REPLY],
                    persist_user_display_kind="process_complete")
    assert wake == (VIETNAMESE_REPLY, [VIETNAMESE_REPLY] * 2, 2)
    bot = _answers(db, BOT_MESSAGE, [f"{VIETNAMESE_REPLY}\n\nReply to chief:\n{LONG_ENGLISH_REPLY}", LONG_ENGLISH_REPLY],
                   turn_author=BOT_AUTHOR)
    assert bot == (LONG_ENGLISH_REPLY, [VIETNAMESE_REPLY, VIETNAMESE_REPLY, LONG_ENGLISH_REPLY], 2)


def test_a_reply_is_asked_for_again_once_at_most_and_never_when_its_reader_can_read_it(db):
    asked_for_english = _answers(db, OWNER_ASK, [LONG_ENGLISH_REPLY, LONG_ENGLISH_REPLY])
    assert asked_for_english[0] == LONG_ENGLISH_REPLY and asked_for_english[2] == 2
    assert _answers(db, OWNER_ASK, [VIETNAMESE_REPLY])[2] == 1
    assert _answers(db, BOT_MESSAGE, [LONG_ENGLISH_REPLY], turn_author=BOT_AUTHOR)[2] == 1


def test_an_english_owner_gets_english_replies_as_written(db):
    assert _answers(db, "please run the tests again for this change", [LONG_ENGLISH_REPLY])[2] == 1
