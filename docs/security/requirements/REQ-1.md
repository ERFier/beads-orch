# REQ-1: (untitled requirement)

- Class: security
- Risks: R-1
- Blocks release: yes

## Requirement

The freshness test MUST, using only Python (no Go toolchain), verify that the SHA-256 of **each
committed binary** under `tests/fakes/bin/**` equals the per-binary hash recorded in
`SOURCE.sha256`, in addition to the source-hash check designed in `native-fake-bd` task 2.4. On any
mismatch it MUST fail and name `python tests/fakes/bd-go/build.py`. It MUST also assert that the
manifest's recorded Go version matches the `toolchain` line in `tests/fakes/bd-go/go.mod`.

Yes

## Security test cases

- (a) Flip one byte of a committed binary → freshness test fails naming the rebuild command.
- (b) Unchanged source and binaries → passes.
- (c) Edit the `toolchain` line in `go.mod` without rebuilding → fails. This closes *accidental*
      binary⇄manifest drift and forces any **lone** binary swap to also edit the committed manifest
      (observable in review), but does **not** catch a source-preserving binary+manifest edit and
      does **not** by itself prove binary⇄source correspondence — see REQ-2/REQ-3.
