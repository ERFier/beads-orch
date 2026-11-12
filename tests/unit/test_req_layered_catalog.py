"""Catalog coverage and scope boundaries for ADR-0086."""

from __future__ import annotations

import ast
import importlib
import json
import string
import tomllib
from pathlib import Path

import beads_orch
from beads_orch.app import archive
from beads_orch.platform import config, confkeys, hooks, schedule, secrets

PACKAGE = Path(beads_orch.__file__).parent


def _template_paths():
    """Render init's substitutions and generalise named tables, not setting names."""
    paths = set()

    def leaves(value, parts):
        if isinstance(value, dict) and value:
            for name, child in value.items():
                segment = (
                    "*"
                    if parts
                    in {
                        ("repos",),
                        ("roles",),
                        ("tools",),
                        ("profiles",),
                        ("schedule", "windows"),
                        ("notify", "events"),
                    }
                    else name
                )
                leaves(child, (*parts, segment))
        else:
            paths.add(".".join(parts))

    for name in ("orch.toml", "orch-workspace.toml"):
        text = (PACKAGE / "templates" / name).read_text(encoding="utf-8")
        text = string.Template(text).safe_substitute(
            repo=json.dumps("app"), base_branch=json.dumps("main"), test_command=json.dumps("")
        )
        # The repo placeholder is also used as an unquoted TOML table segment.
        leaves(tomllib.loads(text), ())
    return paths


def _literal_reads(module):
    """Scan get/subscript reads on the readers' known configuration tables.

    Function-specific aliases distinguish pipeline/approval/candidate tables and
    the two uses of `table` in schedule.load. Literal loop keys and _known lists
    are included because those readers also validate keys through variables.
    No source is executed by this scan.
    """
    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    result = set()
    aliases = {
        "general": "general",
        "ws": "workspace",
        "repo": "repos.*",
        "r": "repos.*",
        "entry": "repos.*",
        "sys_entry": "repos.*",
        "rc": "roles.*",
        "target": "roles.*",
        "t": "tools.*",
        "rule": "repos.*.gate_rules",
        "host": "host",
        "schedule": "schedule",
    }
    table_paths = {
        "_check_approval_table": "repos.*.approval",
        "_check_pipeline_table": "repos.*.pipeline",
        "_check_candidates": "candidates",
        "check_notify_table": "notify.events",
        "check_tables": "secrets",
        "_check_gate_backends": "repos.*.gate_backend_options.*",
    }
    for function in ast.walk(tree):
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        names = dict(aliases)
        if function.name in table_paths:
            names["table"] = table_paths[function.name]
        if module is schedule and function.name == "load":
            names["data"] = ""
        if module is config and function.name == "load":
            names["data"] = ""
        if module is config and function.name == "check_notify_table":
            names["settings"] = "notify.events.*"
        windows_line = next(
            (
                n.lineno
                for n in ast.walk(function)
                if isinstance(n, ast.Constant) and n.value == "schedule.windows"
            ),
            float("inf"),
        )

        def path(node, function=function, windows_line=windows_line, names=names):
            if isinstance(node, ast.Name):
                if module is schedule and function.name == "load" and node.id == "table":
                    return "schedule.windows.*" if node.lineno > windows_line else "profiles.*"
                return names.get(node.id)
            if isinstance(node, ast.Attribute) and node.attr in {
                "workspace",
                "general",
                "repos",
                "roles",
                "tools",
                "notify",
                "plugins",
                "secrets",
            }:
                return node.attr
            if isinstance(node, ast.Subscript):
                parent = path(node.value)
                if parent is not None:
                    key = node.slice.value if isinstance(node.slice, ast.Constant) else "*"
                    if isinstance(key, str):
                        return f"{parent}.{key}" if parent else key
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get"
                and node.args
            ):
                parent = path(node.func.value)
                key = node.args[0]
                if (
                    parent is not None
                    and isinstance(key, ast.Constant)
                    and isinstance(key.value, str)
                ):
                    return f"{parent}.{key.value}" if parent else key.value
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "_table"
                and len(node.args) > 1
            ):
                section = node.args[1]
                if isinstance(section, ast.Constant) and isinstance(section.value, str):
                    return section.value
            return None

        for node in ast.walk(function):
            if (
                isinstance(node, ast.Subscript)
                and isinstance(node.ctx, ast.Load)
                and isinstance(node.slice, ast.Constant)
                or isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get"
            ):
                key = path(node)
                if key is not None:
                    result.add(key)
            if (
                isinstance(node, ast.For)
                and isinstance(node.target, ast.Name)
                and isinstance(node.iter, (ast.Tuple, ast.List))
            ):
                values = [
                    x.value
                    for x in node.iter.elts
                    if isinstance(x, ast.Constant) and isinstance(x.value, str)
                ]
                for read in ast.walk(node):
                    if (
                        isinstance(read, ast.Subscript)
                        and isinstance(read.ctx, ast.Load)
                        and isinstance(read.slice, ast.Name)
                        and read.slice.id == node.target.id
                    ):
                        parent = path(read.value)
                        if parent is not None:
                            result.update(f"{parent}.{value}" for value in values)
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "_known"
            ):
                parent = path(node.args[0])
                if parent is not None:
                    result.update(f"{parent}.{x.value}" for x in node.args[1].elts)
            if (
                isinstance(node, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "known" for t in node.targets)
                and isinstance(node.value, ast.Tuple)
                and "table" in names
            ):
                result.update(f"{names['table']}.{x.value}" for x in node.value.elts)
    return result


