# REQ-4: (untitled requirement)

- Class: security
- Risks: R-1
- Blocks release: no

## Requirement

The test fixture SHOULD, before putting a native-binary directory on PATH
(`conftest._native_bd_dir`/the `workspace` fixture), compute the SHA-256 of the binary it is about
to select and compare it with that binary's per-binary hash in `tests/fakes/bin/SOURCE.sha256`; on a
mismatch, a missing manifest entry, or an unreadable manifest it MUST **fail closed** — skip the
native binary and fall back to the Python fake — rather than execute an unverified binary. This
gives an **execution-time** integrity check so the committed manifest is not merely documentation at
runtime: it catches accidental corruption (partial checkout, LFS smudge failure, bit-rot) and any
**lone** binary swap at the point of use, before the binary runs. It MUST NOT be presented as a
defence against a **source-preserving** swap: because the manifest is self-attested, an attacker who
edits the binary and its recorded hash in the same commit passes this check too — that case still
needs REQ-2/REQ-3. It needs no Go toolchain, so it stays inside the offline gate.

No (recommended; defence-in-depth, no Go needed)

## Security test cases

- (a) Flip one byte of the selected committed binary → the fixture falls back to the Python fake
      (native binary never executed) and the suite still runs.
- (b) Unchanged tree → the native binary is selected and executed as today.
- (c) Delete the selected binary's `binary …` line from `SOURCE.sha256` → fall back to the Python
      fake.
