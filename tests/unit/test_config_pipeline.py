"""Placeholder validation of pipeline command templates (ADR-0026 Decision 4)."""

from __future__ import annotations

import pytest

from beads_orch.config import PIPELINE_PLACEHOLDERS, ConfigError, _check_placeholders

W = "orch.toml: [pipeline]"
COMMANDS = PIPELINE_PLACEHOLDERS["commands"]


def check(template, allowed=COMMANDS, key="commands.install"):
    _check_placeholders(W, key, template, allowed)


@pytest.mark.parametrize(
    "template",
    ["pipx install 'x @ git+file://{repo}@{tag}'", "echo {{literal}} {change}", "echo plain"],
)
def test_valid_templates_pass(template):
    check(template)


def test_unknown_placeholder_lists_allowed():
    with pytest.raises(ConfigError) as e:
        check("echo {nope}")
    assert str(e.value) == (
        f"{W} commands.install: unknown placeholder {{nope}}; "
        "allowed: {version}, {tag}, {change}, {repo}"
    )


def test_placeholder_not_allowed_in_key():
    with pytest.raises(ConfigError, match=r"validate_command: unknown placeholder \{tag\}"):
        check("run {tag}", PIPELINE_PLACEHOLDERS["validate_command"], "validate_command")


@pytest.mark.parametrize(
    "template, raw",
    [
        ("{repo.__class__}", "repo.__class__"),
        ("{change.__init__}", "change.__init__"),
        ("{0}", "0"),
        ("{}", ""),
        ("{tag!r}", "tag!r"),
        ("{tag:>99}", "tag:>99"),
        ("{repo[0]}", "repo[0]"),
    ],
)
def test_non_plain_names_rejected(template, raw):
    with pytest.raises(ConfigError) as e:
        check(template)
    assert str(e.value) == f"{W} commands.install: placeholder {{{raw}}} must be a plain name"


@pytest.mark.parametrize("template", ["echo {tag", "echo tag}"])
def test_bad_syntax(template):
    with pytest.raises(
        ConfigError, match=r"^orch.toml: \[pipeline\] commands.install: bad placeholder syntax: "
    ):
        check(template)


# --- [repos.<db>.pipeline] table (REQ-149) ---

import os  # noqa: E402

from beads_orch.config import PIPELINE_DEFAULTS, Config  # noqa: E402

PW = "orch.toml: [repos.sys.pipeline]"
ROLES = '[roles.propose]\nkind = "work"\nlevel = "repo"\ntool = "t"\n'


def write(tmp_path, pipeline="", repo_extra="", head="", roles=ROLES):
    p = tmp_path / "orch.toml"
    p.write_text(
        f'{head}\n[workspace]\nsystem_repo = "sys"\n[repos.sys]\npath = "sys"\n{repo_extra}\n'
        f"{pipeline}\n[roles]\n{roles}\n",
        encoding="utf-8",
    )
    return p


def load(tmp_path, pipeline="", **kw):
    return Config().load(write(tmp_path, pipeline, **kw))


def table(body):
    return f"[repos.sys.pipeline]\n{body}\n"


def fails(tmp_path, body, message, **kw):
    with pytest.raises(ConfigError) as e:
        load(tmp_path, table(body), **kw)
    assert str(e.value) == message


@pytest.mark.req("REQ-149")
def test_absent_table_gives_no_pipelines(tmp_path):
    assert load(tmp_path).pipelines == {}


@pytest.mark.req("REQ-149")
def test_defaults_filled(tmp_path):
    cfg = load(tmp_path, table('steps = ["close-candidates"]'))
    p = cfg.pipelines["sys"]
    assert p["release_branch"] == "main"
    assert p["validate_command"] == "openspec validate {change} --strict"
    assert p["propose_role"] == "propose"
    assert p["commands"] == {} and p["human"] == {}
    assert p["max_changes"] == 1
    assert "propose_early" not in p
    assert "timeout_s" not in p
    assert PIPELINE_DEFAULTS["commands"] == {}


@pytest.mark.req("REQ-149")
def test_table_not_a_table(tmp_path):
    with pytest.raises(ConfigError) as e:
        load(tmp_path, repo_extra="pipeline = 3")
    assert str(e.value) == f"{PW} must be a table, got 3"


