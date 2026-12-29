"""Projects (``projects.*`` — per-profile multi-folder workspaces, repo discovery, sidebar tree).

Every method here is profile-scoped: the desktop's ``projectParams`` wrapper adds ``profile`` so
app-global remote mode reads the focused profile's ``projects.db`` / ``config.yaml``.
"""

from __future__ import annotations


from pydantic import Field

from .base import Params, Result
from .common import ProfileParams, StoredSessionRow
from .registry import method

# ── projects: stored rows ─────────────────────────────────────────────────────────────────────


class ProjectFolder(Result):
    """``hermes_cli/projects_db.py::ProjectFolder.to_dict``."""

    path: str
    label: str | None = None
    is_primary: bool = False
    added_at: int | None = None


class ProjectInfo(Result):
    """``hermes_cli/projects_db.py::Project.to_dict`` — one stored project with its folders."""

    id: str
    slug: str
    name: str
    description: str | None = None
    icon: str | None = None
    color: str | None = None
    board_slug: str | None = None
    primary_path: str | None = None
    archived: bool = False
    created_at: int
    folders: list[ProjectFolder] = Field(default_factory=list)
    agents: list[str] | None = None


class ProjectsPayload(Result):
    """``methods_projects._projects_payload``: every project (archived included) + the active id."""

    projects: list[ProjectInfo]
    active_id: str | None = None


class ProjectResult(Result):
    project: ProjectInfo


class OptionalProjectResult(Result):
    project: ProjectInfo | None = None


class ProjectIdParams(ProfileParams):
    """Any method addressed at one stored project (``5062`` when the id resolves to nothing)."""

    id: str


method("projects.list", params=ProfileParams, result=ProjectsPayload,
       doc="Every project of the profile (archived included) plus which one is active.")
method("projects.get", params=ProjectIdParams, result=ProjectResult,
       doc="One stored project with its folders.")


class ProjectsCreateParams(ProfileParams):
    """``use`` also activates the new project."""

    name: str
    folders: list[str] | None = None
    slug: str | None = None
    primary_path: str | None = None
    description: str | None = None
    icon: str | None = None
    color: str | None = None
    board_slug: str | None = None
    use: bool = False
    agents: list[str] | None = None


method("projects.create", params=ProjectsCreateParams, result=OptionalProjectResult,
       doc="Create a project from a name + folders; duplicate primary paths are refused (5063).")


class ProjectsUpdateParams(ProjectIdParams):
    """Absent keys are left untouched; ``''`` clears ``color`` / ``icon``."""

    name: str | None = None
    description: str | None = None
    icon: str | None = None
    color: str | None = None
    board_slug: str | None = None


method("projects.update", params=ProjectsUpdateParams, result=ProjectResult,
       doc="Patch a project's display fields; answers the refreshed project.")


class ProjectsAddFolderParams(ProjectIdParams):
    path: str
    label: str | None = None
    is_primary: bool = False


method("projects.add_folder", params=ProjectsAddFolderParams, result=ProjectResult,
       doc="Attach a folder to a project (optionally as its primary path).")


class ProjectFolderParams(ProjectIdParams):
    path: str


method("projects.remove_folder", params=ProjectFolderParams, result=ProjectResult,
       doc="Detach a folder from a project.")
method("projects.set_primary", params=ProjectFolderParams, result=ProjectResult,
       doc="Make one attached folder the project's primary path.")


class ProjectsArchiveParams(ProjectIdParams):
    restore: bool = False


method("projects.archive", params=ProjectsArchiveParams, result=ProjectsPayload,
       doc="Archive (or with ``restore`` un-archive) a project; answers the full listing.")
method("projects.delete", params=ProjectIdParams, result=ProjectsPayload,
       doc="Delete a project and its folders; answers the full listing.")


class ProjectsSetAgentsParams(ProjectIdParams):
    """The full set of agents (profiles) the project should be shared with; never empty."""

    agents: list[str]


method("projects.set_agents", params=ProjectsSetAgentsParams, result=ProjectResult,
       doc="Share a project with exactly these agents, or unshare it from the omitted ones.")


class ProjectsSetActiveParams(ProfileParams):
    """No ``id`` (or null) clears the active project."""

    id: str | None = None


class ActiveIdResult(Result):
    active_id: str | None = None


method("projects.set_active", params=ProjectsSetActiveParams, result=ActiveIdResult,
       doc="Switch (or clear) the active project for the profile.")


class ProjectsForCwdParams(ProfileParams):
    """Absent ``cwd`` resolves the gateway's default completion cwd."""

    cwd: str | None = None


class ProjectsForCwdResult(Result):
    project: ProjectInfo | None = None
    cwd: str
    branch: str = ""


method("projects.for_cwd", params=ProjectsForCwdParams, result=ProjectsForCwdResult,
       doc="Which project (if any) owns a directory, plus the resolved cwd and its git branch.")


# ── projects: repo discovery ──────────────────────────────────────────────────────────────────


class RepoDiscoveryPolicy(Result):
    """``methods_projects._repo_discovery_policy`` — the effective ``desktop.repo_scan_*`` config."""

    enabled: bool
    roots: list[str]
    exclude_paths: list[str]


class RepoDiscoveryPolicyParams(Params):
    """The policy the desktop scanned under (short or ``repo_scan_*`` long keys both accepted)."""

    enabled: bool | None = None
    roots: list[str] | None = None
    exclude_paths: list[str] | None = None
    repo_scan_enabled: bool | None = None
    repo_scan_roots: list[str] | None = None
    repo_scan_exclude_paths: list[str] | None = None


