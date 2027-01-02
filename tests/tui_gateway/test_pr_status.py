from __future__ import annotations

import json
from pathlib import Path

import pytest

from hermes_cli.profiles import create_profile, get_profile_dir
from hermes_state import SessionDB
from tui_gateway import server
from tui_gateway.contracts import METHODS
from tui_gateway.pr_status import board as board_module
from tui_gateway.pr_status import delivery_log_home, delivery_path, note_delivery

REPO = "vidu-cuahang/ung-dung-ban-hang"
HEAD = "a1b2c3d4"
PULL = f"/repos/{REPO}/pulls/7"
CHECKS = f"/repos/{REPO}/commits/{HEAD}/check-runs?per_page=100"
JOB = f"/repos/{REPO}/actions/jobs/555"
URL = f"https://github.com/{REPO}/pull/7"
CHAT = "chat-1"


def http(status: int, body: object = None, **headers: str) -> bytes:
    lines = [f"HTTP/2.0 {status} x", *(f"{k.replace('_', '-')}: {v}" for k, v in headers.items())]
    return ("\r\n".join(lines) + "\r\n\r\n" + ("" if body is None else json.dumps(body))).encode()


def pull(**extra) -> bytes:
    body = {"title": "Thêm giỏ hàng", "state": "open", "draft": False, "merged": False, "user": {"login": "linh-vidu"},
            "head": {"sha": HEAD, "ref": "tinh-nang/gio-hang"}, "base": {"ref": "main"}, "additions": 12,
            "deletions": 3, "changed_files": 2, "merged_at": None, "closed_at": None, **extra}
    return http(200, body)


def check(run_id: int, conclusion: str | None, *, status: str = "completed", job: int | None = None) -> dict:
    url = f"https://github.com/{REPO}/actions/runs/9/job/{job}" if job else "https://ci.example/9"
    return {"id": run_id, "name": f"kiem-thu-{run_id}", "status": status, "conclusion": conclusion, "details_url": url}


def checks(*runs: dict) -> bytes:
    return http(200, {"total_count": len(runs), "check_runs": list(runs)})


class FakeGh:
    def __init__(self) -> None:
        self.routes: dict[str, bytes] = {PULL: pull(), CHECKS: checks(check(1, "success"))}
        self.paths: list[str] = []
        self.logins: list[str] = []
        self.shut_out: set[str] = set()

    def __call__(self, argv, *, env, deadline, **_) -> bytes:
        assert argv[:3] == ["gh", "api", "-i"]
        path = argv[argv.index("github.com") + 1]
        login = env.get("GH_CONFIG_DIR", "")
        self.paths.append(path)
        self.logins.append(login)
        if login in self.shut_out:
            return http(404, {"message": "Not Found"})
        return self.routes.get(path) or http(404, {"message": "Not Found"})


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


class Peer:
    def __init__(self, home: Path) -> None:
        self.skin_home = str(home.resolve())
        self.frames: list[dict] = []

    def write(self, obj: dict) -> bool:
        self.frames.append(obj["params"])
        return True


class Bot:
    def __init__(self, name: str) -> None:
        self.name = name
        self.home = Path(get_profile_dir(name))
        self.peer = Peer(self.home)
        self.db = SessionDB(self.home / "state.db")
        self.db.create_session(CHAT, "cli")

    @property
    def login(self) -> str:
        return str(self.home / "gh")

    def say(self, content: str, role: str = "assistant") -> None:
        self.db.append_message(CHAT, role, content, tool_call_id="call-1" if role == "tool" else None)


