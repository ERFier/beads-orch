"""The delegate kind: hand a ticket to another role.

Moved from `kinds` in legacy-dissolution P2-10; shared helpers are in `common`.
"""

from __future__ import annotations

from ...adapters.beads.bd import (
    bd_create,
    claimed,
    ensure_ticket,
    label_add,
    label_value,
)
from ...core.units import (
    WorkPackageRecord,
)
from ...platform.config import (
    C,
    is_system_level,
)
from ...platform.hooks import emit, kind
from ...platform.util import log
from ...store.work_packages import StateWorkPackages
from ..gitops import (
    needs_human,
)

# ------------------------------------------------------------------ delegate


@kind("delegate")
def process_delegate(db, i, role, rc, s):
    tid, target = i["id"], label_value(i, "repo:")
    if target not in C.repos or is_system_level(target):
        return needs_human(db, tid, f"work package without a valid repo: label ({target})")
    if not claimed(db, tid):
        return
    sysr = C.repos[C.system]
    desc = (
        f"Work package {tid} from {C.system}.\n\n{i.get('description', '')}\n\n"
        f"System references: {C.system} ({sysr.get('adr_dir')}, "
        f"{sysr.get('contracts_file')}, {sysr.get('security_dir')})."
    )
    epic = ensure_ticket(
        target,
        f"wp-epic:{db}:{tid}",
        i.get("title", tid),
        desc,
        [f"upstream:{tid}"],
        i.get("priority", 2),
        None,
        "epic",
        create=bd_create,
    )
    plan = ensure_ticket(
        target,
        f"wp-plan:{db}:{tid}",
        f"Refine work package {tid}",
        desc,
        ["role:plan"],
        i.get("priority", 2),
        epic,
        create=bd_create,
    )
    StateWorkPackages(s).delegate(WorkPackageRecord(db=C.system, key=tid, target=target, epic=epic))
    label_add(db, tid, "awaiting-repo")
    log(f"{tid}: delegated to {target} as epic {epic} (planning {plan})")
    emit("delegated", db=db, ticket=i, target=target, epic=epic)
