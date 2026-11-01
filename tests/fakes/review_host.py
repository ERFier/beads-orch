"""Loopback-only GitHub/GitLab API for offline review-request tests."""

from __future__ import annotations

import json
import re
import signal
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Literal
from urllib.parse import parse_qs, unquote, urlsplit


class ReviewHost:
    """Start one isolated fake API with ``with ReviewHost(kind) as host``.

    ``items`` stores API-shaped requests keyed by number/iid. Failure switches
    persist until ``reset_failures``; helpers never contact an external host.
    Reviews retain their history, as GitHub does, so clients can select the latest
    review per login and check its commit against the current head.
    """

    def __init__(self, kind: Literal["github", "gitlab"]):
        if kind not in ("github", "gitlab"):
            raise ValueError(kind)
        self.kind = kind
        self.url = ""
        self.requests: list[dict] = []
        self.items: dict[int, dict] = {}
        self.reviews: dict[int, list[dict]] = {}
        self.approvals: dict[int, list[dict]] = {}
        self._push = True
        self._lock = threading.RLock()
        self._sigpipe: object = None
        self._timeout_release = threading.Event()
        self._timeout_release.set()
        self.reset_failures()

    def __enter__(self) -> ReviewHost:
        host = self
        # cli.main() sets SIGPIPE to SIG_DFL for the whole process (so `orch status | head` stays
        # quiet). Once any test has called it in this worker, a handler released after its client
        # timed out would write to a closed socket and the signal would kill the worker silently
        # ("node down: Not properly terminated"). Python's own default turns it into
        # BrokenPipeError, which the handler catches.
        if hasattr(signal, "SIGPIPE") and threading.current_thread() is threading.main_thread():
            self._sigpipe = signal.signal(signal.SIGPIPE, signal.SIG_IGN)

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def handle_api(self):
                try:
                    self._handle_api()
                except (BrokenPipeError, ConnectionResetError, TimeoutError):
                    # A timed-out or capped-body client is gone by the time we are released.
                    pass

            def _handle_api(self):
                parsed = urlsplit(self.path)
                query = parse_qs(parsed.query, keep_blank_values=True)
                with host._lock:
                    host.requests.append(
                        {
                            "method": self.command,
                            "path": parsed.path,
                            "query": query,
                            "headers": dict(self.headers),
                        }
                    )
                    failure, timeout_release = host._failure, host._timeout_release
                    redirect = host._redirect
                if redirect and parsed.path != urlsplit(redirect[0]).path:
                    self.send_response(redirect[1])
                    self.send_header("Location", redirect[0])
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if failure == "timeout":
                    timeout_release.wait()
                with host._lock:
                    if isinstance(failure, int):
                        status, data = failure, {"message": "injected failure"}
                    else:
                        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                        payload = json.loads(body) if body else {}
                        status, data = host._route(self.command, parsed.path, query, payload)
                    if host._foreign:
                        data = host._foreign_urls(data)
                    encoded = json.dumps(data).encode()
                    if host._oversized:
                        encoded = json.dumps("x" * (2 * 1024 * 1024 - 2)).encode()
                    if host._malformed:
                        encoded = b"not JSON"
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(encoded)))
                    self.end_headers()
                    self.wfile.write(encoded)
                except (BrokenPipeError, ConnectionResetError):
                    # A timeout or capped-body client can disconnect before we write.
                    pass

            do_GET = do_POST = do_PATCH = do_PUT = handle_api

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = False
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        if self.kind == "gitlab":
            self.url += "/api/v4"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self.reset_failures()
        self._server.shutdown()
        self._server.server_close()
        self._thread.join()
        if self._sigpipe is not None:
            signal.signal(signal.SIGPIPE, self._sigpipe)  # type: ignore[arg-type]
            self._sigpipe = None

    def set_head(self, number: int, sha: str) -> None:
        with self._lock:
            if self.kind == "github":
                self.items[number]["head"]["sha"] = sha
            else:
                self.items[number]["sha"] = sha

    def add_review(self, number: int, login: str, state: str, commit: str) -> None:
        with self._lock:
            reviews = self.reviews[number]
            reviews.append(
                {
                    "id": len(reviews) + 1,
                    "user": {"login": login},
                    "state": state,
                    "commit_id": commit,
                }
            )

    def approve(self, iid: int, login: str) -> None:
        with self._lock:
            approval = {"user": {"username": login}}
            if approval not in self.approvals[iid]:
                self.approvals[iid].append(approval)

    def unapprove(self, iid: int, login: str) -> None:
        with self._lock:
            self.approvals[iid] = [
                a for a in self.approvals[iid] if a["user"]["username"] != login
            ]

    def set_permission(self, push: bool) -> None:
        with self._lock:
            self._push = push

    def fail(self, status: int | Literal["timeout"], delay: float = 1.0) -> None:
        """Inject a failure; timeout handlers wait until reset or teardown."""
        with self._lock:
            self._failure, self._delay = status, delay
            if status == "timeout":
                self._timeout_release = threading.Event()
            else:
                self._timeout_release.set()

    def oversize(self) -> None:
        with self._lock:
            self._oversized = True

    def malformed(self) -> None:
        with self._lock:
            self._malformed = True

    def foreign_url(self) -> None:
        with self._lock:
            self._foreign = True

    def redirect(self, location: str, status: int = 302) -> None:
        """Answer every request but one for ``location``'s path with a redirect."""
        with self._lock:
            self._redirect = (location, status)

    def reset_failures(self) -> None:
        with self._lock:
            self._timeout_release.set()
            self._redirect: tuple[str, int] | None = None
            self._failure: int | Literal["timeout"] | None = None
            self._delay = 0.0
            self._oversized = self._malformed = self._foreign = False
            self._timeout_release = threading.Event()
            self._timeout_release.set()

    def _foreign_urls(self, value):
        if isinstance(value, list):
            return [self._foreign_urls(item) for item in value]
        if isinstance(value, dict):
            return {
                key: "https://evil.example/x"
                if key in ("html_url", "web_url")
                else self._foreign_urls(item)
                for key, item in value.items()
            }
        return value

    def _route(self, method, path, query, payload):
        github = self.kind == "github"
        pattern = (
            r"/repos/(.+?)(?:/pulls(?:/(\d+)(?:/(reviews))?)?)?"
            if github
            else r"/api/v4/projects/([^/]+)(?:/merge_requests(?:/(\d+)(?:/(approvals))?)?)?"
        )
        match = re.fullmatch(pattern, path)
        if not match:
            return 404, {"message": "unknown endpoint"}
        project, number, subresource = match.groups()
        project = unquote(project)
        collection = "/pulls" if github else "/merge_requests"
        if collection not in path:
            if method != "GET":
                return 405, {}
            permissions = (
                {"push": self._push}
                if github
                else {
                    "project_access": {"access_level": 30 if self._push else 20},
                    "group_access": None,
                }
            )
            return 200, {"permissions": permissions}
        if number is None:
            if method == "POST":
                number = len(self.items) + 1
                branch = payload["head"] if github else payload["source_branch"]
                target = payload["base"] if github else payload["target_branch"]
                item = (
                    {
                        "number": number,
                        "head": {"ref": branch, "sha": "a" * 40},
                        "base": {"ref": target},
                        "body": payload.get("body", ""),
                        "html_url": f"https://github.com/{project}/pull/{number}",
                        "state": "open",
                    }
                    if github
                    else {
                        "iid": number,
                        "source_branch": branch,
                        "target_branch": target,
                        "sha": "a" * 40,
                        "description": payload.get("description", ""),
                        "web_url": f"https://gitlab.com/{project}/-/merge_requests/{number}",
                        "state": "opened",
                    }
                )
                item.update(title=payload["title"], project=project)
                self.items[number] = item
                self.reviews[number], self.approvals[number] = [], []
                return 201, item
            if method == "GET":
                branch = query.get("head" if github else "source_branch", [None])[0]
                if github and branch is not None:
                    branch = branch.removeprefix(project.split("/")[0] + ":")
                state = query.get("state", ["open" if github else "opened"])[0]
                return 200, [
                    item
                    for item in self.items.values()
                    if item["project"] == project
                    and item["state"] == state
                    and (
                        branch is None
                        or branch == (item["head"]["ref"] if github else item["source_branch"])
                    )
                ]
            return 405, {}
        number = int(number)
        item = self.items.get(number)
        if item is None or item["project"] != project:
            return 404, {}
        if subresource:
            if method != "GET":
                return 405, {}
            return (
                200,
                self.reviews[number] if github else {"approved_by": self.approvals[number]},
            )
        if method == "GET":
            return 200, item
        if method == ("PATCH" if github else "PUT"):
            for key in ("title", "body" if github else "description", "state"):
                if key in payload:
                    item[key] = payload[key]
            target_key = "base" if github else "target_branch"
            if target_key in payload:
                item[target_key] = {"ref": payload[target_key]} if github else payload[target_key]
            return 200, item
        return 405, {}
