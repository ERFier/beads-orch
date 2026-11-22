# REQ-3: (untitled requirement)

- Class: security
- Risks: R-1
- Blocks release: no

## Requirement

To make the binary⇄source tie **automatic** rather than a manual reviewer step, a CI job (where the
pinned Go toolchain is available — separate from the offline `pytest` gate, which stays Go-less per
the "Tests are offline" non-negotiable) SHOULD reproducibly rebuild all `tests/fakes/bin/**` targets
and fail if any rebuilt binary is not byte-identical to the committed one, or if the manifest's
per-binary hashes or Go version do not match. This is the only control that catches a
**source-preserving** binary swap without relying on a human.

No (recommended; raises assurance, requires Go in CI)

## Security test cases

- (a) On an unmodified tree the CI job rebuilds and matches every committed binary and the manifest
      → passes.
- (b) Replace one committed binary (and edit its manifest hash to match) **without** touching the Go
      source → the job fails on the byte-compare, where REQ-1 and the source-hash check both pass.
- (c) The job runs outside `pytest` and is not required for the offline Go-less gate.