class World:
    def __init__(self, home: Path, monkeypatch) -> None:
        self.home = home
        self.gh, self.clock, self.peer = FakeGh(), Clock(), Peer(home)
        self.ready = True
        self.db = SessionDB(home / "state.db")
        self.db.create_session(CHAT, "cli")
        self.bots: list[Bot] = []
        monkeypatch.setattr(server, "_live_transports", {self.peer})
        monkeypatch.setattr(board_module, "run_cli", self.gh)
        monkeypatch.setattr(board_module, "gh_ready", lambda _home: self.ready)
        self.timers: list = []
        self.board = board_module.Board(server._pr_status_connected, server._pr_status_changed, clock=self.clock,
                                        schedule=lambda _delay, run: self.timers.append(run))
        monkeypatch.setattr(board_module, "_board", self.board)

    def say(self, content: str, role: str = "assistant") -> None:
        self.db.append_message(CHAT, role, content, tool_call_id="call-1" if role == "tool" else None)

    def add_bot(self, name: str) -> Bot:
        create_profile(name, no_alias=True, no_skills=True)
        bot = Bot(name)
        self.bots.append(bot)
        server._live_transports.add(bot.peer)
        return bot

    def call(self, profile: str = "scout", **params) -> dict:
        return server._methods["pr.status.list"](1, {"profile": profile, "session_id": CHAT, **params})

    def list(self, profile: str = "scout") -> dict:
        response = self.call(profile)
        assert "error" not in response, response.get("error")
        return METHODS["pr.status.list"].result.model_validate(response["result"]).model_dump(mode="json")

    def item(self) -> dict:
        [item] = self.list()["items"]
        return item

    def deliver(self, event: str, payload: dict) -> None:
        note_delivery(delivery_log_home(), event, payload)

    def settle(self) -> list[dict]:
        peers = [self.peer, *(bot.peer for bot in self.bots)]
        for peer in peers:
            peer.frames.clear()
        self.board.watch()
        while self.timers:
            self.timers.pop()()
        return [frame["payload"] for peer in peers for frame in peer.frames if frame["type"] == "pr.status.changed"]


@pytest.fixture
def world(tmp_path, monkeypatch):
    launch = tmp_path / ".hermes"
    launch.mkdir()
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("HERMES_HOME", str(launch))
    monkeypatch.setattr(server, "_hermes_home", launch)
    create_profile("scout", no_alias=True, no_skills=True)
    world = World(Path(get_profile_dir("scout")), monkeypatch)
    world.say(f"Đã mở {URL}.")
    yield world
    world.db.close()
    for bot in world.bots:
        bot.db.close()


def test_an_open_pull_request_with_passing_checks(world):
    answer = world.list()
    [item] = answer["items"]
    assert (item["state"], item["repo"], item["number"], item["author"]) == ("open", REPO, 7, "linh-vidu")
    assert item["checks"]["complete"] and [run["result"] for run in item["checks"]["runs"]] == ["passed"]
    assert answer["fetched_at"]


def test_a_failed_actions_job_names_its_step_and_log(world):
    world.gh.routes[CHECKS] = checks(check(1, "failure", job=555))
    world.gh.routes[JOB] = http(200, {"status": "completed", "steps": [
        {"name": "Cài đặt", "conclusion": "success"}, {"name": "Chạy kiểm thử", "conclusion": "failure"}]})
    [run] = world.item()["checks"]["runs"]
    assert (run["result"], run["name"], run["step"], run["log_ref"]) == ("failed", "kiem-thu-1", "Chạy kiểm thử", "555")


@pytest.mark.parametrize(("conclusion", "status", "result"), [
    (None, "in_progress", "running"), ("cancelled", "completed", "unknown"), ("a_new_value", "completed", "unknown"),
    ("neutral", "completed", "neutral"), ("skipped", "completed", "skipped"), ("timed_out", "completed", "failed")])
def test_only_success_reads_as_passed(world, conclusion, status, result):
    world.gh.routes[CHECKS] = checks(check(1, conclusion, status=status))
    assert world.item()["checks"]["runs"][0]["result"] == result


@pytest.mark.parametrize(("extra", "state"), [
    ({"draft": True}, "draft"), ({"state": "closed", "merged": True}, "merged"), ({"state": "closed"}, "closed")])
