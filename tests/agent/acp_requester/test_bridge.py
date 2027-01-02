"""Failure cases first: consent declined or prompt broken; a replayed offer; an offline hub at the
offer or mid-task; revoke while the agent works; cancel of a hung agent; quota with no owner cap, no
usage meter or no progress; an agent without a permitted adapter; an agent speaking another ACP
version; a patch that changes after approval (takeover); a push target or push rights that change
after approval; a revoked grant at publication. Each failed task keeps a local checkpoint and never
reaches the publisher."""

import threading

import pytest

from agent.acp_requester.bridge import RequesterBridge
from agent.acp_requester.confinement import NetworkPolicy, SeatbeltConfinement
from agent.acp_requester.grants import GrantStore, OfferAuthorizer, ReplayLedger
from agent.acp_requester.models import (
    AgentKind,
    BridgeDenied,
    DenyReason,
    EventKind,
    PauseReason,
    TaskState,
)
from agent.acp_requester.outbox import Outbox
from agent.acp_requester.workspace import GitFailed
from agent.acp_requester.publication import ForgeFacts, PublicationGate
from agent.acp_requester.quota import OwnerCap
from agent.acp_requester.session import AdapterRegistry, AgentLaunch

from tests.waiting import wait_until

from .policy_support import (
    NOW,
    REPO,
    FakeClock,
    ScriptedPrompt,
    make_grant,
    signed_offer,
)
from .session_support import (
    Background,
    PassthroughConfinement,
    fake_launch,
    interpreter_read_paths,
    make_repo,
)

PUSH_URL = "https://github.com/example/widgets.git"


class Forge:
    def __init__(self):
        self.facts_now = ForgeFacts(
            "4242", "github.com/example/widgets", PUSH_URL, True
        )

    def facts(self, repo):
        return self.facts_now


class Meter:
    def spent_units(self, task_id):
        return 1.0


class Env:
    def __init__(
        self,
        tmp_path,
        mode,
        confinement,
        cap=None,
        usage=None,
        network=NetworkPolicy.NONE,
        accept=False,
    ):
        self.tmp_path = tmp_path
        self.clock = FakeClock()
        self.online = True
        self.prompt = ScriptedPrompt()
        self.forge = Forge()
        self.grant = make_grant()
        self.store = GrantStore(tmp_path / "grants.json")
        self.store.add(self.grant)
        self.outbox = Outbox(tmp_path / "outbox.jsonl")
        launch = fake_launch(mode)
        entry = AgentLaunch(
            AgentKind.CODEX, launch.argv, launch.env_allow, interpreter_read_paths()
        )
        self.bridge = RequesterBridge(
            authorizer=OfferAuthorizer(
                self.store, ReplayLedger(tmp_path / "ledger.json"), self.clock
            ),
            store=self.store,
            prompt=self.prompt,
            outbox=self.outbox,
            gate=PublicationGate(self.forge, self.store, self.prompt),
            confinement=confinement,
            registry=AdapterRegistry({AgentKind.CODEX: entry}),
            checkouts={REPO: make_repo(tmp_path / "repo")},
            workspace_root=tmp_path / "root",
            is_online=lambda: self.online,
            clock=self.clock,
            owner_cap=cap,
            usage=usage,
            network=network,
            accept_unpinned_egress=accept,
        )
        self.published = []

    def offer(self, **overrides):
        return signed_offer(self.grant, **overrides)

    def start(self, **overrides):
        return self.bridge.handle_offer(self.offer(**overrides))

    def publish(self, run):
        self.bridge.publish(
            run, lambda ticket, patch: self.published.append((ticket, patch))
        )

    def events(self, run):
        return [e.kind for e in self.outbox.pending() if e.task_id == run.task_id]

    def checkpoints(self, run):
        return sorted(p.name for p in run.workspace.checkpoints.glob("*.patch"))


@pytest.fixture
def make_env(tmp_path):
    return lambda mode="normal", **kw: Env(
        tmp_path, mode, PassthroughConfinement(), **kw
    )


def wait_running(run):
    wait_until(
        lambda: run.session is not None and not run.session._idle.is_set(), timeout=10
    )


def test_happy_path_reviews_then_publishes_the_exact_patch(make_env):
    env = make_env()
    run = env.start()
    assert env.bridge.run(run) is TaskState.READY_FOR_REVIEW
    assert "final.patch" in env.checkpoints(run)
    env.bridge.request_review(run)
    env.publish(run)
    assert run.state is TaskState.PUBLISHED
    ((ticket, patch),) = env.published
    assert patch and ticket.push_url == PUSH_URL
    assert EventKind.DIFF_READY in env.events(run)
    assert not run.workspace.work.exists()


def test_declined_consent_denies_without_creating_a_workspace(make_env):
    env = make_env()
    env.prompt.answer = False
    with pytest.raises(BridgeDenied) as denied:
        env.start()
    assert denied.value.reason is DenyReason.CONSENT_DECLINED
    assert not (env.tmp_path / "root").exists()
    assert EventKind.DENIED in env.events(type("R", (), {"task_id": "o1"}))


