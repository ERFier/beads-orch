# REQ-2: (untitled requirement)

- Class: security
- Risks: R-1
- Blocks release: yes

## Requirement

Any change that adds or modifies a file under `tests/fakes/bin/**` (including `SOURCE.sha256`) MUST
be accompanied by a reviewer's **out-of-band reproducible rebuild** with the toolchain pinned in
`tests/fakes/bd-go/go.mod` (`python tests/fakes/bd-go/build.py`), and the reviewer MUST confirm the
rebuilt binaries are byte-identical to the committed ones (equivalently, match the per-binary hashes
in `SOURCE.sha256`). This reproducible rebuild is the **only** control that a committed binary is
the genuine output of the committed source, and the **only** control that catches a
source-preserving swap. The step MUST be documented as a mandatory review item in
`docs/agents/tester.md` (reviewer checklist) and in `CONTRIBUTING.md` next to the build command; the
checklist MUST call out that a **changed per-binary hash with an unchanged source hash is a red
flag** requiring the rebuild.

Yes (process control)

## Security test cases

- (a) `build.py` run twice in a row produces byte-identical binaries and manifest (determinism,
      design task 2.2).
- (b) The reviewer checklist in `docs/agents/tester.md` and the `CONTRIBUTING.md` build section both
      name the rebuild-and-compare step for `tests/fakes/bin/**` **and** the
      source-unchanged-but-binary-changed red flag.
- (c) `SOURCE.sha256` records the exact Go version so the reviewer can reproduce it.