def test_the_state_of_the_pull_request(world, extra, state):
    world.gh.routes[PULL] = pull(**extra)
    assert world.item()["state"] == state


def test_unreadable_checks_are_incomplete_never_passed(world):
    world.gh.routes[CHECKS] = http(500, {"message": "boom"})
    assert world.item()["checks"] == {
        "repo": REPO, "head_sha": HEAD, "access": "granted", "complete": False, "runs": []}


def test_a_login_that_may_not_read_checks_is_denied(world):
    world.gh.routes[CHECKS] = http(403, {"message": "Resource not accessible"})
    item = world.item()
    assert item["access"] == "granted" and item["checks"]["access"] == "denied" and item["checks"]["runs"] == []


@pytest.mark.parametrize("status", [404, 403])
def test_a_lost_pull_request_keeps_only_its_link(world, status):
    world.item()
    world.gh.routes[PULL] = http(status, {"message": "no"})
    world.clock.now += 21
    item = world.item()
    assert {key: value for key, value in item.items() if value is not None} == {"url": URL, "access": "revoked"}


def test_a_rate_limit_keeps_what_was_read_and_does_not_revoke(world):
    first = world.item()
    world.gh.routes[PULL] = http(403, {"message": "limit"}, x_ratelimit_remaining="0")
    world.clock.now += 21
    item = world.item()
    assert item["access"] == "granted" and item["title"] == first["title"] and item["checks"]["complete"] is False


@pytest.mark.parametrize("refusal", ["not_ready", "login_refused"])
def test_an_unusable_github_login_answers_its_code(world, refusal):
    if refusal == "not_ready":
        world.ready = False
    else:
        world.gh.routes[PULL] = http(401, {"message": "Bad credentials"})
    assert world.call()["error"] == {"code": 4180, "message": "GitHub is not connected for this bot"}


def test_a_missing_session_id_is_refused(world):
    assert world.call(session_id="")["error"]["code"] == 4002


def test_links_come_from_assistant_messages_newest_first_without_repeats(world):
    world.say("https://github.com/vidu-cuahang/nguoi-dung-dan/pull/1", "user")
    world.say("https://github.com/vidu-cuahang/cong-cu/pull/2", "tool")
    world.say(f"Xem ({URL}/files#diff) và https://github.com/{REPO}/pull/8, nhé")
    assert [item["url"] for item in world.list()["items"]] == [f"https://github.com/{REPO}/pull/8", URL]


def test_at_most_twenty_pull_requests_are_listed(world):
    world.say(" ".join(f"https://github.com/{REPO}/pull/{n}" for n in range(100, 130)))
    assert [item["url"] for item in world.list()["items"]] == [f"https://github.com/{REPO}/pull/{n}" for n in range(129, 109, -1)]


def check_run(repo: str = REPO, sha: str = HEAD, numbers: tuple[int, ...] = (7,)) -> dict:
    return {"repository": {"full_name": repo},
            "check_run": {"head_sha": sha, "pull_requests": [{"number": n} for n in numbers]}}


CHANGED = [{"profile": "scout", "session_id": CHAT}]


def test_a_matching_delivery_reads_once_and_announces_once(world):
    world.list()
    world.gh.paths.clear()
    world.gh.routes[CHECKS] = checks(check(1, "failure"))
    world.deliver("check_run", check_run())
    assert world.settle() == CHANGED
    assert world.gh.paths == [PULL, CHECKS]


def test_a_burst_of_check_deliveries_is_one_read(world):
    world.list()
    world.gh.paths.clear()
    for _ in range(5):
        world.deliver("check_run", check_run())
        world.board.watch()
    assert len(world.timers) == 1
    world.settle()
    assert world.gh.paths == [PULL, CHECKS]