def test_broken_prompt_fails_closed(make_env):
    env = make_env()
    env.prompt.raises = True
    with pytest.raises(BridgeDenied) as denied:
        env.start()
    assert denied.value.reason is DenyReason.CONSENT_DECLINED


def test_replayed_offer_is_denied(make_env):
    env = make_env()
    raw = env.offer()
    env.bridge.handle_offer(raw)
    with pytest.raises(BridgeDenied) as denied:
        env.bridge.handle_offer(raw)
    assert denied.value.reason is DenyReason.REPLAYED


def test_every_new_task_asks_again(make_env):
    env = make_env()
    env.start()
    env.start(offer_id="o2", nonce="n2")
    assert len(env.prompt.seen) == 2


def test_offline_hub_denies_a_new_offer_and_pauses_a_running_task(make_env):
    env = make_env()
    env.online = False
    with pytest.raises(BridgeDenied) as denied:
        env.start()
    assert denied.value.reason is DenyReason.OFFLINE
    env.online = True
    run = env.start(offer_id="o2", nonce="n2")
    env.online = False
    assert env.bridge.run(run) is TaskState.PAUSED
    assert run.pause_reason is PauseReason.OFFLINE
    env.online = True
    assert env.bridge.resume(run) is TaskState.READY_FOR_REVIEW


def test_connection_lost_mid_task_pauses_and_keeps_a_checkpoint(make_env):
    env = make_env("hang")
    run = env.start()
    worker = Background(lambda: env.bridge.run(run))
    wait_running(run)
    env.bridge.connection_lost(run)
    worker.join()
    assert run.state is TaskState.PAUSED and run.pause_reason is PauseReason.OFFLINE
    assert env.checkpoints(run)


def test_revoke_stops_a_running_task_and_keeps_only_a_local_checkpoint(make_env):
    env = make_env("hang")
    run = env.start()
    worker = Background(lambda: env.bridge.run(run))
    wait_running(run)
    env.bridge.revoke(env.grant.grant_id)
    worker.join()
    assert run.state is TaskState.REVOKED
    assert env.checkpoints(run)
    with pytest.raises(BridgeDenied) as denied:
        env.start(offer_id="o2", nonce="n2")
    assert denied.value.reason is DenyReason.REVOKED


def test_cancel_of_a_hung_agent(make_env):
    env = make_env("hang")
    run = env.start()
    worker = Background(lambda: env.bridge.run(run))
    wait_running(run)
    env.bridge.cancel(run)
    worker.join()
    assert run.state is TaskState.CANCELLED
    assert env.checkpoints(run)


@pytest.mark.parametrize(
    "cap,usage", [(None, Meter()), (OwnerCap(100.0), None), (OwnerCap(100.0), Meter())]
)
def test_quota_waits_unless_cap_meter_and_progress_all_exist(make_env, cap, usage):
    env = make_env("quota_error", cap=cap, usage=usage)
    run = env.start()
    assert env.bridge.run(run) is TaskState.PAUSED
    assert run.pause_reason is PauseReason.QUOTA
    assert "quota.patch" in env.checkpoints(run)
    assert EventKind.QUOTA_PAUSED in env.events(run)


def test_agent_without_a_permitted_adapter_is_denied_never_replaced(make_env):
    env = make_env()
    with pytest.raises(BridgeDenied) as denied:
        env.start(agent="claude")
    assert denied.value.reason is DenyReason.UNSUPPORTED_AGENT


def test_other_protocol_version_pauses_as_unsupported(make_env):
    env = make_env("protocol2")
    run = env.start()
    assert env.bridge.run(run) is TaskState.PAUSED
    assert run.pause_reason is PauseReason.UNSUPPORTED


def test_crash_fails_the_task_and_keeps_the_checkpoint(make_env):
    env = make_env("crash")
    run = env.start()
    assert env.bridge.run(run) is TaskState.FAILED
    assert env.checkpoints(run)


def test_changed_patch_after_takeover_voids_the_approval(make_env):
    env = make_env()
    run = env.start()
    env.bridge.run(run)
    env.bridge.request_review(run)
    (run.workspace.work / "seed.txt").write_text("edited by the requester\n")
    with pytest.raises(BridgeDenied) as denied:
        env.publish(run)
    assert denied.value.reason is DenyReason.APPROVAL_INVALIDATED
    assert run.state is TaskState.READY_FOR_REVIEW and not env.published
    env.bridge.request_review(run)
    env.publish(run)
    assert len(env.published) == 1


def test_unchanged_patch_after_takeover_keeps_the_approval(make_env):
    env = make_env()
    run = env.start()
    env.bridge.run(run)
    env.bridge.request_review(run)
    env.publish(run)
    assert run.state is TaskState.PUBLISHED


