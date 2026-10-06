"""The main loop: work-package sync, human-task notices, picking and dispatching tickets."""

from __future__ import annotations

import subprocess
import time

from . import archive, kinds, specs  # noqa: F401 - register the built-in kinds
from .beads import bd_close, issue, label_rm, labels, open_issues, ready, role_of
from .config import C, all_dbs, key, level_of
from .gitops import ensure_excludes
from .hooks import KINDS, load_plugins
from .notify import notify
from .state import load_state, save_state
from .util import log

HOLD_LABELS = {"awaiting-review", "needs-human", "ready-to-merge", "awaiting-repo"}


def sync_work_packages(s):
    """A system work package is done when no open ticket remains below its repo epic."""
    for sys_tid, wp in list(s["wps"].items()):
        prefix = wp["epic"] + "."
        if any(x["id"].startswith(prefix) for x in open_issues(wp["db"])):
            continue
        bd_close(wp["db"], wp["epic"], "All tickets done")
        label_rm(C.system, sys_tid, "awaiting-repo")
        bd_close(C.system, sys_tid, f"Done in {wp['db']} (epic {wp['epic']})")
        del s["wps"][sys_tid]
        log(f"{sys_tid}: work package finished in {wp['db']}")


def notify_human_tasks(s):
    for db in all_dbs():
        for r in ready(db):
            if (
                "human-task" in (r.get("labels") or labels(issue(db, r["id"])))
                and key(db, r["id"]) not in s["notified"]
            ):
                notify(
                    f"{r['id']} ({db}): {r.get('title', '')}\nClose it with bd when done.",
                    "Task for you",
                )
                s["notified"].append(key(db, r["id"]))


def next_ticket():
    for db in all_dbs():
        for r in ready(db):
            i = issue(db, r["id"])
            if i.get("status", "open") != "open" or HOLD_LABELS & set(labels(i)):
                continue
            role = role_of(i)
            if role in C.roles and C.roles[role].get("level", "repo") == level_of(db):
                return db, i, role
    return None, None, None


def run(once=False, max_tickets=None):
    from .kinds import needs_human

    load_plugins()
    ensure_excludes()
    done = 0
    while max_tickets is None or done < max_tickets:
        s = load_state()
        sync_work_packages(s)
        specs.sync_specs(s)
        notify_human_tasks(s)
        save_state(s)
        db, i, role = next_ticket()
        if not i:
            if once:
                break
            time.sleep(C.general.get("poll_s", 30))
            continue
        rc = C.roles[role]
        proc = KINDS.get(rc.get("kind", ""))
        try:
            if not proc:
                needs_human(db, i["id"], f"no processor for kind {rc.get('kind')!r}")
            else:
                proc(db, i, role, rc, s)
        except subprocess.CalledProcessError as e:
            log(f"{i['id']}: error in {e.cmd}: {e.stderr}")
            needs_human(db, i["id"], "dispatcher error, see log")
        save_state(s)
        done += 1
