"""Native image history projection regression for #120083."""

import base64
import copy
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from agent.image_routing import build_native_content_parts
from agent.prompt_builder import STEER_DISPLAY_KIND, format_steer_marker
from gateway.session_local_recovery import _with_authored_text
from hermes_cli.web_routers.sessions import _project_for_display
from hermes_state import SessionDB
from run_agent import AIAgent
from tui_gateway import server
from tui_gateway.session_history import _build_persist_message_with_image_refs, _persist_turn_message

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYGD4DwABBAEAHhLgsQAAAABJRU5ErkJggg==")


def _agent(db):
    with (patch("model_tools.get_tool_definitions", return_value=[]),
          patch("model_tools.check_toolset_requirements", return_value={}),
          patch("agent.process_bootstrap.OpenAI")):
        agent = AIAgent(api_key="test-key-1234567890", base_url="https://openrouter.ai/api/v1", quiet_mode=True,
                        skip_context_files=True, skip_memory=True, session_db=db, session_id="photo-turn",
                        platform="tui")
    agent.client = MagicMock()
    agent._model_supports_vision = lambda: True
    return agent


def test_verified_native_image_history_reconciles_without_inline_payload(tmp_path):
    image = tmp_path / "sample shot.png"
    image.write_bytes(b"image bytes")
    url = "data:image/png;base64," + base64.b64encode(image.read_bytes()).decode()
    path = str(image)
    parts = [{"type": "image_url", "image_url": {"url": url}}]
    legacy = [{"type": "text", "text": f"Caption\n\n[Image attached at: {path}]"}, *parts,
              {"type": "text", "text": "<memory-context>private recall</memory-context>"}]
    current = [{"type": "text", "text": f"Caption\n@image:`{path}`"}, *parts]
    history = [{"role": "user", "content": legacy}, {"role": "assistant", "content": "Done"},
               {"role": "user", "content": current}]

    displayed = server._history_to_messages(history)
    assert displayed == [{"role": "user", "text": f"Caption\n\n@image:`{path}`"},
                         {"role": "assistant", "text": "Done"},
                         {"role": "user", "text": f"Caption\n@image:`{path}`"}]
    assert history[0]["content"] is legacy
    assert history[2]["content"] is current


def test_flattened_screenshot_placeholder_still_projects(tmp_path):
    """The store's text-only projection appends one `[screenshot]` per image part; those rows must project too."""
    image = tmp_path / "sample shot.png"
    image.write_bytes(b"image bytes")
    url = "data:image/png;base64," + base64.b64encode(image.read_bytes()).decode()
    path = str(image)
    parts = [{"type": "image_url", "image_url": {"url": url}}]
    legacy = [{"type": "text", "text": f"Caption\n\n[Image attached at: {path}]\n[screenshot]"}, *parts]
    current = [{"type": "text", "text": f"Caption\n@image:`{path}`\n[screenshot]"}, *parts]
    history = [{"role": "user", "content": legacy}, {"role": "user", "content": current}]

    displayed = server._history_to_messages(history)
    assert displayed == [{"role": "user", "text": f"Caption\n\n@image:`{path}`"},
                         {"role": "user", "text": f"Caption\n@image:`{path}`"}]


def test_screenshot_placeholder_without_image_part_stays_unprojected(tmp_path):
    """Text-only rows carry no inline payload to verify against, so they keep whatever was stored."""
    image = tmp_path / "shot.png"
    image.write_bytes(b"image bytes")
    row = {"role": "user", "content": [{"type": "text", "text": f"Caption\n@image:{image}\n[screenshot]"}]}
    assert server._history_to_messages([row])[0]["text"] == f"Caption\n@image:{image}\n[screenshot]"


def test_unavailable_or_mismatched_image_shows_a_placeholder(tmp_path):
    image = tmp_path / "shot.png"
    image.write_bytes(b"new bytes")
    url = "data:image/png;base64," + base64.b64encode(b"old bytes").decode()
    parts = [{"type": "text", "text": f"Caption\n@image:{image}"},
             {"type": "image_url", "image_url": {"url": url}}]
    row = {"role": "user", "content": parts}
    assert server._history_to_messages([row])[0]["text"] == "Caption\n[image]"
    image.unlink()
    assert server._history_to_messages([row])[0]["text"] == "Caption\n[image]"