def test_req443_catalog_is_complete():
    # Import all built-in feature registrants, even when this file runs alone.
    for name in (
        "app.candidates",
        "adapters.notify",
        "app.gitops",
        "app.pipeline",
        "adapters.gatebackends",
    ):
        importlib.import_module(f"beads_orch.{name}")
    required = _template_paths()
    for module in (config, schedule, secrets):
        required.update(_literal_reads(module))
    required.update(".".join(key) for key in secrets.SECRET_KEYS)
    required.update(path for feature in hooks.FEATURES for path in feature.keys)
    missing = sorted(
        path for path in required if confkeys.lookup(path) is None and not confkeys.is_prefix(path)
    )
    assert not missing, "Undeclared configuration keys:\n" + "\n".join(missing)


def test_req444_tool_command_in_team_file():
    assert not confkeys.allowed("tools.claude.cmd", "team")
    assert confkeys.lookup("tools.claude.cmd").allowed_scopes() == ("machine", "workspace")


def test_req444_approval_in_user_file():
    assert not confkeys.allowed("repos.app.approval", "user")
    assert confkeys.lookup("repos.app.approval").allowed_scopes() == ("workspace",)


def test_req444_gate_command_scopes():
    path = "repos.app.test_command"
    assert tuple(scope for scope in confkeys.SCOPES if confkeys.allowed(path, scope)) == (
        "workspace",
        "repo",
    )


def test_req444_secret_keys_have_class_secret():
    for path in (".".join(key) for key in secrets.SECRET_KEYS):
        key = confkeys.lookup(path)
        assert key.cls == "secret" and key.secret
    service = confkeys.lookup("secrets.keyring_service")
    assert service.cls == "secret" and not service.secret


def test_req448_workspace_keeps_every_key():
    for path in _template_paths():
        if not path.startswith(("host.", "schedule.", "profiles.")):
            assert confkeys.allowed(path, "workspace"), path


def test_req439_default_gate_shell():
    assert confkeys.lookup("general.gate_shell").default is config.DEFAULT_GATE_SHELL


def test_req439_openspec_defaults_match_archive():
    assert confkeys.lookup("repos.*.openspec_archive").default == archive.DEFAULT_ARCHIVE
    assert confkeys.lookup("repos.*.openspec_validate").default == archive.DEFAULT_VALIDATE
