# REQ-15: (wrapper template — *agent-confinement*, amended per ADR-0009 and beads-orch-8ft)

- Class: security
- Risks: R-8, R-17, R-24
- Blocks release: yes

## Requirement

`orch run` MUST write `<data_dir>/bin/orch-agent` (on every platform) and `orch-agent.cmd` (on
Windows) at every start, before any dispatch, from the fixed templates of ADR-0009 Decision 2, with
the interpreter always called as `'<py>' -P -m beads_orch.app.cli.agent` (POSIX) /
`"<py>" -P -m beads_orch.app.cli.agent` (Windows) so that neither the agent's cwd nor any other
directory precedes the pinned `PYTHONPATH` on `sys.path` (R-24); `-I` and `-E` MUST NOT be used,
since they drop the pinned `PYTHONPATH`. The templates' **exactly two variable parts** are the
interpreter `<py>` = `sys.executable` and the import directory `<dir>` =
`str(Path(beads_orch.__file__).parent.parent)` (not `resolve()`d), both taken from the running
dispatcher; no ticket, prompt, config or environment text MAY reach either file. Both parts MUST be
checked before either file is written: `'` in either part (every platform, since the POSIX file is
always written), `"` or `%` in either part (Windows), and `os.pathsep` in `<dir>` (`:` POSIX, `;`
Windows) MUST stop `orch run` with exit 2 and one stderr line naming the part and the first rejected
character (ADR-0009 Decision 3; `<py>` checked first, never the full path), before any dispatch.
Files MUST be UTF-8 without BOM, written in binary mode (LF for the POSIX file, CRLF for `.cmd`);
the POSIX file MUST be mode `0o755`. The pinned `PYTHONPATH` MUST apply only to the `agentcli`
process (POSIX assignment prefix on `exec`; Windows `setlocal DisableDelayedExpansion` +
`set "PYTHONPATH=<dir>"`), MUST replace rather than extend a caller's value, and MUST never appear
in the agent's environment (REQ-12).

Offline:

Yes

## Security test cases

- (a) unit: `render_wrappers("/v/bin/python", "/s/src", windows=False)` and
      `render_wrappers(r"C:\v\python.exe", r"C:\s\src", windows=True)` equal byte for byte the
      ADR-0009 Decision 2 literals (with `-P` before `-m`) rendered with both parts; after
      `orch run --once` the wrapper exists, its bytes equal the POSIX template rendered with the
      test's `sys.executable` and the package's import directory, and running it with `--help` lists
      exactly `ask`, `backlog`, `result`;
- (b) a monkeypatched interpreter path `/tmp/a'b/python` → exit 2 naming `'` and the interpreter
      part, the fake `bd` shows no ticket set `in_progress`, no wrapper written; (b′) a
      monkeypatched import directory `/tmp/a'b/src` (and, POSIX, `/tmp/a:b/src`) → exit 2 naming the
      character and the package-directory part, no ticket set `in_progress`, no wrapper written;
- (c) *Windows only* (skip elsewhere with reason): `C:\a"b\python.exe` and `C:\a%b\python.exe` →
      exit 2; (c′) *Windows only*: `<dir>` containing `"`, `%` or `;` → exit 2 naming the character;
      `C:\s\src` (drive-letter `:`) passes; the rule sets of (b′)/(c′) are also covered on every
      platform through `check_wrapper_parts(..., windows=True/False)`;
- (d) a pre-existing wrapper with other content is replaced on the next start;
- (e) in a flow-test workspace whose orch runs from `PYTHONPATH` with no installed `beads-orch`
      distribution, an env-dumping fake agent shows no `PYTHONPATH` in the agent's environment while
      `orch-agent --help`, run from that agent's scrubbed environment, exits 0 (regression for the
      gap found in beads-orch-kda.6);
- (f) after `orch run --once`, from a temp cwd that holds a package `beads_orch/` (`__init__.py` and
      `agentcli.py` each writing a marker file) and top-level `json.py`, `argparse.py` and
      `tempfile.py` each writing a marker, run the written wrapper with `--help` → exit 0, lists
      exactly `ask`, `backlog`, `result`, and no marker file exists; the same from a temp cwd with
      only a `beads_orch/` package whose `agentcli.py` exits 3 → exit 0 (regression for R-24,
      beads-orch-kda.46).
