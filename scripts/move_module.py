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
# ADRs record history; the codemod's own test names old paths in its fixtures.
KEEP_AS_WRITTEN = ("docs/adr/", "tests/integration/test_move_module.py")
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
        if notes:  # keep noqa, type-ignore and other notes on every rewritten line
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


def _split_lines(src: str) -> list[str]:
    lines = src.split("\n")
    return [x + "\n" for x in lines[:-1]] + ([lines[-1]] if lines[-1] else [])


def _defines(node: ast.stmt) -> set[str]:
    """Top-level names a statement binds (defs, classes, assignment targets)."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return {node.name}
    if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        return {n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name)}
    return set()


def _start(node: ast.stmt) -> int:
    decos = getattr(node, "decorator_list", [])
    return min([node.lineno, *(d.lineno for d in decos)])


def _top_imports(tree: ast.Module) -> list[ast.Import | ast.ImportFrom]:
    return [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]


def _offsets(lines: list[str]) -> list[int]:
    out, pos = [], 0
    for x in lines:
        out.append(pos)
        pos += len(x)
    return out


def _off(lines: list[str], starts: list[int], line: int, col: int) -> int:
    """Character offset of ast position (1-based line, UTF-8 byte column)."""
    return starts[line - 1] + len(lines[line - 1].encode("utf-8")[:col].decode("utf-8"))


def _apply(src: str, edits: list[tuple[int, int, str]]) -> str:
    for a, b, text in sorted(edits, key=lambda e: (e[0], e[1]), reverse=True):
        src = src[:a] + text + src[b:]
    return src


def rewrite_names(
    src_root: Path, path: Path, old: str, new: str, names: frozenset[str]
) -> tuple[str, list[str]]:
    """Point every use of `names` of module `old` at module `new` in one Python file.

    Covers `from old import a, b` (split in two), `M.a` and `setattr(M, "a")`/`patch.object(M,
    "a")` where M is bound to module `old` (an import of the new module is added after M's own
    import), and dotted strings `old.a`."""
    src = path.read_text(encoding="utf-8")
    tree = ast.parse(src)
    lines = _split_lines(src)
    starts = _offsets(lines)
    pkg = package_of(src_root, path) if src_root in path.parents else []
    old_parent, old_base = old.rsplit(".", 1)
    new_parent, new_base = new.rsplit(".", 1)
    bound = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    bound |= {
        a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names
    }
    edits: list[tuple[int, int, str]] = []
    warns: list[str] = []
    aliases: dict[str, list[ast.stmt]] = {}  # a name bound to module old -> imports binding it
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            absmod = resolve(pkg, node.level, node.module) if node.level else (node.module or "")
            if absmod == old_parent:
                for a in node.names:
                    if a.name == old_base:
                        aliases.setdefault(a.asname or a.name, []).append(node)
            if absmod != old or not any(a.name in names for a in node.names):
                continue
            keep = [a for a in node.names if a.name not in names]
            moved = [a for a in node.names if a.name in names]
            m = re.match(r"\s*", lines[node.lineno - 1])
            indent = m.group(0) if m else ""
            stmts = [_from(path, pkg, node.level, new, ", ".join(_alias(a) for a in moved))]
            if keep:
                stmts.insert(
                    0, _from(path, pkg, node.level, old, ", ".join(_alias(a) for a in keep))
                )
            original = "".join(lines[node.lineno - 1 : node.end_lineno])
            notes = _comments(original)
            text = "".join(indent + s + (f"  {notes}" if notes else "") + "\n" for s in stmts)
            a0 = starts[node.lineno - 1]
            b0 = starts[node.end_lineno - 1] + len(lines[node.end_lineno - 1])  # type: ignore[operator]
            edits.append((a0, b0, text))
        elif isinstance(node, ast.Import):
            for a in node.names:
                if a.name == old and a.asname:
                    aliases.setdefault(a.asname, []).append(node)
    if aliases:
        alias_new = (
            new_base if new_base not in bound else f"{new_parent.rsplit('.', 1)[-1]}_{new_base}"
        )
        used: set[str] = set()
        for node in ast.walk(tree):
            ref: ast.Name | None = None
            if (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id in aliases
                and node.attr in names
            ):
                ref = node.value
            elif (
                isinstance(node, ast.Call)
                and len(node.args) >= 2
                and isinstance(node.args[0], ast.Name)
                and node.args[0].id in aliases
                and isinstance(node.args[1], ast.Constant)
                and node.args[1].value in names
            ):
                ref = node.args[0]
            if ref is None:
                continue
            used.add(ref.id)
            a0 = _off(lines, starts, ref.lineno, ref.col_offset)
            b0 = _off(lines, starts, ref.end_lineno or ref.lineno, ref.end_col_offset or 0)
            edits.append((a0, b0, alias_new))
        for node in [n for name in used for n in aliases[name]]:
            m = re.match(r"\s*", lines[node.lineno - 1])
            indent = m.group(0) if m else ""
            level = node.level if isinstance(node, ast.ImportFrom) else 0
            nm = new_base + (f" as {alias_new}" if alias_new != new_base else "")
            stmt = indent + _from(path, pkg, level, new_parent, nm) + "\n"
            at = starts[node.end_lineno - 1] + len(lines[node.end_lineno - 1])  # type: ignore[operator]
            edits.append((at, at, stmt))
    result = _apply(src, edits)
    alt = "|".join(re.escape(n) for n in sorted(names))
    result = re.sub(rf"\b{re.escape(old)}\.({alt})\b", rf"{new}.\1", result)
    return result, warns


def _drop_imports(src: str, pkg: list[str], module: str, names: set[str]) -> tuple[str, bool]:
    """`src` without the `names` its top-level `from <module> import ...` statements import."""
    tree = ast.parse(src)
    lines = _split_lines(src)
    edits = []
    for node in _top_imports(tree):
        if not isinstance(node, ast.ImportFrom):
            continue
        absmod = resolve(pkg, node.level, node.module) if node.level else (node.module or "")
        if absmod != module or not any(a.name in names for a in node.names):
            continue
        keep = [a for a in node.names if a.name not in names]
        text = ""
        if keep:
            target = node.module or ""
            text = fmt_from(node.level, target, ", ".join(_alias(a) for a in keep)) + "\n"
        edits.append((node.lineno, node.end_lineno or node.lineno, text))
    for a, b, text in sorted(edits, reverse=True):
        lines[a - 1 : b] = [text]
    return "".join(lines), bool(edits)


def split(
    root: Path,
    old_rel: str,
    new_rel: str,
    names: list[str],
    *,
    doc: str = "",
    dry_run: bool = False,
) -> tuple[list[Path], list[str]]:
    """Move top-level `names` of module `old_rel` into module `new_rel` (made, or appended to).

    Each moved statement takes the comments and blank lines above it. The new module gets the
    old module's imports (re-levelled); the old one imports every moved name. Run `ruff check
    --fix` afterwards: it drops the imports neither side uses, so no old path re-exports a name."""
    src = root / "src" / PKG
    old, new = f"{PKG}.{old_rel}", f"{PKG}.{new_rel}"
    src_file, dst_file = mod_path(src, old_rel), mod_path(src, new_rel)
    if not src_file.is_file():
        raise SystemExit(f"no module {src_file}")
    for parent in reversed(dst_file.relative_to(src).parents[:-1]):
        if not (src / parent / "__init__.py").exists():
            raise SystemExit(f"package {src / parent} missing: create it first")
    text = src_file.read_text(encoding="utf-8")
    tree = ast.parse(text)
    lines = _split_lines(text)
    wanted = set(names)
    picked: list[tuple[int, int]] = []  # 1-based inclusive line ranges, in order
    seen: set[str] = set()
    for i, node in enumerate(tree.body):
        got = _defines(node)
        if not got & wanted:
            continue
        if not got <= wanted:
            raise SystemExit(f"{src_file}:{node.lineno} also binds {sorted(got - wanted)}")
        seen |= got
        first = tree.body[i - 1].end_lineno + 1 if i else _start(node)  # type: ignore[operator]
        picked.append((first, node.end_lineno or node.lineno))
    if wanted - seen:
        raise SystemExit(f"not top-level names of {old_rel}: {sorted(wanted - seen)}")
    pkg_old, pkg_new = package_of(src, src_file), package_of(src, dst_file)
    # imports inside the moved code (lazy ones) were written for the old place: re-level them
    moved_lines = list(lines)
    for imp in ast.walk(tree):
        if not (isinstance(imp, ast.ImportFrom) and imp.level and imp.col_offset):
            continue
        if not any(a <= imp.lineno <= b for a, b in picked):
            continue
        if imp.lineno != imp.end_lineno:
            raise SystemExit(f"{src_file}:{imp.lineno}: multi-line import in moved code")
        absmod = resolve(pkg_old, imp.level, imp.module)
        lv, mod = relative(pkg_new, absmod)
        text = moved_lines[imp.lineno - 1]
        head = text[: imp.col_offset] + fmt_from(lv, mod, ", ".join(_alias(a) for a in imp.names))
        notes = _comments(text)
        moved_lines[imp.lineno - 1] = head + (f"  {notes}" if notes else "") + "\n"
    body = "".join("".join(moved_lines[a - 1 : b]).strip("\n") + "\n\n\n" for a, b in picked)
    imports = []
    for node in _top_imports(tree):
        if isinstance(node, ast.ImportFrom) and node.level:
            absmod = resolve(pkg_old, node.level, node.module)
            if absmod == new:  # the target's own names need no import there
                continue
            lv, mod = relative(pkg_new, absmod)
            imports.append(fmt_from(lv, mod, ", ".join(_alias(a) for a in node.names)))
        elif isinstance(node, ast.ImportFrom) and node.module == new:
            continue
        else:
            imports.append(ast.unparse(node))
    head = "".join(x + "\n" for x in imports)
    if dst_file.exists():
        cur = dst_file.read_text(encoding="utf-8")
        cur, _ = _drop_imports(cur, pkg_new, old, wanted)  # the names are defined here now
        ctree = ast.parse(cur)
        clines = _split_lines(cur)
        last = max((n.end_lineno or 0) for n in _top_imports(ctree)) if _top_imports(ctree) else 0
        have = {ast.unparse(n) for n in _top_imports(ctree)}
        head = "".join(x + "\n" for x in imports if x not in have)
        out = "".join(clines[:last]) + head + "".join(clines[last:]).rstrip("\n") + "\n\n\n" + body
    else:
        out = f'"""{doc or "Moved from " + old_rel}"""\n\n' + head + "\n\n" + body
    out = out.rstrip("\n") + "\n"
    keep = [x for j, x in enumerate(lines, 1) if not any(a <= j <= b for a, b in picked)]
    last = max((n.end_lineno or 0) for n in _top_imports(tree))
    lv, mod = relative(pkg_old, new)
    back = fmt_from(lv, mod, ", ".join(sorted(wanted))) + "\n"
    rest = "".join(keep[:last]) + back + re.sub(r"\n{4,}", "\n\n\n", "".join(keep[last:]))
    changed = [src_file.relative_to(root), dst_file.relative_to(root)]
    if not dry_run:
        dst_file.write_text(out, encoding="utf-8")
        src_file.write_text(rest.rstrip("\n") + "\n", encoding="utf-8")
        subprocess.run(["git", "add", "-N", str(dst_file)], check=False, cwd=root)
    warns: list[str] = []
    me = Path(__file__).resolve()
    frozen = frozenset(wanted)
    for path in [p for top in SCAN for p in sorted((root / top).rglob("*.py"))]:
        rel = path.relative_to(root).as_posix()
        if "__pycache__" in path.parts or path.resolve() == me or rel.startswith(KEEP_AS_WRITTEN):
            continue
        if path in (src_file, dst_file):
            continue
        before = path.read_text(encoding="utf-8")
        after, w = rewrite_names(src, path, old, new, frozen)
        warns += w
        if after != before:
            changed.append(path.relative_to(root))
            if not dry_run:
                path.write_text(after, encoding="utf-8")
    for path in [p for top in SCAN for p in sorted((root / top).rglob("*.md"))]:
        if path.relative_to(root).as_posix().startswith(KEEP_AS_WRITTEN):
            continue
        before = path.read_text(encoding="utf-8")
        alt = "|".join(re.escape(n) for n in sorted(wanted))
        after = re.sub(rf"\b{re.escape(old)}\.({alt})\b", rf"{new}.\1", before)
        if after != before:
            changed.append(path.relative_to(root))
            if not dry_run:
                path.write_text(after, encoding="utf-8")
    return changed, warns


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("old", help="dotted path below beads_orch, e.g. config")
    ap.add_argument("new", help="new dotted path below beads_orch, e.g. platform.config")
    ap.add_argument("--names", help="comma-separated top-level names: move only these (a split)")
    ap.add_argument("--doc", default="", help="docstring of a module the split creates")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if a.names:
        names = [n for n in a.names.split(",") if n]
        changed, warns = split(ROOT, a.old, a.new, names, doc=a.doc, dry_run=a.dry_run)
    else:
        changed, warns = move(ROOT, a.old, a.new, dry_run=a.dry_run)
    print(f"{len(changed)} files changed")
    for p in changed:
        print(" ", p)
    for w in warns:
        print("WARN", w)
    print(
        "next: ruff check --fix . && ruff format . && "
        "python -m pytest -q tests/unit/test_layer_membership.py"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
