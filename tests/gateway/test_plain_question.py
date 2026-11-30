from __future__ import annotations

import unicodedata

import pytest

from gateway.plain_question import PlainQuestion, listed_options, parse_plain_question


@pytest.mark.parametrize("text", [
    "",
    "   \n\n",
    "I deployed the service and the health check passes.",
    "Here is the chart.\nMEDIA:/tmp/chart.png\nShould I send it?",
    "[[audio_as_voice]]\nShould I send it?",
    "Run this:\n```\ncurl -s localhost/health ?\n```",
    "He wrote:\n> Should we ship on Friday?",
    "Why did it break? The cache key ignored the locale. I fixed the key and added a test.",
    "I wondered: why was it slow?\n\nThe index was missing. It is added now.",
    "I fixed the bug.\n\nAnything else?",
    "I fixed the bug. Is there anything else I can help with? 😊",
    "The tokens expire first, then refresh. Does that help?",
    "That is the whole flow. Make sense?",
    "I will do it tonight. Sounds good?",
    "Hi there! How can I help?",
    "Hello! What can I do for you?",
    "Done. Any questions?",
    "It may rain tomorrow, who knows?",
    "So we keep the old name, right?",
    "I will use staging, okay?",
    "Xong rồi nhé. Còn gì nữa không?",
    "Chào bạn! Mình giúp gì cho bạn?",
    "The fix was one line.\n\nWho would have guessed?",
    "Why did it fail?\n1. The cache key\n2. The locale",
    "What changed overnight?\n\n1. The image\n2. The config",
    "Vì sao chỉ staging bị lỗi?\n1. Bộ nhớ đệm\n2. Khóa cũ",
    "Detail line.\n" * 9 + "Should I continue?",
    "x" * 600 + " Should I continue?",
    "Should I continue? I think so.",
])
def test_text_that_does_not_clearly_ask_the_user_is_left_alone(text):
    assert parse_plain_question(text) is None


def test_a_short_trailing_question_keeps_the_explanation_apart():
    text = "The migration is ready.\nIt locks the table for a minute.\n\nShould I run it now?"

    assert parse_plain_question(text) == PlainQuestion(
        context="The migration is ready.\nIt locks the table for a minute.",
        head="Should I run it now?", options=(), recommended=False)


def test_a_question_with_nothing_before_it_has_no_context():
    assert parse_plain_question("What budget should I assume?") == PlainQuestion(
        context="", head="What budget should I assume?", options=(), recommended=False)


def test_numbered_options_after_an_asking_line_become_choices():
    text = "I checked both hosts.\n\nWhere should I deploy?\n\n1. **Staging**\n\n2. `Production`\n"

    assert parse_plain_question(text) == PlainQuestion(
        context="I checked both hosts.", head="Where should I deploy?",
        options=("Staging", "Production"), recommended=False)


def test_options_before_a_pick_line_join_both_asking_lines():
    text = "Two ways to fix it.\n\nPlan:\nA) Patch the cache\nB) Drop the cache\nWhich one?"

    assert parse_plain_question(text) == PlainQuestion(
        context="Two ways to fix it.", head="Plan:\nWhich one?",
        options=("Patch the cache", "Drop the cache"), recommended=False)


def test_a_colon_lead_asks_only_when_it_tells_the_user_to_pick():
    asked = parse_plain_question("Pick one:\n1. Red\n2. Blue")
    told = parse_plain_question("You asked why? Here is what I did:\n1. Built\n2. Tested")

    assert asked is not None and asked.options == ("Red", "Blue") and asked.head == "Pick one:"
    assert told is None


@pytest.mark.parametrize("marked", [
    "Production (recommended)", "Production [Recommended]", "Production - recommended",
    "Production — Recommended.", "**Production** (recommended)", "**Production (recommended)**",
    "Production (khuyến dùng)", "Production (đề xuất)",
    unicodedata.normalize("NFD", "Production (khuyến dùng)"),
])
def test_the_one_recommendation_the_bot_stated_moves_first(marked):
    question = parse_plain_question(f"Where should I deploy?\n1. Staging\n2. {marked}")

    assert question is not None
    assert (question.options, question.recommended) == (("Production", "Staging"), True)


