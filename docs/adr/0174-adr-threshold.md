# ADR-0174: An ADR records only a decision that outlives its change

Status: Accepted · Date: 2026-11-12
Amends: none
Supersedes: none

Builds on ADR-0044 (functional rules belong in OpenSpec specs) without changing it.

## Context

In five weeks the repo collected 136 ADRs (3.2 MB, median 23 KB), nearly one per OpenSpec change.
A review on 2026-11-12 found 11 still right as written, 69 right but naming files that no longer
exist, 51 partly replaced, one replaced and four obsolete. About 20 decisions are overridden by later
ADRs that call themselves "builds on" or "extends"; at least 20 accepted ADRs were edited in place.
Typically 25–45 % of an ADR is a decision; the rest is module paths, signatures, step lists and test
names that duplicate the OpenSpec specs and go stale with every refactor (one layer move left 109
stale mentions of a single module).

The causes are in the prompts and the project rules, not in the agents:

- the project's OpenSpec task rule made every change start with an ADR task;
- the planner treated every new module, configuration key or interface as needing an ADR;
- the architect prompt asked the ADR to carry the implementation guidance;
- recording an amendment meant editing the older ADR, which the same rules call immutable, so it was
  done in the body, inconsistently, or not at all;
- nothing asked which accepted decisions a change contradicts.

## Decision

1. **Threshold.** An ADR is written only for a decision that outlives its change and falls in one of
   these classes:
   1. structure: layers, components and their dependency direction;
   2. a dependency: a runtime dependency or a tool required to install or run;
   3. an incompatible change to a contract others rely on (configuration, result files, persisted
      state, events, interchange schemas, contracts between repos);
   4. the security model: trust boundaries, untrusted input, credentials, or a project invariant;
   5. a change to, or narrowing of, a decision of an accepted ADR.

   Other design decisions stay in the change's design (OpenSpec `design.md`, Spec Kit `plan.md`),
   which is archived with the change. An additive configuration key, result field, event or module
   inside an existing component needs a spec requirement and documentation, not an ADR.
2. **Content.** Context, numbered decisions, rejected alternatives, consequences and risks: about two
   pages. The decision sections name layers and components, never files, functions, signatures or
   tests. Behaviour belongs in the spec. Implementation guidance, where an architect ticket must give
   it, goes into one last section `Implementation notes (<date>)`, which records the plan at that date
   and is never maintained.
3. **Explicit links.** Under the status line every ADR has the lines `Amends:` (with decision numbers,
   `ADR-0046 D2`) and `Supersedes:`, each `none` when nothing changes. "Builds on" is only for an ADR
   that changes nothing in the one it names. A change's design lists the accepted ADR decisions the
   change changes or narrows in the same form, so the plan and the review can check them.
4. **Accepted ADRs are not edited.** A clarification or correction is a new short ADR that amends the
   old one; only typos and broken links are fixed in place. "Amended by" and "Superseded by" are
   derived from the later ADRs' `Amends:`/`Supersedes:` lines into the ADR index and one generated
   status line in the older ADR, never written by hand; a check keeps both current.
5. **Scope.** The bundled prompts (architect, system architect, planner, proposer, the OpenSpec and
   Spec Kit input fragments and the constitution template) follow these rules for every workspace;
   this repo's OpenSpec configuration and role notes follow them too.

## Rejected alternatives

- **Keep one ADR per change and only add links.** Links fix status drift, but leave a second copy of
  every spec that goes stale.
- **Only one-line decision records.** Too little for a structural or security decision and its
  rejected alternatives.
- **Rewrite or delete the existing ADRs.** Loses the record of why; the existing ADRs are handled by a
  separate cleanup that adds the missing links without rewriting their text.
- **A hard size limit enforced by a test now.** Deferred until the cleanup gives a measured baseline.

## Consequences and risks

- Far fewer ADRs and `arch` tickets: an additive key no longer needs an architect run before planning.
- Agents and humans find the decisions in force from the explicit links instead of reading every ADR.
- Risk: a decision that should outlive its change is left in an archived design. Class 5 and the
  `Amends:` line in the design make an override visible in review; the reviewer prompt already checks
  design fit against ADRs.
- The existing 136 ADRs do not follow this format yet; until the cleanup they need the review's
  findings to be read correctly.
