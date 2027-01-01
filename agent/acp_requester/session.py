"""One confined ACP v1 agent session: requester-local launch data, the permission policy, and the
client side of the protocol (initialize, prompt, cancel, fs)."""

from __future__ import annotations

import shutil
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from enum import Enum
from pathlib import Path
from types import MappingProxyType, TracebackType
from typing import Any

from agent.acp_requester.confinement import Confinement, NetworkPolicy, SandboxPolicy
from agent.acp_requester.models import AgentKind, BridgeDenied, DenyReason
from agent.acp_requester.wire import AgentProcess, RpcMethodError
from agent.acp_requester.workspace import DEFAULT_PATH, SessionWorkspace
from agent.acp_requester.workspace_fs import WorkspaceFiles, has_git_component

PROTOCOL_VERSION = 1
DEFAULT_REQUEST_TIMEOUT = 120.0
DEFAULT_CANCEL_GRACE = 5.0
MAX_PLAN_ENTRIES = 100
MAX_PLAN_TEXT = 500
_METHOD_NOT_FOUND = -32601
_INVALID_PARAMS = -32602
_CANCELLED = {"outcome": {"outcome": "cancelled"}}
_AUTO_DECIDED_KINDS = frozenset({"read", "edit"})


@dataclass(frozen=True)
class AgentLaunch:
    kind: AgentKind
    argv: tuple[str, ...]
    env_allow: Mapping[str, str] = field(default_factory=dict)
    read_paths: tuple[Path, ...] = ()


def default_launches() -> Mapping[AgentKind, AgentLaunch]:
    return MappingProxyType(
        {
            AgentKind.OPENCODE: AgentLaunch(AgentKind.OPENCODE, ("opencode", "acp")),
            AgentKind.CODEX: AgentLaunch(AgentKind.CODEX, ("codex-acp",)),
            AgentKind.CLAUDE: AgentLaunch(AgentKind.CLAUDE, ("claude-agent-acp",)),
        }
    )


class AdapterRegistry:
    def __init__(
        self,
        entries: Mapping[AgentKind, AgentLaunch],
        search_path: str = DEFAULT_PATH,
        which: Callable[..., str | None] = shutil.which,
    ) -> None:
        self._entries = dict(entries)
        self._search_path = search_path
        self._which = which

    def launch_for(self, kind: AgentKind) -> AgentLaunch:
        entry = self._entries.get(kind)
        if entry is None or not entry.argv:
            raise BridgeDenied(DenyReason.UNSUPPORTED_AGENT, kind.value)
        executable = self._which(entry.argv[0], path=self._search_path)
        if executable is None:
            raise BridgeDenied(
                DenyReason.UNSUPPORTED_AGENT, f"{kind.value} is not installed"
            )
        return replace(entry, argv=(executable, *entry.argv[1:]))


class UpdateKind(str, Enum):
    MESSAGE = "message"
    THOUGHT = "thought"
    PLAN = "plan"
    TOOL = "tool"


@dataclass(frozen=True)
class PlanEntry:
    content: str
    status: str


@dataclass(frozen=True)
class AgentUpdate:
    kind: UpdateKind
    text: str = ""
    plan: tuple[PlanEntry, ...] = ()


class PermissionPolicy:
    def __init__(self, workspace: Path) -> None:
        self._workspace = workspace.resolve()
        self.denials = 0

    def decide(self, params: Mapping[str, Any]) -> dict[str, Any]:
        options = [o for o in params.get("options") or () if isinstance(o, dict)]
        tool_call = params.get("toolCall")
        if isinstance(tool_call, dict) and self._allowed(tool_call):
            if (chosen := _option(options, "allow_once")) is not None:
                return _selected(chosen)
        self.denials += 1
        chosen = _option(options, "reject_once")
        return _selected(chosen) if chosen is not None else dict(_CANCELLED)

    def _allowed(self, tool_call: Mapping[str, Any]) -> bool:
        locations = tool_call.get("locations")
        if (
            tool_call.get("kind") not in _AUTO_DECIDED_KINDS
            or not isinstance(locations, list)
            or not locations
        ):
            return False
        return all(
            isinstance(loc, dict) and self._inside(loc.get("path")) for loc in locations
        )

    def _inside(self, raw: Any) -> bool:
        if not isinstance(raw, str) or not Path(raw).is_absolute():
            return False
        resolved = Path(raw).resolve()
        return resolved.is_relative_to(self._workspace) and not has_git_component(
            resolved.relative_to(self._workspace)
        )


def _option(options: list[dict[str, Any]], kind: str) -> str | None:
    return next(
        (
            o["optionId"]
            for o in options
            if o.get("kind") == kind and isinstance(o.get("optionId"), str)
        ),
        None,
    )


def _selected(option_id: str) -> dict[str, Any]:
    return {"outcome": {"outcome": "selected", "optionId": option_id}}