@pytest.mark.parametrize(
    "facts,reason",
    [
        (
            ForgeFacts(
                "4242",
                "github.com/example/widgets",
                "https://github.com/fork/widgets.git",
                True,
            ),
            DenyReason.PUSH_TARGET_CHANGED,
        ),
        (
            ForgeFacts("4242", "github.com/example/widgets", PUSH_URL, False),
            DenyReason.NO_PUSH_RIGHTS,
        ),
        (
            ForgeFacts("9999", "github.com/example/widgets", PUSH_URL, True),
            DenyReason.REPO_CHANGED,
        ),
    ],
)
def test_forge_changes_after_approval_block_publication(make_env, facts, reason):
    env = make_env()
    run = env.start()
    env.bridge.run(run)
    env.bridge.request_review(run)
    env.forge.facts_now = facts
    with pytest.raises(BridgeDenied) as denied:
        env.publish(run)
    assert denied.value.reason is reason and not env.published


def test_revoked_grant_blocks_publication(make_env):
    env = make_env()
    run = env.start()
    env.bridge.run(run)
    env.bridge.request_review(run)
    env.store.revoke(env.grant.grant_id, NOW)
    with pytest.raises(BridgeDenied) as denied:
        env.publish(run)
    assert denied.value.reason is DenyReason.REVOKED
    assert run.state is TaskState.REVOKED and not env.published


def test_declined_review_never_approves(make_env):
    env = make_env()
    run = env.start()
    env.bridge.run(run)
    env.prompt.answer = False
    with pytest.raises(BridgeDenied) as denied:
        env.bridge.request_review(run)
    assert denied.value.reason is DenyReason.CONSENT_DECLINED
    with pytest.raises(BridgeDenied) as missing:
        env.publish(run)
    assert missing.value.reason is DenyReason.APPROVAL_MISSING and not env.published


@pytest.mark.platforms("macos")
def test_full_task_under_the_real_sandbox(tmp_path):
    env = Env(tmp_path, "normal", SeatbeltConfinement())
    run = env.start()
    assert env.bridge.run(run) is TaskState.READY_FOR_REVIEW
    env.bridge.request_review(run)
    env.publish(run)
    assert run.state is TaskState.PUBLISHED


class GatedConfinement(PassthroughConfinement):
    def __init__(self):
        self.reached = threading.Event()
        self.release = threading.Event()

    def wrap(self, argv, policy):
        self.reached.set()
        assert self.release.wait(10)
        return super().wrap(argv, policy)


def test_cancel_during_startup_stops_before_the_agent_is_prompted(tmp_path):
    gate = GatedConfinement()
    env = Env(tmp_path, "normal", gate)
    run = env.start()
    worker = Background(lambda: env.bridge.run(run))
    assert gate.reached.wait(10)
    canceller = Background(lambda: env.bridge.cancel(run))
    gate.release.set()
    worker.join()
    canceller.join()
    assert run.state is TaskState.CANCELLED and run.session is None
    assert not list((tmp_path / "root").glob("*/work/out.txt"))


def test_checkpoint_failure_still_fails_the_task_and_closes_the_agent(
    make_env, monkeypatch
):
    env = make_env("normal")
    run = env.start()
    closed = []

    def broken_snapshot():
        raise GitFailed("diff", "synthetic failure")

    monkeypatch.setattr(run.workspace, "snapshot", broken_snapshot)
    original_close = env.bridge._close_session
    monkeypatch.setattr(
        env.bridge,
        "_close_session",
        lambda r: (closed.append(r.session), original_close(r)),
    )
    assert env.bridge.run(run) is TaskState.FAILED
    assert any(session is not None for session in closed) and run.session is None


def test_unpinned_https_egress_needs_an_explicit_opt_in(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    https = NetworkPolicy.HTTPS_ONLY
    with pytest.raises(ValueError):
        Env(tmp_path / "a", "normal", PassthroughConfinement(), network=https)
    Env(tmp_path / "b", "normal", PassthroughConfinement(), network=https, accept=True)


@pytest.mark.parametrize(
    "field,value",
    [("prompt", "a\x1eb"), ("title", "a\x1fb"), ("issued_at", float("nan"))],
)
def test_ambiguous_or_non_finite_offer_fields_are_malformed(make_env, field, value):
    env = make_env()
    with pytest.raises(BridgeDenied) as denied:
        env.start(**{field: value})
    assert denied.value.reason is DenyReason.MALFORMED


def test_forged_offers_do_not_write_into_a_tasks_event_stream(make_env):
    env = make_env()
    run = env.start()
    forged = env.offer(offer_id=run.task_id, nonce="n9")
    forged["mac"] = "0" * 64
    with pytest.raises(BridgeDenied):
        env.bridge.handle_offer(forged)
    assert EventKind.DENIED not in env.events(run)


def test_run_refuses_a_task_that_is_not_running(make_env):
    env = make_env("hang")
    run = env.start()
    env.bridge.connection_lost(run)
    assert run.state is TaskState.PAUSED
    with pytest.raises(BridgeDenied):
        env.bridge.run(run)
