# Architecture review
Features: `architecture-review`

## What it does

A periodic review of a repo's architecture against its target document, done by a role of kind `work`. It is off by default.

## When it acts

Only when `every` or `on` is set in `[repos.<db>.architecture_review]`. `every` is an integer of 1 or more; `on` lists `"release"` and `"debt"`.

## What you see

`orch doctor` warns "architecture review has no gate trend data" when the review is on and `[general] journal = false`.

## What you can decide

- `every` and `on` turn the review on; leave both unset to keep it off.
- `role` (default `arch`) names the role, which must be of kind `work`.
- `target` (default `docs/architecture-target.md`) is a repo-relative path without `..`.
- `approval` is `"human"` (default) or `"repo"`.
- A wrong value fails config load and names the repo and the key.

## Details

[ADR-0164](../../adr/0164-architecture-review.md) and the spec `openspec/changes/architecture-review/specs/architecture-review/spec.md`.
