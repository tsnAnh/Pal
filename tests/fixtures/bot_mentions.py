import textwrap
import threading
from pathlib import Path

from tools import bot_live_delivery as mailbox
from bots import dm_delivery as bot_mode_dm
from bots import roster_probe as bot_mode_probe


class FakeAuthority:
    def __init__(self):
        self.calls = []
        self.records = {}
        self.failure = None

    def __call__(self, home, params):
        target = str(Path(home).resolve())
        self.calls.append((Path(target).name, dict(params)))
        if self.failure is not None:
            raise self.failure
        record = self.records.get((target, params["id"]))
        if record is None:
            record = self.records[(target, params["id"])] = dict(
                status="queued", delivery_id=params["id"], profile_home=target, session_id="chat",
                reply="", message=params["message"], author=params.get("author"))
        elif record["message"] != params["message"] or record["author"] != params.get("author"):
            raise ValueError("admission_conflict")
        return {key: record[key] for key in ("status", "delivery_id", "profile_home", "session_id", "reply")}


class MentionEnv:
    def __init__(self, home, authority, waits):
        self.home, self.authority, self.waits = home, authority, waits

    def delivered_to(self, bot):
        return [params for name, params in self.authority.calls if name == bot]


def add_bot_profiles(home, names):
    for name in names:
        profile = Path(home) / "profiles" / name
        profile.mkdir(parents=True)
        (profile / "profile.yaml").write_text(
            textwrap.dedent("""\
                ui_meta:
                  hermes-bots:
                    shape: cloud
                """), encoding="utf-8")


def install_fakes(monkeypatch, home):
    bot_mode_probe._reset_cache_for_tests()
    authority, waits, release = FakeAuthority(), [], threading.Event()
    monkeypatch.setattr(mailbox, "authority_delivery", authority)
    monkeypatch.setattr(mailbox, "find_canonical_live_owner", lambda profile_home: dict(
        profile_home=str(Path(profile_home).resolve()), session_id="chat", canonical=True,
        lease_id="authority-1", live_session_id="chat"))

    def outcome(target_home, delivery, **kwargs):
        waits.append((target_home, delivery, kwargs))
        release.wait(30)

    monkeypatch.setattr(bot_mode_dm, "live_delivery_outcome", outcome)
    return MentionEnv(Path(home), authority, waits), release