@pytest.mark.parametrize("delivery", [
    ("check_run", check_run(repo="vidu-cuahang/tai-lieu")),
    ("check_run", check_run(sha="ffffffff", numbers=(8,))),
    ("issues", {"repository": {"full_name": REPO}, "issue": {"number": 7}}),
])
def test_an_unrelated_delivery_reads_nothing_and_announces_nothing(world, delivery):
    world.list()
    world.gh.paths.clear()
    world.deliver(*delivery)
    assert world.settle() == [] and world.gh.paths == []


def test_a_delivery_matched_by_head_commit_alone_is_read(world):
    world.list()
    world.gh.paths.clear()
    world.deliver("check_suite", {"repository": {"full_name": REPO}, "check_suite": {"head_sha": HEAD, "pull_requests": []}})
    world.settle()
    assert world.gh.paths == [PULL, CHECKS]


def test_without_a_delivery_github_is_not_read_again(world):
    world.list()
    world.gh.paths.clear()
    world.clock.now += 24 * 3600 - 1
    assert world.settle() == [] and world.gh.paths == []


def test_a_new_link_is_read_and_announced(world):
    world.list()
    world.gh.routes[f"/repos/{REPO}/pulls/8"] = pull()
    world.say(f"https://github.com/{REPO}/pull/8")
    assert world.settle() == CHANGED
    assert [item["url"] for item in world.list()["items"]] == [f"https://github.com/{REPO}/pull/8", URL]


def test_a_repository_whose_deliveries_never_arrive_is_not_live(world):
    assert world.list()["live"] is False
    world.deliver("pull_request", {"repository": {"full_name": REPO}, "pull_request": {"number": 7, "head": {"sha": HEAD}}})
    world.clock.now += 21
    assert world.list()["live"] is True


def test_a_profile_without_a_connected_client_is_not_read(world):
    world.list()
    world.gh.paths.clear()
    server._live_transports.clear()
    world.deliver("check_run", check_run())
    assert world.settle() == [] and world.gh.paths == []


def test_a_delivery_on_another_bots_route_updates_this_chat_and_makes_it_live(world):
    atlas = world.add_bot("atlas")
    atlas.say(f"Bản sửa ở {URL}.")
    assert world.list("atlas")["live"] is False
    world.gh.paths.clear()
    world.gh.logins.clear()
    world.gh.routes[CHECKS] = checks(check(1, "failure"))
    world.deliver("check_run", check_run())
    assert world.settle() == [{"profile": "atlas", "session_id": CHAT}]
    assert world.gh.paths == [PULL, CHECKS] and set(world.gh.logins) == {atlas.login}
    world.clock.now += 21
    answer = world.list("atlas")
    assert answer["live"] is True and answer["items"][0]["checks"]["runs"][0]["result"] == "failed"
    assert not delivery_path(atlas.home).exists() and not delivery_path(world.home).exists()


def test_a_bot_whose_login_cannot_read_the_repository_still_sees_only_the_link(world):
    world.list()
    atlas = world.add_bot("atlas")
    atlas.say(f"Bản sửa ở {URL}.")
    world.gh.shut_out.add(atlas.login)
    only_link = {"url": URL, "access": "revoked"}
    assert [{k: v for k, v in item.items() if v is not None} for item in world.list("atlas")["items"]] == [only_link]
    world.gh.routes[CHECKS] = checks(check(1, "failure"))
    world.deliver("check_run", check_run())
    assert world.settle() == CHANGED
    world.clock.now += 21
    assert [{k: v for k, v in item.items() if v is not None} for item in world.list("atlas")["items"]] == [only_link]


def test_a_delivery_for_a_pull_request_no_chat_mentions_reads_nothing(world):
    world.list()
    world.add_bot("atlas").say("Chưa có pull request nào.")
    world.list("atlas")
    world.gh.paths.clear()
    world.deliver("pull_request", {"repository": {"full_name": REPO}, "pull_request": {"number": 9, "head": {"sha": "ffffffff"}}})
    assert world.settle() == [] and world.gh.paths == []
