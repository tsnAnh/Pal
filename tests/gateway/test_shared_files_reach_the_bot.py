"""A file an approved person shares in a chat reaches the bot readably, or the bot is told why in
one plain line. Each case drives the real adapter and the real inbound preparation; only the
platform's network is faked."""

import io
import json
import socket
import zipfile
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from gateway.config import GatewayConfig, Platform, PlatformConfig
from gateway.platforms.base import merge_pending_message_event
from gateway.platforms.event import MessageEvent, MessageType
from gateway.run import GatewayRunner, _build_media_placeholder
from gateway.session import SessionSource
from plugins.platforms.slack.adapter import SlackAdapter

TEAM = "T_TEAM"
TOKEN = "xoxb-test-secret-token"
_NS_S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _zip(parts: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, body in parts.items():
            zf.writestr(name, body)
    return buf.getvalue()


def _xlsx(rows: list[list[str]], sheet: str = "Orders") -> bytes:
    body = "".join(
        f'<row r="{r}">' + "".join(
            f'<c r="{chr(65 + c % 26) if c < 26 else "A" + chr(65 + c % 26)}{r}" t="inlineStr"><is><t>{v}</t></is></c>'
            for c, v in enumerate(row)) + "</row>"
        for r, row in enumerate(rows, 1))
    return _zip({
        "xl/worksheets/sheet1.xml": f'<worksheet xmlns="{_NS_S}"><sheetData>{body}</sheetData></worksheet>',
        "xl/workbook.xml": f'<workbook xmlns="{_NS_S}" xmlns:r="{_NS_R}"><sheets>'
                           f'<sheet name="{sheet}" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                                      f'<Relationship Id="rId1" Type="{_NS_R}/worksheet" Target="worksheets/sheet1.xml"/>'
                                      "</Relationships>"})


def _ods() -> bytes:
    return _zip({
        "mimetype": "application/vnd.oasis.opendocument.spreadsheet",
        "content.xml": '<?xml version="1.0" encoding="UTF-8"?><office:document-content '
                       'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
                       'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
                       'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" office:version="1.2">'
                       '<office:body><office:spreadsheet><table:table table:name="Sheet1"><table:table-row>'
                       '<table:table-cell office:value-type="string"><text:p>ODS-CELL</text:p></table:table-cell>'
                       "</table:table-row></table:table></office:spreadsheet></office:body></office:document-content>",
        "META-INF/manifest.xml": '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"/>'})


def _docx() -> bytes:
    return _zip({"word/document.xml": f'<w:document xmlns:w="{_NS_W}"><w:body><w:p><w:r><w:t>DOCX-LINE</w:t></w:r></w:p>'
                                      "</w:body></w:document>"})


def _pdf() -> bytes:
    stream = b"BT /F1 12 Tf 72 720 Td (PDF-LINE) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % off for off in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)


@pytest.fixture(autouse=True)
def _caches(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr("gateway.platforms.base.DOCUMENT_CACHE_DIR", home / "cache" / "documents")
    monkeypatch.setattr("gateway.platforms.base.IMAGE_CACHE_DIR", home / "cache" / "images", raising=False)
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *a, **kw: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))])


@pytest.fixture
def slack():
    a = SlackAdapter(PlatformConfig(enabled=True, token=TOKEN))
    a._app = MagicMock()
    a._app.client = AsyncMock()
    a._app.client.users_info = AsyncMock(return_value={
        "user": {"is_bot": False, "profile": {"display_name": "Owner"}, "real_name": "Owner"}})
    a._app.client.conversations_replies = AsyncMock(return_value={"ok": True, "messages": []})
    a._bot_user_id = "U_BOT"
    a._running = True
    a.handle_message = AsyncMock()
    return a


@pytest.fixture
def slack_cdn(monkeypatch):
    served: dict[str, httpx.Response] = {}

    def install(name: str, response: httpx.Response) -> None:
        served[name] = response

    def handler(request: httpx.Request) -> httpx.Response:
        return served[request.url.path.rsplit("/", 1)[-1]]

    monkeypatch.setattr(
        "tools.url_safety.create_ssrf_safe_async_client",
        lambda **kwargs: httpx.AsyncClient(**kwargs, transport=httpx.MockTransport(handler), trust_env=False))
    return install


def _file(name: str, mime: str, size: int) -> dict:
    url = f"https://files.slack.com/files-pri/{TEAM}-F1/{name}"
    return {"id": "F1", "name": name, "mimetype": mime, "size": size, "url_private_download": url,
            "url_private": url}


