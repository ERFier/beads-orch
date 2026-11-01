"""Review providers and the `[repos.<db>.review_requests]` settings (ADR-0090).

A provider only talks to its host's API; it never pushes. This module holds the interface and
the registry entries. It makes no network or git call.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from . import hooks
from .config import C, Config


@dataclass(frozen=True)
class Ctx:
    repo: str
    project: str
    api_url: str
    call: Callable[[str, str, Any], Any]


@dataclass(frozen=True)
class Request:
    number: int
    url: str | None
    head: str


@dataclass(frozen=True)
class Approval:
    head: str
    approved_by: frozenset[str]
    changes_requested_by: frozenset[str]


class Provider:
    name: str = ""
    default_api_url: str = ""

    def find(self, ctx: Ctx, branch: str) -> Request | None:
        raise NotImplementedError

    def open(self, ctx: Ctx, branch: str, base: str, title: str, body: str) -> Request:
        raise NotImplementedError

    def update(self, ctx: Ctx, req: Request, title: str, body: str) -> Request:
        raise NotImplementedError

    def approval(self, ctx: Ctx, req: Request) -> Approval:
        raise NotImplementedError

    def access(self, ctx: Ctx) -> str | None:
        raise NotImplementedError


@hooks.review_provider("github", builtin=True)
class GitHub(Provider):
    name = "github"
    default_api_url = "https://api.github.com"


@hooks.review_provider("gitlab", builtin=True)
class GitLab(Provider):
    name = "gitlab"
    default_api_url = "https://gitlab.com/api/v4"


def settings(db: str, cfg: Config | None = None) -> dict | None:
    """The validated review_requests table of a repo with defaults, or None without a table."""
    cfg = cfg or C
    table = cfg.repos.get(db, {}).get("review_requests")
    if not isinstance(table, dict):
        return None
    provider = hooks.REVIEW_PROVIDERS.get(table.get("provider", ""))
    api_url = table.get("api_url") or getattr(provider, "default_api_url", "")
    return {
        **table,
        "remote": table.get("remote", "origin"),
        "api_url": api_url,
        "approvers": list(table.get("approvers", [])),
    }


hooks.register_feature(
    hooks.Feature(
        "review-requests",
        since="0.47.0",
        keys=("repos.*.review_requests",),
        docs="docs/extending.md",
        summary="review requests on a git host for units waiting for approval",
        applies=lambda cfg: any(
            isinstance(repo, dict) and repo.get("require_approval", True) is not False
            for repo in cfg.repos.values()
        ),
        configured=lambda cfg: hooks.has_key(cfg.raw, "repos.*.review_requests"),
    )
)
