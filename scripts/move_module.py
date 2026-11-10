"""Move a module of beads_orch to a new dotted path and rewrite every import (ADR-0168 Decision 5).

    python scripts/move_module.py config platform.config [--dry-run]

Rewrites, in src/, tests/, scripts/, docs/ and pyproject.toml:
- `from beads_orch import config` / `from . import config` (any level, also in lists),
- `import beads_orch.config` and `from beads_orch.config import X` / `from .config import X`,
- the moved module's own relative imports (its package depth changes),
- strings and dotted names `beads_orch.config.` / `beads_orch.config"` (mock.patch targets, docs),
- module names in pyproject.toml (the mypy overrides).
This script itself and the ADRs under docs/adr/ (records of their time) are never rewritten.
Module-object monkeypatches (`monkeypatch.setattr(config, ...)`) need no change when the basename
stays. Prints every file it changed and every line it could not rewrite safely.
"""

from __future__ import annotations

import argparse
import ast
import io
import re
import subprocess
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = "beads_orch"
SCAN = ("src", "tests", "scripts", "docs")
ROOT_FILES = ("pyproject.toml",)  # mypy overrides name modules
KEEP_AS_WRITTEN = ("docs/adr/",)
TEXT = frozenset({".md", ".toml", ".yaml", ".yml", ".txt", ".cfg"})


def mod_path(src: Path, dotted: str) -> Path:
    return src.joinpath(*dotted.split(".")).with_suffix(".py")


def package_of(src: Path, path: Path) -> list[str]:
    """Package parts of a file under src/ (['beads_orch', 'platform'] for platform/config.py)."""
    return list(path.relative_to(src.parent).with_suffix("").parts[:-1])


def resolve(pkg: list[str], level: int, module: str | None) -> str:
    base = pkg[: len(pkg) - (level - 1)] if level else []
    return ".".join([*base, *(module.split(".") if module else [])])


def relative(from_pkg: list[str], target: str) -> tuple[int, str]:
    """Shortest relative form of absolute `target` seen from package `from_pkg`."""
    t = target.split(".")
    common = 0
    while common < min(len(from_pkg), len(t)) and from_pkg[common] == t[common]:
        common += 1
    level = len(from_pkg) - common + 1
    return level, ".".join(t[common:])


def fmt_from(level: int, module: str, names: str) -> str:
    return (
        f"from {'.' * level}{module} import {names}" if level else f"from {module} import {names}"
    )


def rewrite_python(
    src_root: Path, path: Path, old: str, new: str, moved_file: Path | None
) -> tuple[str, list[str]]:
    """Return new source and warnings. `old`/`new` are absolute dotted names (beads_orch.x)."""
    src = path.read_text(encoding="utf-8")
    tree = ast.parse(src)
    # Split on "\n" only: ast counts lines that way, str.splitlines also breaks at \f, \u2028 ...
    lines = src.split("\n")
    lines = [x + "\n" for x in lines[:-1]] + ([lines[-1]] if lines[-1] else [])
    pkg_now = package_of(src_root, path) if src_root in path.parents else []
    # The moved file sits at its new place; its relative imports were written for the old place.
    pkg_then = (
        package_of(src_root, mod_path(src_root, old.split(".", 1)[1]))
        if path == moved_file
        else pkg_now
    )
    old_parent, old_base = old.rsplit(".", 1)
    new_parent, new_base = new.rsplit(".", 1)
    edits: list[tuple[int, int, str]] = []
    warns: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        if node.lineno != node.end_lineno and isinstance(node, ast.Import):
            warns.append(f"{path}:{node.lineno}: multi-line import, check by hand")
        m = re.match(r"\s*", lines[node.lineno - 1])
        indent = m.group(0) if m else ""
        if isinstance(node, ast.Import):
            out, changed = [], False
            for a in node.names:
                if a.name == old or a.name.startswith(old + "."):
                    alias = a.asname or (old_base if a.name == old and new_base != old_base else "")
                    out.append(
                        f"import {new + a.name[len(old) :]}" + (f" as {alias}" if alias else "")
                    )
                    changed = True
                    if not a.asname:
                        warns.append(
                            f"{path}:{node.lineno}: dotted `import {a.name}`; check its uses"
                        )
                else:
                    out.append(f"import {a.name}" + (f" as {a.asname}" if a.asname else ""))
            if changed:
                edits.append(
                    (
                        node.lineno,
                        node.end_lineno or node.lineno,
                        indent + ("\n" + indent).join(out) + "\n",
                    )
                )
            continue
        absmod = resolve(pkg_then, node.level, node.module) if node.level else (node.module or "")
        stmts: list[str] = []
        names = node.names
        if absmod == old or absmod.startswith(old + "."):
            target = new + absmod[len(old) :]
            stmts.append(
                _from(path, pkg_now, node.level, target, ", ".join(_alias(a) for a in names))
            )
        elif absmod == old_parent and any(a.name == old_base for a in names):
            keep = [a for a in names if a.name != old_base]
            moved = [a for a in names if a.name == old_base]
            if keep:
                stmts.append(
                    _from(path, pkg_now, node.level, absmod, ", ".join(_alias(a) for a in keep))
                )
            for a in moved:
                alias2 = a.asname or (old_base if new_base != old_base else None)
                nm = new_base + (f" as {alias2}" if alias2 and alias2 != new_base else "")
                stmts.append(_from(path, pkg_now, node.level, new_parent, nm))
        elif path == moved_file and node.level:
            stmts.append(
                _from(path, pkg_now, node.level, absmod, ", ".join(_alias(a) for a in names))
            )
        else:
            continue
        edits.append(
            (node.lineno, node.end_lineno or node.lineno, "".join(indent + s + "\n" for s in stmts))
        )
    for start, end, text in sorted(edits, reverse=True):
        original = "".join(lines[start - 1 : end])
        notes = _comments(original)
        if notes:  # keep `# noqa`, `# type: ignore` and other notes on every rewritten line
            text = "".join(f"{x}  {notes}\n" for x in text.rstrip("\n").split("\n"))
        if _code(text) == _code(original):
            continue
        lines[start - 1 : end] = [text]
    result = "".join(lines)
    result = re.sub(rf"\b{re.escape(old)}(?=[.\"'\s:)\]])", new, result)
    return result, warns


