# Changelog

All notable changes to beads-orch. The format follows [Keep a Changelog](https://keepachangelog.com/), versions follow [Semantic Versioning](https://semver.org/). Entries are assembled from `changelog.d/` at release time.

## [Unreleased]

<!-- towncrier release notes start -->

## [0.1.0] - 2026-10-06

### Added

- First standalone release of the dispatcher as the installable package `beads-orch` with the command `orch`: workspace discovery via `orch.toml`, bundled role prompts with per-workspace overrides, and plugins for custom ticket kinds and event hooks.
- Spec folders as planning input: `orch plan --spec` plans a Spec Kit feature folder or an OpenSpec change (`--change <name>` for short). Planners must account for every task. Planning a revised folder again plans only the delta, and finished OpenSpec changes are archived with the OpenSpec CLI through a reviewed branch, with a check that the delta specs reached the living specs. `orch spec-constitution` prints a Spec Kit constitution that points to AGENTS.md and the ADRs.

### Fixed

- orch no longer crashes on Windows with a `UnicodeEncodeError` when its output is redirected: it reads and writes all files, its own output and subprocess output as UTF-8 instead of the locale encoding.