def _dm(files: list[dict], text: str = "", **over) -> dict:
    return {"type": "message", "subtype": "file_share", "text": text, "user": "U_OWNER", "channel": "D1",
            "channel_type": "im", "ts": "1793900000.000100", "team": TEAM, "files": files, **over}


async def _slack_turn(adapter: SlackAdapter, event: dict) -> MessageEvent:
    await adapter._handle_slack_message(event)
    adapter.handle_message.assert_awaited_once()
    return adapter.handle_message.await_args.args[0]


def _runner(platform: Platform) -> GatewayRunner:
    runner = object.__new__(GatewayRunner)
    runner.config = GatewayConfig(platforms={platform: PlatformConfig(enabled=True, token="t")})
    runner.adapters = {}
    runner._session_model_overrides = {}
    return runner


async def _model_reads(event: MessageEvent) -> str:
    return await _runner(event.source.platform)._prepare_inbound_message_text(
        event=event, source=event.source, history=[])


READABLE = [
    ("orders.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
     _xlsx([["Item", "Qty"], ["XLSX-ROW", "3"]]), ("Sheet: Orders", "Item\tQty", "XLSX-ROW\t3")),
    ("book.ods", "application/vnd.oasis.opendocument.spreadsheet", _ods(), ("ODS-CELL",)),
    ("memo.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", _docx(),
     ("DOCX-LINE",)),
    ("report.pdf", "application/pdf", _pdf(), ("PDF-LINE",)),
    ("data.csv", "text/csv", b"item,qty\nCSV-ROW,3\n", ("CSV-ROW,3",)),
    ("data.tsv", "text/tab-separated-values", b"item\tqty\nTSV-ROW\t3\n", ("TSV-ROW\t3",)),
    ("data.json", "application/json", b'{"row": "JSON-ROW"}', ("JSON-ROW",)),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(("name", "mime", "data", "expected"), READABLE, ids=[row[0] for row in READABLE])
async def test_a_shared_document_is_read_without_any_tool(slack, slack_cdn, name, mime, data, expected):
    slack_cdn(name, httpx.Response(200, headers={"content-type": mime}, content=data))

    event = await _slack_turn(slack, _dm([_file(name, mime, len(data))]))
    told = await _model_reads(event)

    for fragment in expected:
        assert fragment in told
    assert "included below" in told
    assert "not inlined" not in told
    from tools.file_tools import read_file_tool
    opened = json.loads(read_file_tool(event.media_urls[0], task_id="shared-file"))
    assert expected[-1].split("\t")[0] in opened["content"]


@pytest.mark.asyncio
async def test_an_unsupported_type_is_saved_and_the_bot_is_told_to_say_so(slack, slack_cdn):
    data = _zip({"a.txt": "zipped"})
    slack_cdn("bundle.zip", httpx.Response(200, headers={"content-type": "application/zip"}, content=data))

    event = await _slack_turn(slack, _dm([_file("bundle.zip", "application/zip", len(data))]))
    told = await _model_reads(event)

    assert event.media_urls[0] in told and "application/zip" in told
    assert "one plain line" in told


@pytest.mark.asyncio
async def test_a_large_sheet_is_cut_and_says_so(slack, slack_cdn):
    data = _xlsx([[f"ROW{r}-COL{c}" for c in range(40)] for r in range(1, 401)])
    slack_cdn("big.xlsx", httpx.Response(200, headers={"content-type": "application/octet-stream"}, content=data))

    event = await _slack_turn(slack, _dm([_file("big.xlsx", "application/octet-stream", len(data))]))
    told = await _model_reads(event)

    assert "ROW1-COL0" in told
    assert "ROW400-COL0" not in told and "ROW1-COL39" not in told
    assert "only part" in told.lower()
    assert len(told) < 45_000


@pytest.mark.asyncio
async def test_a_damaged_document_is_reported_in_a_plain_line(slack, slack_cdn):
    slack_cdn("broken.xlsx", httpx.Response(200, headers={"content-type": "application/octet-stream"},
                                            content=b"not a workbook"))

    event = await _slack_turn(slack, _dm([_file("broken.xlsx", "application/octet-stream", 14)]))
    told = await _model_reads(event)

    assert "couldn't read" in told and "broken.xlsx" in told
    assert "zip" not in told.lower() and "Error" not in told


_HTML = httpx.Response(200, headers={"content-type": "text/html"}, content=b"<html>Sign in</html>")
FAILURES = [
    ("sign-in page, scope missing", "chat:write", _HTML, 10, "files:read"),
    ("sign-in page, scope granted", "chat:write,files:read", _HTML, 10, "isn't allowed"),
    ("forbidden", "chat:write,files:read", httpx.Response(403, json={"error": "missing_scope"}), 10,
     "isn't allowed"),
    ("deleted", "files:read", httpx.Response(404), 10, "no longer available"),
    ("too large", "files:read", _HTML, 25 * 1024 * 1024, "larger than the 20 MB limit"),
    ("unknown size", "files:read", _HTML, 0, "couldn't download"),
]


async def _granted(adapter: SlackAdapter, scopes: str) -> None:
    auth = {"team_id": TEAM, "user_id": "U_BOT", "bot_id": "B1", "user": "bot", "team": "Acme"}
    response = SimpleNamespace(headers={"x-oauth-scopes": scopes}, get=auth.get)
    client = SimpleNamespace(auth_test=AsyncMock(return_value=response), token=TOKEN)
    adapter._new_web_client = lambda *_args: client
    await adapter._authenticate_workspace(TOKEN, None)
    adapter._team_clients[TEAM] = SimpleNamespace(
        token=TOKEN, users_info=adapter._app.client.users_info,
        assistant_threads_setTitle=AsyncMock())


@pytest.mark.asyncio
@pytest.mark.parametrize(("scopes", "response", "size", "line"), [row[1:] for row in FAILURES],
                         ids=[row[0] for row in FAILURES])
@pytest.mark.parametrize("caption", ["", "read this", "!plan read this"])
async def test_a_file_slack_cannot_give_is_explained_once(slack, slack_cdn, scopes, response, size, line, caption):
    await _granted(slack, scopes)
    slack_cdn("orders.xlsx", response)

    event = await _slack_turn(slack, _dm([_file("orders.xlsx", "application/octet-stream", size)], caption))
    told = await _model_reads(event)

    assert told.count(line) == 1 and "orders.xlsx" in told and "one plain line" in told
    for raw in (TOKEN, "403", "404", "missing_scope", "Traceback", "content-type", "files-pri"):
        assert raw not in told
    assert _build_media_placeholder(event)


@pytest.mark.asyncio
async def test_a_file_without_any_link_is_explained(slack):
    bare = {"id": "F1", "name": "orders.xlsx", "mimetype": "application/octet-stream", "size": 10}

    told = await _model_reads(await _slack_turn(slack, _dm([bare])))

    assert "isn't allowed" in told and "orders.xlsx" in told


@pytest.mark.asyncio
async def test_a_missing_file_scope_shows_on_the_connection(slack, monkeypatch):
    published: list[dict] = []
    monkeypatch.setattr("gateway.status.publish_runtime_status", lambda **kw: published.append(kw))

    await _granted(slack, "chat:write")
    slack._mark_connected()

    final = {key: value for update in published for key, value in update.items()}
    assert final["platform_state"] == "connected"
    assert final["error_code"] == "missing_scope" and final["needed_scope"] == "files:read"
    assert "reinstall" in final["error_message"]


@pytest.mark.asyncio
async def test_a_granted_file_scope_leaves_the_connection_clean(slack, monkeypatch):
    published: list[dict] = []
    monkeypatch.setattr("gateway.status.publish_runtime_status", lambda **kw: published.append(kw))

    await _granted(slack, "chat:write,files:read")
    slack._mark_connected()

    final = {key: value for update in published for key, value in update.items()}
    assert final["error_code"] is None


def _thread_root(slack: SlackAdapter, author: str) -> dict:
    root = {"ts": "1793899999.000001", "user": author, "text": "",
            "files": [_file("orders.xlsx", "application/octet-stream", 10)]}
    slack._app.client.conversations_replies = AsyncMock(return_value={"ok": True, "messages": [root]})
    return {"type": "message", "text": "<@U_BOT> read the file above", "user": "U_OWNER", "channel": "C1",
            "channel_type": "channel", "ts": "1793900000.000100", "thread_ts": root["ts"], "team": TEAM}


@pytest.mark.asyncio
@pytest.mark.parametrize(("author", "delivered"), [("U_OWNER", True), ("U_STRANGER", False)])
async def test_a_mention_under_a_shared_file_gets_an_approved_persons_file(slack, slack_cdn, author, delivered):
    data = _xlsx([["ROOT-ROW"]])
    slack_cdn("orders.xlsx", httpx.Response(200, headers={"content-type": "application/octet-stream"}, content=data))
    slack.set_authorization_check(lambda user_id, *_args, **_kw: user_id == "U_OWNER")

    told = await _model_reads(await _slack_turn(slack, _thread_root(slack, author)))

    assert ("ROOT-ROW" in told) is delivered


@pytest.mark.asyncio
@pytest.mark.parametrize("caption", ["", "here is the file"])
async def test_a_file_sent_while_a_question_waits_is_not_swallowed_by_it(slack, slack_cdn, caption):
    from tools import clarify_gateway

    slack_cdn("data.csv", httpx.Response(200, headers={"content-type": "text/csv"}, content=b"a,b\n"))
    event = await _slack_turn(slack, _dm([_file("data.csv", "text/csv", 4)], caption))
    runner = _runner(Platform.SLACK)
    runner._delivery_adapter_for = lambda _source: None
    runner._current_session_run_generation = lambda _key: 7
    session = "agent:main:slack:dm:D1"
    entry = clarify_gateway.register("cl-file", session, "Which file?", None, authority={})
    try:
        assert await runner._hm_clarify_reply(event, event.source, session) is None
        assert entry.response != caption or not caption
        assert event._clarify_superseded == 7
    finally:
        clarify_gateway.clear_session(session)


def test_a_queued_follow_up_keeps_what_was_wrong_with_each_file():
    source = SessionSource(platform=Platform.SLACK, chat_id="D1", chat_type="dm", user_id="U_OWNER")
    first = MessageEvent(text="one", source=source, attachment_notices=["first line"])
    second = MessageEvent(text="", source=source, attachment_notices=["second line"], shares_files=True,
                          message_type=MessageType.DOCUMENT, media_urls=["/cache/doc_a.csv"],
                          media_types=["text/csv"])
    pending: dict = {}

    merge_pending_message_event(pending, "s", first)
    merge_pending_message_event(pending, "s", second)
    queued = GatewayRunner._queued_turn_event(pending["s"], "go", True)

    assert queued.attachment_notices == ["first line", "second line"]
    assert queued.shares_files


def _discord_attachment(name: str, size: int, data: bytes | None):
    async def read():
        if data is None:
            raise RuntimeError("404 asset not found")
        return data

    return SimpleNamespace(filename=name, content_type="application/octet-stream", size=size, read=read,
                           url="https://cdn.discordapp.com/attachments/1/2/blocked")


@pytest.fixture
def discord_adapter(monkeypatch):
    import plugins.platforms.discord.adapter as discord_platform

    class DM:
        id, name = 1, "dm"

    monkeypatch.setattr(discord_platform.discord, "DMChannel", DM, raising=False)
    monkeypatch.setattr(discord_platform.discord, "Thread", type("Thread", (), {}), raising=False)
    monkeypatch.setattr(discord_platform, "is_safe_url", lambda _url: False)
    a = discord_platform.DiscordAdapter(PlatformConfig(enabled=True, token="t"))
    a._client = SimpleNamespace(user=SimpleNamespace(id=999))
    a.handle_message = AsyncMock()
    a.channel_type = DM
    return a


@pytest.mark.asyncio
@pytest.mark.parametrize(("size", "data", "line"), [
    (600 * 1024 * 1024, b"x", "larger than the 32 MB limit"), (10, None, "couldn't download")])
async def test_a_file_discord_cannot_give_is_explained(discord_adapter, size, data, line):
    message = SimpleNamespace(
        id=123, content="", attachments=[_discord_attachment("orders.xlsx", size, data)], mentions=[],
        reference=None, created_at=datetime.now(UTC), channel=discord_adapter.channel_type(),
        author=SimpleNamespace(id=42, display_name="Owner", name="Owner"))

    await discord_adapter._handle_message(message)
    event = discord_adapter.handle_message.await_args.args[0]
    told = await _model_reads(event)

    assert told.count(line) == 1 and "orders.xlsx" in told
    assert "404" not in told and "cdn.discordapp.com" not in told


@pytest.mark.asyncio
async def test_a_telegram_download_failure_never_shows_the_raw_error():
    from plugins.platforms.telegram.adapter import TelegramAdapter

    adapter = TelegramAdapter(PlatformConfig(enabled=True, token="t"))
    message = SimpleNamespace(reply_text=AsyncMock())
    source = SessionSource(platform=Platform.TELEGRAM, chat_id="1", chat_type="dm", user_id="1")
    event = MessageEvent(text="", source=source)

    await adapter._surface_media_cache_failure(message, event, "attachment", RuntimeError("boom"), "orders.xlsx")

    shown = message.reply_text.await_args.args[0]
    assert "orders.xlsx" in shown and "RuntimeError" not in shown
    assert "RuntimeError" not in event.text and "could not be downloaded" in event.text