DEVICE_NOTE = "[System: The user is reading on Phone (Hermes iOS app).] This is a phone."
OTHER_NOTE = "[System note: made-up gateway note.]"


def _photo(tmp_path, name, data):
    image = tmp_path / name
    image.write_bytes(data)
    url = "data:image/png;base64," + base64.b64encode(data).decode()
    return str(image), {"type": "image_url", "image_url": {"url": url}}


def _noted(ask, images, *notes, **row):
    """A live user row as the turn leaves it: the ask's parts, the typed_ask stamp, then the appended notes."""
    return {"role": "user", "display_metadata": {"typed_ask": ask}, **row,
            "content": [{"type": "text", "text": ask}, *images, *({"type": "text", "text": n} for n in notes)]}


def _shown_both_reads(row):
    stored = copy.deepcopy(row)
    full, = server._history_to_messages([row])
    light, = server._history_to_messages([row], image_urls=False)
    assert row == stored
    assert light["text"] == full["text"]
    return full["text"]


@pytest.mark.parametrize("notes", [(), (DEVICE_NOTE,), (DEVICE_NOTE, OTHER_NOTE)], ids=["none", "one", "two"])
def test_photo_row_with_appended_notes_shows_words_and_ref(tmp_path, notes):
    path, image = _photo(tmp_path, "photo one.png", b"first")
    row = _noted(f"Look at this\n\n[Image attached at: {path}]", [image], *notes)
    assert _shown_both_reads(row) == f"Look at this\n\n@image:`{path}`"


def test_note_inside_the_text_part_after_the_path_line_is_not_shown(tmp_path):
    path, image = _photo(tmp_path, "photo one.png", b"first")
    ask = f"Look at this\n\n[Image attached at: {path}]"
    stamped = _noted(ask, [image])
    stamped["content"][0] = {"type": "text", "text": f"{ask}\n{DEVICE_NOTE}"}
    unstamped = {"role": "user", "content": stamped["content"]}
    for row in (stamped, unstamped):
        assert _shown_both_reads(row) == f"Look at this\n\n@image:`{path}`"


def test_two_photos_show_one_ref_each_in_order(tmp_path):
    first, first_part = _photo(tmp_path, "photo one.png", b"first")
    second, second_part = _photo(tmp_path, "photo two.png", b"second")
    ask = f"Compare these\n\n[Image attached at: {first}]\n[Image attached at: {second}]"
    row = _noted(ask, [first_part, second_part], DEVICE_NOTE)
    assert _shown_both_reads(row) == f"Compare these\n\n@image:`{first}`\n@image:`{second}`"


@pytest.mark.parametrize("ask", ["What do you see in this image?\n\n[Image attached at: {}]", "@image:`{}`"],
                         ids=["native-hint", "persisted-ref"])
def test_photo_without_words_shows_only_the_ref(tmp_path, ask):
    path, image = _photo(tmp_path, "photo one.png", b"first")
    row = _noted(ask.format(path), [image], DEVICE_NOTE)
    assert _shown_both_reads(row) == f"@image:`{path}`"


def test_steer_row_with_a_photo_shows_the_steered_words_and_ref(tmp_path):
    path, image = _photo(tmp_path, "photo one.png", b"first")
    wrapped = format_steer_marker(f"Use this instead\n\n[Image attached at: {path}]").lstrip()
    row = {"role": "user", "display_kind": STEER_DISPLAY_KIND,
           "content": [{"type": "text", "text": wrapped}, image, {"type": "text", "text": DEVICE_NOTE}]}
    assert _shown_both_reads(row) == f"Use this instead\n\n@image:`{path}`"