@pytest.mark.parametrize("first, second", [
    ("Staging", "Production"),
    ("Staging (recommended)", "Production (recommended)"),
    ("Staging", "Production (not recommended)"),
    ("Keep the recommended setting", "Change it"),
])
def test_no_single_stated_recommendation_means_none_is_invented(first, second):
    question = parse_plain_question(f"Which should I take?\n1. {first}\n2. {second}")

    assert question is not None
    assert (question.options, question.recommended) == ((first, second), False)


def test_vietnamese_options_are_read():
    question = parse_plain_question("Bạn chọn phương án nào:\n1. Giữ nguyên\n2. Viết lại (khuyến dùng)")

    assert question is not None
    assert (question.options, question.recommended) == (("Viết lại", "Giữ nguyên"), True)


def test_finished_steps_followed_by_a_yes_no_question_are_not_options():
    question = parse_plain_question("1. Built the image\n2. Ran the tests\n\nShall I deploy?")

    assert question == PlainQuestion(
        context="1. Built the image\n2. Ran the tests", head="Shall I deploy?", options=(), recommended=False)


@pytest.mark.parametrize("block", [
    "2. Red\n3. Blue",
    "1. Red\n3. Blue",
    "1. Red\nB) Blue",
    "1. Is it red?\n2. Is it blue?",
    "1. Red\n2. **Red**",
    "\n".join(f"{n}. Choice {n}" for n in range(1, 12)),
    "1. Red\n2. " + "a very long label " * 6,
])
def test_a_list_that_is_not_a_clean_set_of_choices_yields_no_options(block):
    question = parse_plain_question(f"Colors:\n{block}\nWhich one?")

    assert question is None or question.options == ()


@pytest.mark.parametrize("lead", [
    "Where is your preferred host?", "Do you have a favourite?", "Should we ship one of these?",
    "Shall I take one of these?", "Which host?", "Bạn thích cái nào?", "Anh thấy cái nào ổn?",
    "Chị muốn giữ gì?", "Sep thay sao?",
])
def test_a_question_to_the_reader_turns_the_list_below_it_into_choices(lead):
    question = parse_plain_question(f"{lead}\n1. Red\n2. Blue")

    assert question is not None and question.options == ("Red", "Blue") and question.head == lead


def test_a_pick_line_after_the_list_keeps_a_lead_that_asks_nobody():
    question = parse_plain_question("Why did it fail?\n1. Patch it\n2. Drop it\nWhich one?")

    assert question is not None
    assert (question.head, question.options) == ("Why did it fail?\nWhich one?", ("Patch it", "Drop it"))


@pytest.mark.parametrize("question, head", [
    ("Which environment?\n1. Staging\n2. Production", "Which environment?"),
    ("What now?\n\n1. Staging\n\n2. Production", "What now?"),
    ("Pick one:\nA) Staging\nB) Production\nOr name another.", "Pick one:\nOr name another."),
    ("1. Staging\n2. Production\nWhich one?", "Which one?"),
    ("Two hosts are free.\nChoose a host.\n1. Staging\n2. Production",
     "Two hosts are free.\nChoose a host."),
])
def test_an_open_question_that_lists_its_options_yields_them(question, head):
    assert listed_options(question) == PlainQuestion("", head, ("Staging", "Production"), False)


def test_a_marked_option_in_an_open_question_moves_first():
    question = listed_options("Which one?\n1. Staging\n2. Production (recommended)")

    assert question is not None and (question.options, question.recommended) == (("Production", "Staging"), True)


@pytest.mark.parametrize("question", [
    "What title should it have?",
    "Paste the output of these steps:\n1. ls\n2. pwd",
    "1. Staging\n2. Production",
    "Done so far:\n1. Built\n2. Tested\nShall I deploy?",
    "Which one?\n2. Staging\n3. Production",
    "Which one?\n1. Is it red?\n2. Is it blue?",
    "Which one?\n1. Staging\n2. Production\nStaging is cheap.\nProduction is live.",
    "Which line is wrong?\n```\n1. alpha\n2. beta\n```",
    "Which one?\n1. Staging",
])
def test_an_open_question_without_a_clean_set_of_options_stays_open(question):
    assert listed_options(question) is None