@pytest.mark.req("REQ-149")
def test_unknown_key(tmp_path):
    fails(
        tmp_path,
        'steps = ["plan"]\nbogus = 1',
        f"{PW} unknown key 'bogus'; known: commands, human, max_changes, propose_early, "
        "propose_role, release_branch, steps, timeout_s, "
        "validate_command, version_command",
    )


@pytest.mark.req("REQ-369")
@pytest.mark.parametrize(
    "body, repo_extra, message",
    [
        (
            'steps = ["propose", "plan"]\nmax_changes = 2',
            "",
            f"{PW} max_changes needs integration_branches = true in [repos.sys]",
        ),
        (
            'steps = ["close-candidates", "propose", "release"]\n'
            'max_changes = 2\nrelease_branch = "release"',
            "integration_branches = true",
            f"{PW} max_changes needs a plan step",
        ),
        (
            'steps = ["propose", "plan"]\nmax_changes = 0',
            "integration_branches = true",
            f"{PW} max_changes must be an integer >= 1, got 0",
        ),
        (
            'steps = ["propose", "plan"]\nmax_changes = true',
            "integration_branches = true",
            f"{PW} max_changes must be an integer >= 1, got True",
        ),
    ],
    ids=["without-integration-branches", "without-plan-step", "zero", "boolean"],
)
def test_req369_parallel_keys(tmp_path, body, repo_extra, message):
    fails(tmp_path, body, message, repo_extra=repo_extra)


@pytest.mark.req("REQ-369")
def test_req369_valid_parallel_keys(tmp_path):
    cfg = load(
        tmp_path,
        table('steps = ["close-candidates", "propose", "plan"]\nmax_changes = 2'),
        repo_extra="integration_branches = true",
    )
    assert cfg.pipelines["sys"]["max_changes"] == 2


def test_default_parallel_keys_load_without_integration_branches(tmp_path):
    cfg = load(
        tmp_path,
        table('steps = ["close-candidates"]\nmax_changes = 1\npropose_early = false'),
    )
    assert cfg.pipelines["sys"]["max_changes"] == 1
    assert "propose_early" not in cfg.pipelines["sys"]


WARNING = "[repos.sys.pipeline] propose_early is removed and ignored (ADR-0118)"


@pytest.fixture
def fresh_warnings():
    from beads_orch import config

    config._PROPOSE_EARLY_WARNED.clear()
    yield
    config._PROPOSE_EARLY_WARNED.clear()


@pytest.mark.req("REQ-578")
def test_req578_old_configuration(tmp_path, capsys, fresh_warnings):
    body = table('steps = ["propose", "plan"]\nmax_changes = 1\npropose_early = true')
    cfg = load(tmp_path, body, repo_extra="integration_branches = true")
    load(tmp_path, body, repo_extra="integration_branches = true")
    assert capsys.readouterr().err.count(WARNING) == 1
    assert "propose_early" not in cfg.pipelines["sys"]


@pytest.mark.req("REQ-578")
def test_req578_any_value(tmp_path, capsys, fresh_warnings):
    cfg = load(tmp_path, table('steps = ["propose", "plan"]\npropose_early = "yes"'))
    assert WARNING in capsys.readouterr().err
    assert "propose_early" not in cfg.pipelines["sys"]


@pytest.mark.req("REQ-578")
def test_req578_without_the_key(tmp_path, capsys, fresh_warnings):
    load(tmp_path, table('steps = ["propose", "plan"]'))
    assert "propose_early" not in capsys.readouterr().err


@pytest.mark.req("REQ-578")
def test_req578_counts_for_no_rule(tmp_path, fresh_warnings):
    cfg = load(tmp_path, table('steps = ["close-candidates"]\npropose_early = true'))
    assert cfg.pipelines["sys"]["max_changes"] == 1


@pytest.mark.req("REQ-149")
@pytest.mark.parametrize("body, got", [("", "None"), ("steps = []", "[]"), ("steps = [1]", "[1]")])
def test_steps_shape(tmp_path, body, got):
    fails(tmp_path, body, f"{PW} steps must be a non-empty list of step names, got {got}")


@pytest.mark.req("REQ-149")
def test_bad_step_name(tmp_path):
    fails(tmp_path, 'steps = ["Bad Step"]', f"{PW} steps: bad step name 'Bad Step'")