class AcpAgentSession:
    def __init__(
        self,
        launch: AgentLaunch,
        workspace: SessionWorkspace,
        confinement: Confinement,
        network: NetworkPolicy = NetworkPolicy.NONE,
        request_timeout: float = DEFAULT_REQUEST_TIMEOUT,
        cancel_grace: float = DEFAULT_CANCEL_GRACE,
    ) -> None:
        self._launch = launch
        self._workspace = workspace
        self._confinement = confinement
        self._network = network
        self._request_timeout = request_timeout
        self._cancel_grace = cancel_grace
        self._files = WorkspaceFiles(workspace.work)
        self._policy = PermissionPolicy(workspace.work)
        self._proc: AgentProcess | None = None
        self._session_id = ""
        self._lock = threading.Lock()
        self._idle = threading.Event()
        self._idle.set()
        self._cancel_requested = False
        self._on_update: Callable[[AgentUpdate], None] | None = None
        self.plan: tuple[PlanEntry, ...] = ()

    @property
    def permission_denials(self) -> int:
        return self._policy.denials

    def start(self) -> None:
        work = self._workspace.work.resolve()
        policy = SandboxPolicy(
            workspace=work,
            scratch=self._workspace.scratch.resolve(),
            read_allow=(
                *self._launch.read_paths,
                Path(self._launch.argv[0]),
                self._workspace.home,
            ),
            write_allow_extra=(self._workspace.home.resolve(),),
            network=self._network,
        )
        self._proc = AgentProcess(
            self._confinement.wrap(self._launch.argv, policy),
            cwd=work,
            env=self._workspace.agent_env(self._launch.env_allow),
            server_request_handler=self._serve,
            on_notification=self._notified,
        )
        try:
            init = self._proc.request(
                "initialize",
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "clientCapabilities": {
                        "fs": {"readTextFile": True, "writeTextFile": True},
                        "terminal": False,
                    },
                },
                self._request_timeout,
            )
            if (
                not isinstance(init, dict)
                or type(init.get("protocolVersion")) is not int
                or (init["protocolVersion"] != PROTOCOL_VERSION)
            ):
                raise BridgeDenied(
                    DenyReason.UNSUPPORTED_PROTOCOL, "agent does not speak ACP v1"
                )
            created = self._proc.request(
                "session/new",
                {"cwd": str(work), "mcpServers": []},
                self._request_timeout,
            )
            session_id = created.get("sessionId") if isinstance(created, dict) else None
            if not isinstance(session_id, str) or not session_id:
                raise BridgeDenied(
                    DenyReason.UNSUPPORTED_PROTOCOL, "malformed session/new reply"
                )
            self._session_id = session_id
        except BaseException:
            self._proc.terminate()
            raise

    def prompt(
        self,
        text: str,
        on_update: Callable[[AgentUpdate], None] | None = None,
        timeout: float | None = None,
    ) -> str:
        proc = self._require_started()
        with self._lock:
            if self._cancel_requested:
                return "cancelled"
            self._idle.clear()
            self._on_update = on_update
        try:
            result = proc.request(
                "session/prompt",
                {
                    "sessionId": self._session_id,
                    "prompt": [{"type": "text", "text": text}],
                },
                timeout,
            )
        finally:
            self._on_update = None
            self._idle.set()
        stop = result.get("stopReason") if isinstance(result, dict) else None
        if not isinstance(stop, str):
            raise BridgeDenied(
                DenyReason.UNSUPPORTED_PROTOCOL, "malformed prompt reply"
            )
        return stop

    def cancel(self) -> None:
        proc = self._proc
        with self._lock:
            self._cancel_requested = True
        if proc is None or not proc.alive:
            return
        try:
            proc.notify("session/cancel", {"sessionId": self._session_id})
        except OSError:
            proc.terminate()
            return
        if not self._idle.wait(self._cancel_grace):
            proc.terminate()

    def close(self) -> None:
        if self._proc is not None:
            self._proc.terminate()

    def __enter__(self) -> AcpAgentSession:
        self.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def _require_started(self) -> AgentProcess:
        if self._proc is None or not self._session_id:
            raise RuntimeError("session is not started")
        return self._proc

    def _serve(self, method: str, params: Any) -> Any:
        if method not in {
            "fs/read_text_file",
            "fs/write_text_file",
            "session/request_permission",
        }:
            raise RpcMethodError(_METHOD_NOT_FOUND, "method not found")
        if not isinstance(params, dict) or params.get("sessionId") != self._session_id:
            raise RpcMethodError(_INVALID_PARAMS, "unknown session")
        if method == "session/request_permission":
            return self._policy.decide(params)
        if method == "fs/read_text_file":
            return self._files.read_text_file(params)
        return self._files.write_text_file(params)

    def _notified(self, method: str, params: Any) -> None:
        update = _parse_update(params) if method == "session/update" else None
        if update is None:
            return
        if update.kind is UpdateKind.PLAN:
            self.plan = update.plan
        if (callback := self._on_update) is not None:
            callback(update)


def _parse_update(params: Any) -> AgentUpdate | None:
    raw = params.get("update") if isinstance(params, dict) else None
    if not isinstance(raw, dict):
        return None
    content = raw.get("content")
    text = content.get("text", "") if isinstance(content, dict) else ""
    text = text if isinstance(text, str) else ""
    match raw.get("sessionUpdate"):
        case "agent_message_chunk":
            return AgentUpdate(UpdateKind.MESSAGE, text)
        case "agent_thought_chunk":
            return AgentUpdate(UpdateKind.THOUGHT, text)
        case "tool_call" | "tool_call_update":
            title = raw.get("title")
            return AgentUpdate(UpdateKind.TOOL, title if isinstance(title, str) else "")
        case "plan":
            entries = raw.get("entries")
            if not isinstance(entries, list):
                return None
            plan = tuple(
                PlanEntry(
                    str(e.get("content", ""))[:MAX_PLAN_TEXT],
                    str(e.get("status", ""))[:MAX_PLAN_TEXT],
                )
                for e in entries[:MAX_PLAN_ENTRIES]
                if isinstance(e, dict)
            )
            return AgentUpdate(UpdateKind.PLAN, plan=plan)
    return None
