"""Base64 that rides a prompt as text is priced like the provider prices it.

Measured on a live session (provider-reported ``prompt_tokens`` before and after one tool result): an
80,800-char and an 85,536-char JPEG data URL, each flattened into a tool result string, added 75,302 and 79,683
prompt tokens, about 0.93 tokens per char. The bytes/4 estimate priced the same strings at a quarter of that, so
a compaction that kept such a row in its tail landed at 94% of the trigger while the estimate said 45%.
"""

import base64
import hashlib
import json

import pytest

from agent.model_metadata import estimate_messages_tokens_rough, estimate_tokens_rough

MEASURED_TOKENS_PER_CHAR = 75_302 / 80_800


def _jpeg_like_base64(chars: int) -> str:
    seed, out = b"", []
    while sum(map(len, out)) < chars:
        seed = hashlib.sha256(seed + b"x").digest() * 9
        out.append(base64.b64encode(seed).decode("ascii"))
    return "".join(out)[:chars]


def test_a_base64_blob_is_priced_near_one_token_per_char():
    blob = _jpeg_like_base64(80_800)
    estimate = estimate_tokens_rough(blob)
    assert 0.95 * 75_302 <= estimate <= 1.25 * 75_302, estimate


def test_a_flattened_screenshot_tool_row_is_priced_at_what_the_provider_charges():
    data_url = "data:image/jpeg;base64," + _jpeg_like_base64(85_000)
    flattened = json.dumps({"_multimodal": True, "content": [{"type": "image_url", "image_url": {"url": data_url}}]})
    row = {"role": "tool", "tool_call_id": "call_1", "content": f"<untrusted>\n{flattened}\n</untrusted>"}
    estimate = estimate_messages_tokens_rough([row])
    assert estimate >= 0.9 * MEASURED_TOKENS_PER_CHAR * len(row["content"]), estimate


def test_a_blob_inside_non_ascii_text_is_still_priced_per_char():
    blob = _jpeg_like_base64(20_000)
    estimate = estimate_tokens_rough("Ảnh chụp màn hình: " + blob + " xong")
    assert estimate >= 0.9 * MEASURED_TOKENS_PER_CHAR * 20_000


@pytest.mark.parametrize(
    "text",
    [
        "The quick brown fox jumps over the lazy dog. " * 400,
        json.dumps({"output": "ok", "digest": hashlib.sha256(b"a").hexdigest(), "path": "/home/u/.hermes/x"}) * 40,
        "https://example.com/" + "a" * 300 + " tail " * 200,
        "Em đã giao bot Fren chạy phần app trên cloud, không làm test E2E trên máy thật. " * 60,
        "a" * 511,
        "x" * 40_000,
        "abc" * 20_000,
    ],
)
def test_ordinary_text_keeps_the_bytes_over_four_price(text):
    assert estimate_tokens_rough(text) == (len(text.encode("utf-8")) + 3) // 4
