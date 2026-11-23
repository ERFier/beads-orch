"""Configuration key catalog and scope permissions (ADR-0086).

Declarations follow display order, independent of the order in a layer file.
This module describes keys; it does not read, resolve or merge configuration.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from . import config, secrets

SCOPES = ("orch", "team", "user", "machine", "workspace", "repo", "component")
CLASSES: dict[str, tuple[str, ...]] = {
    "secret": ("user", "machine", "workspace"),
    "exec": ("machine", "workspace"),
    "gate": ("workspace", "repo"),
    "policy": ("workspace",),
    "machine": ("machine",),
    "personal": ("team", "user", "machine", "workspace"),
    "shared": ("team", "workspace"),
}
NO_DEFAULT = object()


@dataclass(frozen=True)
class Key:
    """One dotted key pattern, including table-valued settings."""

    path: str
    cls: str
    scopes: tuple[str, ...] | None = None
    default: object = NO_DEFAULT
    secret: bool = False
    help: str = ""
    since: str = ""  # Empty until the key is part of a released configuration reader.

    def allowed_scopes(self) -> tuple[str, ...]:
        """Derive permissions from trust class unless explicitly narrowed."""
        scopes = CLASSES[self.cls]
        if self.cls == "shared" and self.path.startswith("repos.*."):
            scopes = (*scopes, "repo")
        return scopes if self.scopes is None else tuple(s for s in scopes if s in self.scopes)


KEYS: tuple[Key, ...] = (
    Key(
        "workspace.root",
        "policy",
        default="..",
        help="Workspace root relative to orch.toml.",
        since="0.1.0",
    ),
    Key("workspace.system_repo", "policy", help="System repository database name.", since="0.1.0"),
    Key(
        "workspace.worktree_root",
        "policy",
        default=".orch-worktrees",
        help="Worktree directory.",
        since="0.1.0",
    ),
    Key(
        "workspace.snapshot_root",
        "policy",
        default=".orch-snapshot",
        help="Snapshot directory.",
        since="0.1.0",
    ),
    Key(
        "workspace.temp_root",
        "policy",
        default=".orch-tmp",
        help="Disposable run directory.",
        since="0.29.0",
    ),
    Key(
        "workspace.data_dir",
        "policy",
        default=".orchestra",
        help="Dispatcher data directory.",
        since="0.1.0",
    ),
    Key(
        "workspace.prompts_dir",
        "policy",
        help="Directory of workspace prompt overrides.",
        since="0.1.0",
    ),
    Key(
        "workspace.skills_dir",
        "policy",
        help="Directory of workspace skill overrides.",
        since="0.47.0",
    ),
    Key(
        "plugins.modules",
        "policy",
        default=[],
        help="Python plugin modules to import.",
        since="0.1.0",
    ),
    Key("plugins.files", "policy", default=[], help="Python plugin files to load.", since="0.1.0"),
    Key("team.path", "policy", help="Pinned local team configuration source."),
    Key("team.rev", "policy", help="Pinned team configuration commit id."),
    Key("team.file", "policy", default="orch-team.toml", help="Team configuration file."),
    Key("team.package", "policy", help="Pinned team configuration distribution."),
    Key("team.version", "policy", help="Pinned team distribution version."),
    Key(
        "general.max_attempts",
        "shared",
        default=2,
        help="Agent attempts before escalation.",
        since="0.1.0",
    ),
    Key(
        "general.max_review_rounds",
        "shared",
        default=2,
        help="Review rounds before escalation.",
        since="0.1.0",
    ),
    Key(
        "general.timeout_s",
        "shared",
        default=3600,
        help="Agent and gate timeout in seconds.",
        since="0.1.0",
    ),
    Key(
        "general.poll_s",
        "shared",
        default=30,
        help="Idle polling interval in seconds.",
        since="0.1.0",
    ),
    Key(
        "general.security_review_role",
        "policy",
        default="security-review",
        help=(
            "Names the reviewer of the change security review in repos with integration "
            "branches, and still the per-ticket reviewer elsewhere. An empty value turns both off."
        ),
        since="0.1.0",
    ),
    Key(
        "general.max_replans",
        "shared",
        default=1,
        help="Completed replans before a human stop.",
        since="0.8.0b1",
    ),
    Key(
        "general.max_sendbacks",
        "shared",
        default=3,
        help="Send-backs before a human stop.",
        since="0.9.0",
    ),
    Key(
        "general.max_conflict_sendbacks",
        "shared",
        default=3,
        help="Base-conflict send-backs before a human stop.",
        since="0.60.0",
    ),
    Key(
        "general.wip_limit",
        "shared",
        default=2,
        help="Review and merge work in progress limit.",
        since="0.12.0",
    ),
    Key(
        "general.question_wait_minutes",
        "shared",
        default=60,
        help="Minutes before an unanswered agent question is logged; 0 switches it off.",
        since="0.47.0",
    ),
    Key(
        "general.journal",
        "shared",
        default=True,
        help="Record runs and gates in the journal.",
        since="0.13.0",
    ),
    Key(
        "general.branch_prefixes",
        "policy",
        default={},
        help="Branch prefixes by issue type.",
        since="0.1.0",
    ),
    Key(
        "general.gate_shell",
        "exec",
        default=config.DEFAULT_GATE_SHELL,
        help="Gate shell argv.",
        since="0.8.0b1",
    ),
    Key(
        "general.gate_hang_idle_s",
        "exec",
        default=config.DEFAULT_GATE_HANG_IDLE_S,
        help="Seconds without CPU use after which a gate counts as hung (0: off).",
        since="0.51.0",
    ),
    Key(
        "general.gate_hang_factor",
        "exec",
        default=config.DEFAULT_GATE_HANG_FACTOR,
        help="Multiple of the gate's usual duration before the hang check applies.",
        since="0.51.0",
    ),
    Key(
        "notify.ntfy_url",
        "secret",
        secret=True,
        help="ntfy URL or secret reference.",
        since="0.1.0",
    ),
    Key(
        "notify.ntfy_token",
        "secret",
        secret=True,
        help="ntfy token or secret reference.",
        since="0.26.0",
    ),
    Key("containers.engine", "exec", help="Container engine program (podman or docker)."),
    Key(
        "containers.endpoint",
        "secret",
        secret=True,
        help="Remote container engine endpoint or secret reference.",
    ),
    Key("containers.compose", "exec", help="Compose command as an argument list."),
    Key("containers.tls_dir", "exec", help="Directory with TLS files for a tcp endpoint."),
    Key("containers.allow_rootful", "policy", help="Accept a rootful local engine."),
    Key(
        "containers.agent_objects",
        "policy",
        default="remove",
        help="Engine objects agents left behind: remove or report.",
    ),
    Key("notify.channels", "personal", help="Default notification channels.", since="0.43.0"),
    Key("notify.events.*.enabled", "personal", help="Enable an event or group.", since="0.43.0"),
    Key(
        "notify.events.*.priority",
        "personal",
        help="Notification priority for an event or group.",
        since="0.43.0",
    ),
    Key(
        "notify.events.*.channels",
        "personal",
        help="Channels for an event or group.",
        since="0.43.0",
    ),
    Key(
        "notify.events.*.repeat_minutes",
        "personal",
        default=0,
        help="Repeat interval for an event or group.",
        since="0.43.0",
    ),
    Key(
        "secrets.keyring_service",
        "secret",
        default=secrets.DEFAULT_SERVICE,
        help="Keyring service name.",
        since="0.26.0",
    ),
    Key(
        "repos.*.path",
        "policy",
        help="Repository path relative to the workspace root.",
        since="0.1.0",
    ),
    Key(
        "repos.*.level",
        "policy",
        default="repo",
        help="Repository level: repo or system.",
        since="0.1.0",
    ),
    Key(
        "repos.*.base_branch",
        "policy",
        default="main",
        help="Branch receiving approved merges.",
        since="0.1.0",
    ),
    Key(
        "repos.*.require_approval",
        "policy",
        default=True,
        help="Human approval mode.",
        since="0.1.0",
    ),
    Key(
        "repos.*.bd_gc.every_h",
        "policy",
        help="Hours between scheduled bd gc runs of the repo's Beads store (1-720); unset: never.",
        since="0.51.0",
    ),
    Key(
        "repos.*.review_requests",
        "policy",
        help="Review requests on a git host for units waiting for approval.",
        since="0.47.0",
    ),
    Key(
        "repos.*.review_requests.token",
        "secret",
        secret=True,
        help="Git host token as a secret reference.",
        since="0.47.0",
    ),
    Key(
        "repos.*.approval",
        "policy",
        default=config.APPROVAL_DEFAULTS,
        help="Merge approval rules.",
        since="0.15.0",
    ),
    Key("repos.*.repo_config", "policy", help="Opt-in repository configuration file."),
    Key(
        "repos.*.integration_branches",
        "policy",
        default=False,
        help="Use one branch per change.",
        since="0.10.0",
    ),
    Key(
        "repos.*.integration_conflict_role",
        "policy",
        default="",
        help="Integration conflict resolver role.",
        since="0.28.0",
    ),
    Key(
        "repos.*.test_command",
        "gate",
        default="",
        help="Full merge acceptance command.",
        since="0.1.0",
    ),
    Key(
        "repos.*.attempt_check_command",
        "gate",
        help="Static checks before attempt gates.",
        since="0.28.0",
    ),
    Key(
        "repos.*.fix_command",
        "gate",
        default="",
        help="Autofix command before each agent commit.",
        since="0.61.0",
    ),
    Key(
        "repos.*.attempt_test_command",
        "gate",
        help="Attempt command without a ticket gate.",
        since="0.8.0b1",
    ),
    Key(
        "repos.*.integration_test_command",
        "gate",
        help="Integration gate; falls back to test_command.",
        since="0.19.0",
    ),
    Key(
        "repos.*.standalone_test_command",
        "gate",
        help="Gate for a ticket that needs no merged base; probed by doctor --gate.",
        since="0.66.0",
    ),
    Key(
        "repos.*.base_gate_every",
        "gate",
        default=10,
        help="Run the full base gate every Nth merge.",
        since="0.66.0",
    ),
    Key(
        "repos.*.gate_setup",
        "gate",
        default="",
        help="Shell setup before every gate command.",
        since="0.8.0b1",
    ),
    Key(
        "repos.*.gate_rules",
        "gate",
        default=[],
        help="Gate commands selected by changed paths.",
        since="0.38.0",
    ),
    Key(
        "repos.*.gate_rules.light",
        "gate",
        default=False,
        help="A gate rule runs no test suite: its gate needs little and takes no max_gates slot.",
        since="0.73.0",
    ),
    Key(
        "repos.*.gate_rerun",
        "gate",
        default="",
        help="One retry command after a code failure.",
        since="0.8.0b1",
    ),
    Key(
        "repos.*.reuse_gate_results",
        "gate",
        default=True,
        help="Reuse passing gates on the same tree.",
        since="0.8.0b1",
    ),
    Key(
        "repos.*.gate_backends",
        "exec",
        default={},
        help="Gate backends by stage; default shell.",
        since="0.46.0",
    ),
    Key(
        "repos.*.gate_backend_options",
        "exec",
        default={},
        help="Backend-specific gate options.",
        since="0.46.0",
    ),
    Key(
        "repos.*.gate_target_s",
        "gate",
        help="Gate median target in seconds; unset disables.",
        since="0.19.0",
    ),
    Key(
        "repos.*.gate_target_window",
        "gate",
        default=10,
        help="Gate median sample count.",
        since="0.19.0",
    ),
    Key(
        "repos.*.gate_trend_pct",
        "gate",
        help=(
            "Also file gate debt when the median rose more than this percent over the "
            "previous window; unset disables."
        ),
        since="0.69.0",
    ),
    Key(
        "repos.*.gate_debt_role",
        "policy",
        default="test",
        help="Ignored since the debt framework (ADR-0166).",
        since="0.19.0",
    ),
    Key(
        "repos.*.flaky_debt_threshold",
        "gate",
        help="Gate-rerun passes in the window that file flaky-debt work; unset disables.",
        since="0.51.0",
    ),
    Key(
        "repos.*.flaky_debt_window_days",
        "gate",
        default=7,
        help="Days (1 to 90) of gate-rerun passes the flaky-debt check counts.",
        since="0.51.0",
    ),
    Key(
        "repos.*.architecture_review.every",
        "policy",
        help="Review the architecture after this many merged units (integer >= 1); unset: off.",
        since="0.62.0",
    ),
    Key(
        "repos.*.architecture_review.on",
        "policy",
        default=[],
        help='Events that start an architecture review: "release", "debt".',
        since="0.62.0",
    ),
    Key(
        "repos.*.architecture_review.role",
        "policy",
        default="arch",
        help="Role of kind work that does the architecture review.",
        since="0.62.0",
    ),
    Key(
        "repos.*.architecture_review.target",
        "policy",
        default="docs/architecture-target.md",
        help="Repo-relative path of the target architecture document.",
        since="0.62.0",
    ),
    Key(
        "repos.*.architecture_review.approval",
        "policy",
        default="human",
        help='Who approves the review result: "human" or "repo".',
        since="0.62.0",
    ),
    Key(
        "repos.*.flaky_debt_role",
        "policy",
        default="impl-complex",
        help="Role assigned flaky-debt work.",
        since="0.51.0",
    ),
    Key(
        "repos.*.size_budget",
        "gate",
        help="Repo-relative size-budget file (ADR-0169); unset turns the size-debt detector off.",
        since="0.66.0",
    ),
    Key(
        "repos.*.size_debt_target",
        "gate",
        default=0,
        help="Excess lines over the size limits the size-debt detector tolerates (integer >= 0).",
        since="0.66.0",
    ),
    Key(
        "repos.*.path_registry",
        "gate",
        help="Repo-relative path of the path registry (ADR-0173); unset turns path-debt off.",
        since="0.66.0",
    ),
    Key(
        "repos.*.path_debt_target",
        "gate",
        default=0,
        help="Second paths the path-debt detector tolerates (integer >= 0).",
        since="0.66.0",
    ),
    Key(
        "repos.*.boundary_budget",
        "gate",
        help="Repo-relative boundary-budget file (ADR-0170); unset turns boundary-debt off.",
        since="0.66.0",
    ),
    Key(
        "repos.*.boundary_debt_target",
        "gate",
        default=0,
        help="Boundary violations the boundary-debt detector tolerates (integer >= 0).",
        since="0.66.0",
    ),
    Key(
        "repos.*.test_budget_s",
        "gate",
        help="Added-test duration budget in seconds.",
        since="0.20.0",
    ),
    Key(
        "repos.*.test_budget_e2e",
        "gate",
        help="Added end-to-end test count budget.",
        since="0.20.0",
    ),
    Key(
        "repos.*.test_budget_e2e_group",
        "gate",
        default="tests/e2e",
        help="End-to-end test group.",
        since="0.20.0",
    ),
    Key("repos.*.adr_dir", "policy", default="", help="ADR directory.", since="0.1.0"),
    Key(
        "repos.*.security_dir",
        "policy",
        default="",
        help="Security documentation directory.",
        since="0.1.0",
    ),
    Key("repos.*.schemas_dir", "policy", default="", help="Schema directory.", since="0.1.0"),
    Key(
        "repos.*.contracts_file",
        "policy",
        default="",
        help="Contracts document path.",
        since="0.1.0",
    ),
    Key(
        "repos.*.changelog_dir",
        "policy",
        default="",
        help="Changelog fragment directory.",
        since="0.1.0",
    ),
    Key("repos.*.role_notes_dir", "shared", help="Repository role notes directory.", since="0.1.0"),
    Key(
        "repos.*.notes",
        "shared",
        default="",
        help="Repository notes included in prompts.",
        since="0.1.0",
    ),
    Key(
        "repos.*.openspec_archive",
        "exec",
        default="openspec archive {name} --yes",
        help="OpenSpec archive command.",
        since="0.1.0",
    ),
    Key(
        "repos.*.openspec_validate",
        "exec",
        default="openspec validate --all",
        help="OpenSpec validation command.",
        since="0.1.0",
    ),
    Key("repos.*.pipeline", "policy", help="Change pipeline configuration.", since="0.17.0"),
    *(
        Key(
            f"repos.*.pipeline.{name}",
            "policy",
            default=value,
            help=f"Pipeline {name.replace('_', ' ')}.",
            since="0.45.0" if name == "max_changes" else "0.17.0",
        )
        for name, value in config.PIPELINE_DEFAULTS.items()
    ),
    Key("repos.*.pipeline.steps", "policy", help="Ordered pipeline steps.", since="0.17.0"),
    Key(
        "repos.*.pipeline.timeout_s",
        "policy",
        help="Pipeline timeout; falls back to general.timeout_s.",
        since="0.17.0",
    ),
    Key(
        "repos.*.pipeline.version_command",
        "policy",
        help="Command that reads the release version.",
        since="0.17.0",
    ),
    Key("repos.*.release", "policy", help="Release pipeline configuration.", since="0.49.0"),
    Key("repos.*.release.steps", "policy", help="Ordered release steps.", since="0.49.0"),
    Key(
        "repos.*.release.release_branch",
        "policy",
        default="main",
        help="Branch the release step merges into.",
        since="0.49.0",
    ),
    Key(
        "repos.*.release.timeout_s",
        "policy",
        help="Release timeout; falls back to general.timeout_s.",
        since="0.49.0",
    ),
    Key(
        "repos.*.release.version_command",
        "policy",
        help="Command that reads the release version.",
        since="0.49.0",
    ),
    Key("repos.*.release.commands", "policy", help="Release command steps.", since="0.49.0"),
    Key("repos.*.release.human", "policy", help="Release human steps.", since="0.49.0"),
    Key("tools.*.cmd", "exec", help="Agent program and argument list.", since="0.1.0"),
    Key("tools.*.args", "exec", help="Additional tool arguments."),
    Key(
        "tools.*.add_dir_flag",
        "exec",
        help="Argument introducing a reference directory.",
        since="0.1.0",
    ),
    Key(
        "tools.*.agent",
        "exec",
        help="Agent strategy; inferred from the program when unset.",
        since="0.8.0b1",
    ),
    Key(
        "tools.*.provider",
        "exec",
        help="Provider pause group; inferred when unset.",
        since="0.8.0b1",
    ),
    Key("tools.*.family", "exec", help="Model family; inferred when unset.", since="0.8.0"),
    Key("tools.*.model", "exec", help="Informational model name.", since="0.8.0"),
    Key("tools.*.tier", "exec", help="Model tier: small, standard or frontier.", since="0.47.0"),
    Key("tools.*.capabilities", "exec", help="Capability tokens a role can need.", since="0.47.0"),
    Key("tools.*.coauthor", "exec", help="Commit coauthor trailer.", since="0.1.0"),
    Key(
        "tools.*.max_parallel", "exec", help="Concurrent agent limit for this tool.", since="0.32.0"
    ),
    Key(
        "tools.*.context_tokens",
        "exec",
        default=config.CONTEXT_TOKENS_DEFAULT,
        help="Context window of the tool in estimated tokens (8000 to 10000000).",
    ),
    Key(
        "general.prompt_share_pct",
        "policy",
        default=config.PROMPT_SHARE_DEFAULT,
        help="Percent of the context window the variable parts of a prompt may use (1 to 50).",
    ),
    Key("repos.*.prompt_caps", "policy", help="Per-kind caps of the variable prompt parts."),
    *(
        Key(
            f"repos.*.prompt_caps.{kind}",
            "policy",
            default=cap,
            help=f"Cap of the {kind} part of a prompt in estimated tokens (100 to 100000).",
        )
        for kind, cap in config.PROMPT_CAP_DEFAULTS.items()
    ),
    Key("roles.*.level", "policy", default="repo", help="Role repository level.", since="0.1.0"),
    Key("roles.*.kind", "policy", help="Role processor kind.", since="0.1.0"),
    Key(
        "roles.*.description",
        "shared",
        help="Role description; built-in roles have fallback text.",
        since="0.1.0",
    ),
    Key("roles.*.notes", "shared", help="Role notes file name.", since="0.1.0"),
    Key("roles.*.tool", "policy", help="Single tool selection.", since="0.1.0"),
    Key("roles.*.tools", "policy", help="Ordered alternative tool selections.", since="0.8.0"),
    Key(
        "roles.*.tier",
        "policy",
        help="Model tier the role needs; orch derives its tools.",
        since="0.47.0",
    ),
    Key(
        "roles.*.needs",
        "policy",
        help="Capabilities a derived tool must have; requires tier.",
        since="0.47.0",
    ),
    Key("roles.*.prompt", "policy", help="Prompt file name.", since="0.1.0"),
    Key(
        "roles.*.reference",
        "policy",
        default="system",
        help="Read-only reference repositories.",
        since="0.1.0",
    ),
    Key("roles.*.review_role", "policy", default="", help="Reviewer role.", since="0.1.0"),
    Key("roles.*.escalate_to", "policy", default="", help="Escalation role.", since="0.1.0"),
    Key(
        "roles.*.question_triage",
        "policy",
        default="",
        help="Question triage role.",
        since="0.28.0",
    ),
    Key(
        "roles.*.needs_human_triage",
        "policy",
        default=False,
        help="Triage execution stops.",
        since="0.34.0",
    ),
    Key(
        "roles.*.run_tests",
        "policy",
        default=True,
        help="Run attempt gates for this role.",
        since="0.1.0",
    ),
    Key(
        "roles.*.plannable",
        "policy",
        default=True,
        help="Offer this role to planners.",
        since="0.18.0",
    ),
    Key(
        "roles.*.cross_family",
        "policy",
        default=False,
        help="Require a different model family for review.",
        since="0.18.0",
    ),
    *(
        Key(
            f"candidates.{name}",
            "shared",
            default=value,
            help=f"Candidate ranking {name.replace('_', ' ')}.",
            since="0.16.0",
        )
        for name, value in config.CANDIDATES_DEFAULTS.items()
    ),
    Key("host.name", "machine", help="Operator's host label.", since="0.41.0"),
    Key(
        "schedule.timezone",
        "machine",
        help="Schedule time zone; unset uses local time.",
        since="0.31.0",
    ),
    Key(
        "schedule.default_profile",
        "machine",
        help="Profile outside matching windows.",
        since="0.31.0",
    ),
    Key("schedule.windows.*.days", "machine", help="Weekdays for this window.", since="0.31.0"),
    Key("schedule.windows.*.from", "machine", help="Window start time.", since="0.31.0"),
    Key("schedule.windows.*.to", "machine", help="Window end time.", since="0.31.0"),
    Key(
        "schedule.windows.*.profile",
        "machine",
        help="Profile; defaults to the window name.",
        since="0.31.0",
    ),
    Key(
        "schedule.windows.*.skip_dates",
        "machine",
        default=[],
        help="Dates excluded from this window.",
        since="0.31.0",
    ),
    Key(
        "profiles.*.hold",
        "machine",
        default=[],
        help="Kinds of work held by this profile.",
        since="0.31.0",
    ),
    Key("profiles.*.gate_workers", "machine", help="Gate worker count.", since="0.31.0"),
    Key("profiles.*.nice", "machine", help="Process niceness, 0 through 19.", since="0.31.0"),
    Key("profiles.*.max_parallel", "machine", help="Concurrent dispatcher jobs.", since="0.32.0"),
    Key("profiles.*.max_gates", "machine", help="Concurrent gates.", since="0.32.0"),
    Key(
        "profiles.*.memory_reserve_mb",
        "machine",
        help="Memory reserved from admission.",
        since="0.32.0",
    ),
    Key("profiles.*.cpu_target", "machine", help="Agent CPU admission target.", since="0.32.0"),
    Key("profiles.*.gate_cpu_target", "machine", help="Gate CPU admission target.", since="0.44.0"),
    Key(
        "profiles.*.notify",
        "machine",
        default={},
        help="Profile notification event overrides.",
        since="0.43.0",
    ),
)

# These declarations own arbitrary subkeys as one table-valued setting. Other
# prefixes (notably notify.events) must be traversed to check each leaf.
_TABLE_KEYS = frozenset(
    {
        "general.branch_prefixes",
        "repos.*.approval",
        "repos.*.review_requests",
        "repos.*.review_requests.token",
        "repos.*.gate_rules",
        "repos.*.gate_backends",
        "repos.*.gate_backend_options",
        "repos.*.pipeline.commands",
        "repos.*.pipeline.human",
        "repos.*.release.commands",
        "repos.*.release.human",
        "profiles.*.notify",
        "notify.ntfy_url",
        "notify.ntfy_token",
        "containers.endpoint",
    }
)


def _matches(pattern: tuple[str, ...], parts: tuple[str, ...]) -> bool:
    return len(pattern) <= len(parts) and all(
        expected == "*" or expected == actual
        for expected, actual in zip(pattern, parts, strict=False)
    )


def lookup(path: str) -> Key | None:
    """Find the most specific declaration, including descendants of owned tables."""
    parts = tuple(path.split("."))
    if not all(parts):
        return None
    matches = []
    for key in KEYS:
        pattern = tuple(key.path.split("."))
        if _matches(pattern, parts) and (len(pattern) == len(parts) or key.path in _TABLE_KEYS):
            matches.append((len(pattern), sum(p != "*" for p in pattern), key))
    return max(matches, key=lambda item: item[:2])[2] if matches else None


def default(path: str) -> Any:
    """Return the catalog default of a declared key; read-only.

    Callers use this instead of repeating the default as a literal. Raises
    KeyError when the path is undeclared or declares no default.
    """
    key = lookup(path)
    if key is None or key.default is NO_DEFAULT:
        raise KeyError(f"no catalog default for {path!r}")
    return key.default


def allowed(path: str, scope: str) -> bool:
    """Whether a declared key may be set by this scope."""
    key = lookup(path)
    return key is not None and scope in key.allowed_scopes()


def is_prefix(path: str) -> bool:
    """Whether path is a table prefix of at least one declaration."""
    parts = tuple(path.split("."))
    return bool(all(parts)) and any(
        len(parts) < len(pattern := tuple(key.path.split(".")))
        and _matches(pattern[: len(parts)], parts)
        for key in KEYS
    )