@pytest.mark.parametrize("damage", ["changed", "removed"])
def test_unverifiable_image_shows_a_placeholder_never_its_data(tmp_path, damage):
    kept, kept_part = _photo(tmp_path, "photo one.png", b"first")
    lost, lost_part = _photo(tmp_path, "photo two.png", b"second")
    ask = f"Compare these\n\n[Image attached at: {kept}]\n[Image attached at: {lost}]"
    if damage == "changed":
        (tmp_path / "photo two.png").write_bytes(b"something else")
    else:
        (tmp_path / "photo two.png").unlink()
    row = _noted(ask, [kept_part, lost_part], DEVICE_NOTE)
    assert _shown_both_reads(row) == f"Compare these\n\n@image:`{kept}`\n[image]"


@pytest.mark.parametrize("inline_images", [True, False])
def test_rest_messages_show_words_and_ref_and_keep_stored_content(tmp_path, inline_images):
    path, image = _photo(tmp_path, "photo one.png", b"first")
    row = _noted(f"Look at this\n\n[Image attached at: {path}]", [image], DEVICE_NOTE)
    stored = copy.deepcopy(row)
    projected, = _project_for_display([row], inline_images=inline_images)
    assert row == stored
    assert projected["display_content"] == f"Look at this\n\n@image:`{path}`"
    assert projected["content"] == (stored["content"] if inline_images else projected["display_content"])


def test_live_turn_and_reload_show_words_and_ref(tmp_path):
    path = str(tmp_path / "photo one.png")
    (tmp_path / "photo one.png").write_bytes(PNG)
    run_message, skipped = build_native_content_parts("Look at this", [path])
    assert not skipped
    db = SessionDB(db_path=tmp_path / "state.db")
    agent = _agent(db)
    agent._client_origin = {"kind": "ios", "label": "Phone", "same_host": False}
    during_turn = []

    def answer(**_kwargs):
        during_turn.extend(server._history_to_messages(agent._session_messages))
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="ok", tool_calls=None), finish_reason="stop")],
            model="test/model", usage=SimpleNamespace(prompt_tokens=5, completion_tokens=2, total_tokens=7))

    agent.client.chat.completions.create.side_effect = answer
    result = agent.run_conversation(
        run_message, persist_user_message=_persist_turn_message("Look at this", [path], run_message))
    reloaded = server._history_to_messages(db.get_messages_as_conversation(agent.session_id))
    finished = server._history_to_messages(result["messages"])

    wire = agent.client.chat.completions.create.call_args.kwargs["messages"][-1]["content"]
    assert "The user is reading on" in str(wire) and "data:image/png;base64," in str(wire)
    for view in (during_turn, finished, reloaded):
        shown = next(m["text"] for m in view if m["role"] == "user")
        assert shown.replace("\n\n", "\n").removesuffix("\n[screenshot]") == f"Look at this\n@image:`{path}`"


@pytest.mark.parametrize("words", ["Look at this", "", "Look at this \n", "What do you see in this image?"],
                         ids=["words", "no-words", "padded", "default-caption-typed"])
def test_stored_row_with_notes_shows_words_and_ref_on_every_reader(tmp_path, words):
    path, _ = _photo(tmp_path, "photo one.png", b"first")
    ask = _build_persist_message_with_image_refs(words, [path])
    content = (f"{words.strip() or 'What do you see in this image?'}\n\n[Image attached at: {path}]\n[screenshot]\n"
               f"{DEVICE_NOTE}\n\n{OTHER_NOTE}")
    row = {"role": "user", "content": content, "display_metadata": {"typed_ask": ask}}
    stored = copy.deepcopy(row)
    assert server._history_to_messages([row])[0]["text"] == ask
    assert _with_authored_text(row)["text"] == ask
    for inline_images in (True, False):
        projected, = _project_for_display([row], inline_images=inline_images)
        assert (projected["display_content"], projected["content"]) == (ask, content)
    assert row == stored


def test_image_with_no_file_stays_inline_without_the_notes(tmp_path):
    _, image = _photo(tmp_path, "photo one.png", b"first")
    row = _noted("Look at this", [image], DEVICE_NOTE)
    assert _history_text(row) == f"Look at this\n{image['image_url']['url']}"
    assert _history_text(row, image_urls=False) == "Look at this\n[image]"


def _history_text(row, **kwargs):
    return server._history_to_messages([row], **kwargs)[0]["text"]