@pytest.mark.req("REQ-149")
def test_duplicate_step(tmp_path):
    fails(
        tmp_path,
        'steps = ["restart-self", "restart-self"]',
        f"{PW} steps: step 'restart-self' appears twice",
    )


@pytest.mark.req("REQ-149")
def test_plugin_step_loads_but_command_needs_command(tmp_path):
    assert load(tmp_path, table('steps = ["deploy:staging"]')).pipelines["sys"]
    fails(
        tmp_path,
        'steps = ["command:x"]',
        f"{PW} steps: step 'command:x' has no command; "
        'add x = "..." to [repos.<db>.pipeline.commands]'.replace("<db>", "sys"),
    )


@pytest.mark.req("REQ-149")
@pytest.mark.parametrize("step", ["approve-proposal", "plan"])
def test_step_needs_earlier_propose(tmp_path, step):
    fails(
        tmp_path,
        f'steps = ["{step}", "propose"]',
        f"{PW} steps: step '{step}' needs a propose step before it",
    )


@pytest.mark.req("REQ-149")
def test_propose_before_plan_loads(tmp_path):
    load(tmp_path, table('steps = ["propose", "approve-proposal", "plan"]'))


RELEASE_AFTER = "[repos.sys.pipeline] steps: release after propose runs only in a change merge's"
# release_branch defaults to "main": the base branch must differ (REQ-510)
REL_KW = {"repo_extra": 'base_branch = "develop"'}


@pytest.fixture
def fresh_release_after_propose():
    from beads_orch import config

    config._RELEASE_AFTER_PROPOSE_WARNED.clear()
    config._DEPRECATION_WARNED.clear()
    yield
    config._RELEASE_AFTER_PROPOSE_WARNED.clear()
    config._DEPRECATION_WARNED.clear()


@pytest.mark.req("REQ-579")
def test_req579_release_after_plan(tmp_path, capsys, fresh_release_after_propose):
    from beads_orch import config

    load(tmp_path, table('steps = ["close-candidates", "propose", "plan", "release"]'), **REL_KW)
    err = capsys.readouterr().err
    assert err.count(RELEASE_AFTER) == 1
    assert err.count(config.release_after_propose_text("sys")) == 1
    assert err.count(config.deprecated_release_text("sys")) == 1


@pytest.mark.req("REQ-579")
def test_req579_release_before_propose(tmp_path, capsys, fresh_release_after_propose):
    from beads_orch import config

    load(tmp_path, table('steps = ["close-candidates", "release", "propose", "plan"]'), **REL_KW)
    err = capsys.readouterr().err
    assert RELEASE_AFTER not in err
    assert err.count(config.deprecated_release_text("sys")) == 1


@pytest.mark.req("REQ-579")
def test_req579_warns_once(tmp_path, capsys, fresh_release_after_propose):
    body = table('steps = ["close-candidates", "propose", "plan", "release"]')
    load(tmp_path, body, **REL_KW)
    load(tmp_path, body, **REL_KW)
    assert capsys.readouterr().err.count(RELEASE_AFTER) == 1


def test_command_install_requires_immediate_restart_self(tmp_path):
    load(
        tmp_path,
        table('steps = ["command:install", "restart-self"]\ncommands = {install = "echo install"}'),
    )
    message = f"{PW} steps: step 'command:install' must be directly followed by 'restart-self'"
    fails(
        tmp_path,
        'steps = ["command:install", "propose", "restart-self"]\n'
        'commands = {install = "echo install"}',
        message,
    )
    fails(
        tmp_path,
        'steps = ["command:install"]\ncommands = {install = "echo install"}',
        message,
    )


def test_doctor_config_reports_command_install_without_restart(tmp_path, capsys):
    from beads_orch import cli

    path = write(
        tmp_path,
        table('steps = ["command:install"]\ncommands = {install = "echo install"}'),
    )
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--config", str(path), "doctor", "--only", "config"])
    assert exit_info.value.code == 1
    output = capsys.readouterr()
    assert "step 'command:install' must be directly followed by 'restart-self'" in output.out


@pytest.mark.req("REQ-327")
def test_req327_follow_up_needs_release(tmp_path):
    fails(
        tmp_path,
        'steps = ["follow-up", "release"]',
        f"{PW} steps: step 'follow-up' needs a release step before it",
    )