def _comments(text: str) -> str:
    """The comments of a statement's source, joined; "" when it has none."""
    try:
        toks = tokenize.generate_tokens(io.StringIO(text).readline)
        return "  ".join(tok.string for tok in toks if tok.type == tokenize.COMMENT)
    except (tokenize.TokenError, IndentationError):
        return ""


def _code(text: str) -> str:
    """A statement's source without comments and whitespace, to see whether a rewrite changes it."""
    return re.sub(r"#[^\n]*|[\s()]|,(?=\s*[)\n])", "", text)


def _alias(a: ast.alias) -> str:
    return a.name + (f" as {a.asname}" if a.asname else "")


def _from(path: Path, pkg_now: list[str], level: int, target: str, names: str) -> str:
    if level and pkg_now:
        lv, mod = relative(pkg_now, target)
        return fmt_from(lv, mod, names)
    return fmt_from(0, target, names)


def move(
    root: Path, old_rel: str, new_rel: str, *, dry_run: bool = False
) -> tuple[list[Path], list[str]]:
    """Move module `old_rel` to `new_rel` (dotted, below beads_orch) in the tree at `root`.

    Returns (changed files relative to root, warnings). Raises SystemExit on a refused move."""
    src = root / "src" / PKG
    old, new = f"{PKG}.{old_rel}", f"{PKG}.{new_rel}"
    src_file, dst_file = mod_path(src, old_rel), mod_path(src, new_rel)
    if not src_file.is_file():
        raise SystemExit(f"no module {src_file}")
    if dst_file.exists():
        raise SystemExit(f"{dst_file} exists: merge by hand")
    for parent in reversed(dst_file.relative_to(src).parents[:-1]):
        init = src / parent / "__init__.py"
        if not init.exists():
            raise SystemExit(f"package {init.parent} missing: create it first")
    if not dry_run:
        subprocess.run(["git", "mv", str(src_file), str(dst_file)], check=True, cwd=root)
    moved = None if dry_run else dst_file
    changed: list[Path] = []
    warns: list[str] = []
    roots = [p for p in (root / f for f in ROOT_FILES) if p.is_file()]
    me = Path(__file__).resolve()
    for path in roots + [p for top in SCAN for p in sorted((root / top).rglob("*"))]:
        rel = path.relative_to(root).as_posix()
        if not path.is_file() or "__pycache__" in path.parts or path.resolve() == me:
            continue
        if rel.startswith(KEEP_AS_WRITTEN):  # ADRs record history; their paths stay
            continue
        before = path.read_text(encoding="utf-8") if path.suffix in TEXT | {".py"} else None
        if before is None:
            continue
        if path.suffix == ".py":
            text, w = rewrite_python(src, path, old, new, moved)
            warns += w
        else:
            text = re.sub(rf"\b{re.escape(old)}\b", new, before)
        if text != before:
            changed.append(path.relative_to(root))
            if not dry_run:
                path.write_text(text, encoding="utf-8")
    return changed, warns


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("old", help="dotted path below beads_orch, e.g. config")
    ap.add_argument("new", help="new dotted path below beads_orch, e.g. platform.config")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    changed, warns = move(ROOT, a.old, a.new, dry_run=a.dry_run)
    print(f"{len(changed)} files changed")
    for p in changed:
        print(" ", p)
    for w in warns:
        print("WARN", w)
    print(
        "next: ruff check --fix . && ruff format . && "
        "python tests/unit/test_legacy_ratchet.py --write"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
