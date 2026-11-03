# Threat modelling

Features: `threat-modelling`

## What it does

A `security-sensitive` ticket is reviewed by the security reviewer only when its work role is configured for review (`roles.*.review_role` is set). In that case orch uses the security review role instead of the normal review role, and the security reviewer checks the change against the threat model. A security-sensitive ticket whose role has no review role goes straight to merge or approval.

New threats a security review reports become separate threat-model work for a security architect, who keeps the model in the repo up to date.

## When it acts

When a ticket carries the `security-sensitive` label and its work role has a `review_role`, or when a security review reports `new_threats` (threat-model work). The prompts limit the scope to attackers who reach the system through untrusted channels.

## What you see

- Updates to the security documents in the repo's security directory.
- Threat tickets and review findings that name the affected asset.
- Whether a security-sensitive unit waits for human approval depends on the repo's approval configuration (see merge approval).

## What you can decide

- `general.security_review_role` names the security reviewer role.
- `repos.*.security_dir` sets the directory that holds the security documents.
- The keys are in [Configuration](../../reference/configuration.md).

## Details

[ADR-0044](../../adr/0044-threat-model-scope.md), [ADR-0047](../../adr/0047-threat-model-measures.md) and the spec [threat-modelling](../../../openspec/specs/threat-modelling/spec.md).