class DiscoveredRepo(Result):
    """``methods_projects._discover_repos_payload`` row: a git root with session totals."""

    root: str
    label: str = ""
    sessions: int = 0
    last_active: float = 0.0


class ProjectsDiscoverReposParams(ProfileParams):
    """``scan`` asks the host to walk the policy roots itself (remote-gateway desktop)."""

    scan: bool = False


class ProjectsDiscoverReposResult(Result):
    repos: list[DiscoveredRepo]
    discovery_policy: RepoDiscoveryPolicy | None = None


method("projects.discover_repos", params=ProjectsDiscoverReposParams, result=ProjectsDiscoverReposResult,
       doc="Repos for the desktop overview: scanned-from-disk (cached) ∪ session-derived.")


class RecordRepoItem(Params):
    root: str
    label: str | None = None


class ProjectsRecordReposParams(ProfileParams):
    """Repos as ``{root, label}`` objects or bare root strings; entries without a root are skipped."""

    repos: list[RecordRepoItem | str] | None = None
    discovery_policy: RepoDiscoveryPolicyParams | None = None


class ProjectsRecordReposResult(ProjectsDiscoverReposResult):
    accepted: bool


method("projects.record_repos", params=ProjectsRecordReposParams, result=ProjectsRecordReposResult,
       doc="Persist repo roots found by the client's (desktop-side) scan; return the merged list.")


# ── projects: sidebar tree ────────────────────────────────────────────────────────────────────


class ProjectTreeSession(StoredSessionRow):
    """``methods_projects._project_tree_row`` + ``project_tree.stamp_profile``: the minimal row the
    sidebar renders, stamped with the profile it belongs to."""

    profile: str | None = None


class ProjectTreeLane(Result):
    """One branch / worktree / kanban lane inside a repo; ``sessions`` is empty unless hydrated."""

    id: str
    label: str
    path: str | None = None
    isMain: bool = False
    isKanban: bool = False
    # True only when the placement saw git (probe or persisted repo root). The
    # path-only heuristic lane for a non-git folder is isMain but isGit=False,
    # so the renderer never offers `git switch` on it (#61362).
    isGit: bool = True
    sessions: list[ProjectTreeSession] = Field(default_factory=list)
    #: Exact total sessions in this lane across all pages (emitted in paged responses).
    sessionCount: int | None = None


class ProjectTreeRepo(Result):
    id: str
    label: str
    path: str | None = None
    groups: list[ProjectTreeLane] = Field(default_factory=list)
    sessionCount: int = 0


class ProjectTreeNode(Result):
    """``project_tree._project_node`` — explicit, auto (git root) or the synthetic Home bucket."""

    id: str
    label: str
    path: str | None = None
    color: str | None = None
    icon: str | None = None
    isAuto: bool = False
    isNoProject: bool = False
    #: An explicit project's declared folder paths. Absent on auto projects and Home.
    folders: list[str] | None = None
    sessionCount: int = 0
    lastActive: float = 0.0
    totalTokens: int = 0
    totalCostUsd: float = 0.0
    repos: list[ProjectTreeRepo] = Field(default_factory=list)
    previewSessions: list[ProjectTreeSession] = Field(default_factory=list)
    sessionIds: list[str] = Field(default_factory=list)
    #: Emitted only when the caller opted into paging (``per_project_limit`` / ``limit`` / ``cursor``).
    hasMore: bool | None = None
    #: Opaque keyset+snapshot cursor pointing after the last session of this page, or None at end.
    nextCursor: str | None = None
    #: Pinned or currently running sessions belonging to this project that fell outside page 1.
    shelfSessions: list[ProjectTreeSession] | None = None


class ProjectsTreeParams(ProfileParams):
    preview_limit: int | None = None
    session_limit: int | None = None
    #: Opt into S4 paged mode: exact totals + up to this many newest chats per project,
    #: ``shelfSessions``, ``hasMore`` and ``nextCursor`` (clamped to 1..200).
    per_project_limit: int | None = None
    #: Client-known pinned session ids (honored alongside DB ``sessions.pinned``) for ``shelfSessions``.
    pinned_ids: list[str] | None = None


class ProjectsTreeResult(Result):
    projects: list[ProjectTreeNode]
    active_id: str | None = None
    scoped_session_ids: list[str] = Field(default_factory=list)


method("projects.tree", params=ProjectsTreeParams, result=ProjectsTreeResult,
       doc="Project → repo → lane overview with counts and a few preview sessions per project.")


class ProjectsProjectSessionsParams(ProfileParams):
    project_id: str
    session_limit: int | None = None
    #: Opt into S4 paged mode: return at most this many chats for this page (clamped to 1..200;
    #: defaults to 25 when ``cursor`` is passed without ``limit``).
    limit: int | None = None
    #: Opaque cursor from a prior paged ``projects.tree`` or ``projects.project_sessions`` reply.
    cursor: str | None = None
    #: Client-known pinned session ids (honored on page 1 alongside DB ``sessions.pinned``).
    pinned_ids: list[str] | None = None


class ProjectsProjectSessionsResult(Result):
    project: ProjectTreeNode | None = None


method("projects.project_sessions", params=ProjectsProjectSessionsParams, result=ProjectsProjectSessionsResult,
       doc="Fully hydrated lanes for one project, from the same grouping as projects.tree.")
