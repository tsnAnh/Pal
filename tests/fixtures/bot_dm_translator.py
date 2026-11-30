from types import SimpleNamespace

import pytest

VIETNAMESE_PROSE = "Em đã cập nhật xong mockup theo chỉnh sửa của anh, chữ nhỏ hơn một bậc và không có nền."
ENGLISH_PROSE = "The mockup now follows both edits: smaller type and an icon without a background."
VIETNAMESE_LEAD = "Em gửi đoạn này để anh kiểm tra:"
ENGLISH_LEAD = "Please check this for me:"
GLOSSARY = {VIETNAMESE_PROSE: ENGLISH_PROSE, VIETNAMESE_LEAD: ENGLISH_LEAD}
MARKER = "[translated to English by the gateway from {}]"
FAILED = "[translation failed; original delivered]"


def in_english(document):
    for foreign, english in GLOSSARY.items():
        document = document.replace(foreign, english)
    return document


def provider_down(_document):
    raise ConnectionError(f"provider down for {VIETNAMESE_PROSE}")


class FakeTranslator:
    def __init__(self):
        self.calls = []
        self.answer = lambda document: f"<translation>{in_english(document)}</translation>"
        self.finish_reason = "stop"
        self.gate = None

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        if self.gate is not None:
            self.gate.wait(30)
        content = self.answer(kwargs["messages"][-1]["content"])
        message = SimpleNamespace(content=content, reasoning_content="<translation>from reasoning</translation>")
        return SimpleNamespace(choices=[SimpleNamespace(finish_reason=self.finish_reason, message=message)])

    @property
    def documents(self):
        return [call["messages"][-1]["content"] for call in self.calls]


@pytest.fixture
def translator(monkeypatch):
    fake = FakeTranslator()
    monkeypatch.setattr("agent.auxiliary_client.call_llm", fake)
    return fake