@pytest.mark.req("REQ-327")
@pytest.mark.parametrize(
    "steps, extra",
    [
        (
            '"close-candidates", "release", "command:install", '
            '"restart-self", "follow-up", "propose", "plan"',
            'commands = {install = "echo install"}\nrelease_branch = "stable"',
        ),
        ('"close-candidates", "follow-up", "propose", "plan"', ""),
    ],
)
def test_req327_follow_up_after_restart_self_loads(tmp_path, steps, extra):
    load(
        tmp_path,
        table(f"steps = [{steps}]\n{extra}"),
    )


@pytest.mark.req("REQ-149")
def test_release_branch_equals_base(tmp_path):
    fails(
        tmp_path,
        'steps = ["release"]',
        f"{PW} release_branch 'main' must differ from base_branch",
    )
    fails(
        tmp_path,
        'steps = ["release"]\nrelease_branch = "stable"',
        f"{PW} release_branch 'stable' must differ from base_branch",
        repo_extra='base_branch = "stable"',
    )
    load(tmp_path, table('steps = ["release"]'), repo_extra='base_branch = "develop"')


@pytest.mark.req("REQ-149")
@pytest.mark.parametrize("v, shown", [("1", "1"), ('"-x"', "'-x'"), ('""', "''")])
def test_release_branch_shape(tmp_path, v, shown):
    fails(
        tmp_path,
        f'steps = ["restart-self"]\nrelease_branch = {v}',
        f"{PW} release_branch must be a branch name, got {shown}",
    )


@pytest.mark.req("REQ-149")
def test_commands_shape(tmp_path):
    fails(
        tmp_path,
        'steps = ["restart-self"]\ncommands = 5',
        f"{PW} commands must be a table, got 5",
    )
    fails(
        tmp_path,
        'steps = ["restart-self"]\ncommands = {"Bad Name" = "x"}',
        f"{PW} commands: bad name 'Bad Name'",
    )
    fails(
        tmp_path,
        'steps = ["restart-self"]\ncommands = {x = ""}',
        f"{PW} commands.x must be a non-empty string, got ''",
    )
    fails(
        tmp_path,
        'steps = ["restart-self"]\ncommands = {x = 1}',
        f"{PW} commands.x must be a non-empty string, got 1",
    )


@pytest.mark.req("REQ-149")
def test_human_shape(tmp_path):
    fails(tmp_path, 'steps = ["restart-self"]\nhuman = 5', f"{PW} human must be a table, got 5")
    fails(
        tmp_path,
        'steps = ["restart-self"]\nhuman = {"Bad Name" = "x"}',
        f"{PW} human: bad name 'Bad Name'",
    )
    fails(
        tmp_path,
        'steps = ["restart-self"]\nhuman = {check = 1}',
        f"{PW} human.check must be a string, got 1",
    )
    cfg = load(tmp_path, table('steps = ["human:check"]\nhuman = {check = "Look."}'))
    assert cfg.pipelines["sys"]["human"] == {"check": "Look."}


@pytest.mark.req("REQ-149")
@pytest.mark.parametrize(
    "template, message",
    [
        ("echo {repo.__class__}", "commands.x: placeholder {repo.__class__} must be a plain name"),
        ("echo {0}", "commands.x: placeholder {0} must be a plain name"),
        (
            "echo {change.__init__}",
            "commands.x: placeholder {change.__init__} must be a plain name",
        ),
        ("echo {}", "commands.x: placeholder {} must be a plain name"),
        ("echo {tag:>99}", "commands.x: placeholder {tag:>99} must be a plain name"),
        ("echo {tag!r}", "commands.x: placeholder {tag!r} must be a plain name"),
        (
            "echo {nope}",
            "commands.x: unknown placeholder {nope}; allowed: {version}, {tag}, {change}, {repo}",
        ),
    ],
)
def test_command_placeholders(tmp_path, template, message):
    fails(
        tmp_path,
        f'steps = ["restart-self"]\ncommands = {{x = "{template}"}}',
        f"{PW} {message}",
    )


@pytest.mark.req("REQ-149")
def test_literal_braces_and_placeholders_load(tmp_path):
    body = (
        'steps = ["command:x"]\nversion_command = "v {change} {repo}"\n'
        'commands = {x = "echo {{literal}} {tag} {version}"}'
    )
    cfg = load(tmp_path, table(body))
    assert cfg.pipelines["sys"]["commands"]["x"] == "echo {{literal}} {tag} {version}"


