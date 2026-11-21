# ADR-0184: A limit-stop escalation keeps the whole triage reason

Status: Accepted · Date: 2026-11-21
Amends: ADR-0048 Decision 3
Supersedes: none

## Context

ADR-0048 Decision 3 cut the triage reason of an escalated limit stop to 200 characters before it
went into the needs-human note, the question's answer and the log. The reason lists the options the
human must choose between, so the cut dropped them (beads-orch-cx32s, 2026-11-21).

## Decision

1. The reason of an escalated limit stop is stored whole: in the `needs-human` note, in the ticket
   comment and in the closing answer of the triage question (`escalated to the human: <reason>`).
2. Only the one-line log entry and the notification title shorten it, to 200 characters.
3. `orch questions --triaged` shows the whole cleaned answer: newlines stay, continuation lines are
   indented, control characters are replaced. The answer is no longer cut to one line of 500
   characters; the threat model row QT9 says so. The text is still data and is never run.

## Consequences

A triaged answer may now span several lines. Other fields shown by `orch questions` keep the
one-line, 500-character rule.