@pytest.mark.req("REQ-149")
def test_validate_and_version_command(tmp_path):
    fails(
        tmp_path,
        'steps = ["restart-self"]\nvalidate_command = "run {tag}"',
        f"{PW} validate_command: unknown placeholder {{tag}}; allowed: {{change}}",
    )
    fails(
        tmp_path,
        'steps = ["restart-self"]\nversion_command = ""',
        f"{PW} version_command must be a non-empty string, got ''",
    )
    fails(
        tmp_path,
        'steps = ["restart-self"]\nvalidate_command = 3',
        f"{PW} validate_command must be a non-empty string, got 3",
    )


@pytest.mark.req("REQ-149")
@pytest.mark.parametrize("v", ["true", "0", '"3"', "1.5"])
def test_timeout_s(tmp_path, v):
    shown = {"true": "True", "0": "0", '"3"': "'3'", "1.5": "1.5"}[v]
    fails(
        tmp_path,
        f'steps = ["restart-self"]\ntimeout_s = {v}',
        f"{PW} timeout_s must be an integer >= 1, got {shown}",
    )
    assert (
        load(tmp_path, table('steps = ["restart-self"]\ntimeout_s = 5')).pipelines["sys"][
            "timeout_s"
        ]
        == 5
    )


@pytest.mark.req("REQ-149")
def test_propose_role(tmp_path):
    msg = f"{PW} propose_role {{r}} must name a [roles.*] with kind = \"work\" and level 'repo'"
    fails(tmp_path, 'steps = ["propose"]', msg.format(r="'propose'"), roles="")
    fails(
        tmp_path,
        'steps = ["propose"]',
        msg.format(r="'propose'"),
        roles='[roles.propose]\nkind = "plan"\nlevel = "repo"\n',
    )
    fails(
        tmp_path,
        'steps = ["propose"]',
        msg.format(r="'propose'"),
        roles='[roles.propose]\nkind = "work"\nlevel = "system"\n',
    )
    fails(tmp_path, 'steps = ["propose"]\npropose_role = 3', msg.format(r="3"))
    # not checked without a propose step
    load(tmp_path, table('steps = ["restart-self"]\npropose_role = 3'), roles="")


@pytest.mark.req("REQ-149")
def test_autonomy_3_with_propose_step(tmp_path):
    head = "[candidates]\nautonomy = 3\n"
    roles = ROLES + '[roles.rank]\nkind = "rank"\ntool = "t"\n'
    cfg = load(tmp_path, table('steps = ["propose"]'), head=head, roles=roles)
    assert cfg.candidates["autonomy"] == 3
    with pytest.raises(ConfigError, match="needs the change pipeline"):
        load(tmp_path, table('steps = ["restart-self"]'), head=head, roles=roles)


@pytest.mark.req("REQ-149")
@pytest.mark.parametrize("v", ["true", '"3"', "3.0", "4"])
def test_autonomy_bad_values(tmp_path, v):
    roles = ROLES + '[roles.rank]\nkind = "rank"\ntool = "t"\n'
    with pytest.raises(ConfigError, match="autonomy must be 0, 1, 2 or 3"):
        load(
            tmp_path,
            table('steps = ["propose"]'),
            head=f"[candidates]\nautonomy = {v}\n",
            roles=roles,
        )


@pytest.mark.req("REQ-149")
def test_reload_with_bad_placeholder_keeps_old_config(tmp_path, capsys):
    good = table('steps = ["command:x"]\ncommands = {x = "echo {tag}"}')
    p = write(tmp_path, good)
    cfg = Config().load(p)
    old = os.stat(p).st_mtime_ns
    write(tmp_path, table('steps = ["command:x"]\ncommands = {x = "echo {repo.__class__}"}'))
    os.utime(p, ns=(old + 10**9, old + 10**9))
    cfg.reload_if_changed()
    assert cfg.pipelines["sys"]["commands"]["x"] == "echo {tag}"
    assert "config reload failed" in capsys.readouterr().out


@pytest.mark.req("REQ-149")
def test_command_unbalanced_brace(tmp_path):
    with pytest.raises(ConfigError, match=r"commands\.x: bad placeholder syntax"):
        load(tmp_path, table('steps = ["restart-self"]\ncommands = {x = "echo {tag"}'))
