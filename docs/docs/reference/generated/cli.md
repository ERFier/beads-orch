## Global options

Dispatch Beads tickets to coding agents in git worktrees, gate their work, and merge it after approval; for one repo or a workspace of repos.

-h, --help
:   show this help message and exit

--config
:   path to orch.toml (default: $ORCH_CONFIG or search upward)

--version
:   show orch's version and exit

## answer

Guide: [Questions and answers](/docs/guide/how/questions-and-answers.md)

usage: orch answer \[-h\] \[--note NOTE\] \[--general\] qid answer

answer an open question

answer an open question

-h, --help
:   show this help message and exit

qid
:   question id

answer
:   the answer text or option key

--note
:   a note kept with the answer

--general
:   also record the answer as a general decision



## approve

Guide: [Merge approval](/docs/guide/how/merge-approval.md)

usage: orch approve \[-h\] ids \[ids ...\]

record approvals; orch run merges the approved tickets

Tab completion offers ready-to-merge tickets (at most 20); other tickets, closed ones included, still work when typed.

-h, --help
:   show this help message and exit

ids
:   ticket ids to approve



## ask

Guide: [Questions and answers](/docs/guide/how/questions-and-answers.md)

usage: orch ask \[-h\] --blocks BLOCKS --question QUESTION \[--context CONTEXT\] \[--option OPTION\] \[--suggest SUGGEST\] \[--answerer {opus,human,system}\] \[--db DB\]

ask a question that blocks a ticket

ask a question that blocks a ticket

-h, --help
:   show this help message and exit

--blocks
:   ticket the question blocks

--question
:   the question

--context
:   background for the answerer

--option
:   a possible answer as KEY=TEXT (repeatable)

--suggest
:   the asker's suggested answer

--answerer
:   who answers: opus, human or system

--db
:   repo of the ticket (default: found by id)



## backlog

Guide: [Candidates](/docs/guide/how/candidates.md)

usage: orch backlog \[-h\] --title TITLE \[--details DETAILS\] \[--from FROM_\] \[--file FILES\] \[--affects AFFECTS\] \[--type {task,bug,feature,chore}\] \[--db DB\]

file an out-of-scope finding as a backlog ticket

file an out-of-scope finding as a backlog ticket

-h, --help
:   show this help message and exit

--title
:   ticket title

--details
:   ticket description

--from
:   ticket the finding was discovered in

--file
:   repo-relative path the finding concerns (repeatable, at most 20)

--affects
:   comma-separated: adr, architecture, setting, contract

--type
:   ticket type

--db
:   repo to file it in (default: found by --from)



## candidates

Guide: [Candidates](/docs/guide/how/candidates.md)

usage: orch candidates \[-h\] \[--json\] ACTION ...

rank and batch open OpenSpec candidates, apply accepted proposals

rank and batch open OpenSpec candidates, apply accepted proposals

-h, --help
:   show this help message and exit

--json
:   print the ranking as one JSON object



## candidates accept

usage: orch candidates accept \[-h\] N\|all \[N\|all ...\]

apply the shown rows with these numbers, or all of them

apply the shown rows with these numbers, or all of them

-h, --help
:   show this help message and exit

N\|all
:   row numbers from orch candidates



## candidates pin

usage: orch candidates pin \[-h\] \[--clear\] \[CANDIDATE ...\]

put the batches of these candidates first

Tab completion offers open \`openspec-candidate\` tickets (at most 20); other tickets, closed ones included, still work when typed.

-h, --help
:   show this help message and exit

CANDIDATE
:   open candidate ids, in order (batch names work for now, deprecated)

--clear
:   remove all pins



## candidates rank

usage: orch candidates rank \[-h\]

create a ranking ticket unless one is open

create a ranking ticket unless one is open

-h, --help
:   show this help message and exit



## completion

usage: orch completion \[-h\] {bash,zsh,fish}

print a shell completion script

print a shell completion script

-h, --help
:   show this help message and exit

shell
:   the shell to print the script for



## config

Guide: [Layered configuration](/docs/guide/how/layered-config.md)

usage: orch config \[-h\] ACTION ...

show the effective configuration with its provenance

show the effective configuration with its provenance

-h, --help
:   show this help message and exit



## config show

usage: orch config show \[-h\] \[--repo DB\] \[--role ROLE\] \[--path P\] \[--ticket ID\] \[--key K\] \[--diff\] \[--json\]

print each effective key with the scope, file and line that set it

Read-only: takes no lock, writes no state, Beads, git, snapshot or hook, and runs beside \`orch run\`. --ticket reads the ticket with bd show and the branch with read-only git.

-h, --help
:   show this help message and exit

--repo
:   only this repo below repos.* (default: the only)

--role
:   only this role and its tools

--path
:   add the gate rules and command for this path

--ticket
:   take repo, role and changed paths from this ticket

--key
:   only this key and the keys below it

--diff
:   only keys that differ from the default

--json
:   print one JSON object



## decisions

Guide: [Decision records](/docs/guide/how/decision-records.md)

usage: orch decisions \[-h\] ACTION ...

import, list, accept and retire decision records

import, list, accept and retire decision records

-h, --help
:   show this help message and exit



## decisions accept

usage: orch decisions accept \[-h\] --repo DB ID \[ID ...\]

vouch for existing decision records

Tab completion offers unregistered decision records (at most 20); other tickets, closed ones included, still work when typed.

-h, --help
:   show this help message and exit

--repo
:   the repo database

ID
:   existing decision record ids



## decisions import

usage: orch decisions import \[-h\] --repo DB \[--dry-run\] \[--only KEY\] path

import a decision log or ADR folder

import a decision log or ADR folder

-h, --help
:   show this help message and exit

--repo
:   the repo database

path
:   decision log file or ADR folder

--dry-run
:   show entries without writing

--only
:   import this key



## decisions list

usage: orch decisions list \[-h\] --repo DB

list registered decision records and their states

list registered decision records and their states

-h, --help
:   show this help message and exit

--repo
:   the repo database



## decisions retire

usage: orch decisions retire \[-h\] --repo DB \[--by ID\] --reason REASON ID \[ID ...\]

take registered decision records out of the prompt

take registered decision records out of the prompt

-h, --help
:   show this help message and exit

--repo
:   the repo database

ID
:   registered decision record ids

--by
:   the decision record that replaces them

--reason
:   why the records are retired



## doctor

Guide: [Doctor](/docs/guide/how/doctor.md)

usage: orch doctor \[-h\] \[--gate\] \[--live\] \[--list\] \[--only NAME\]

check this host, the configuration and the tools

check this host, the configuration and the tools

-h, --help
:   show this help message and exit

--gate
:   also run each repo's gate setup probe

--live
:   also run each agent tool once (uses quota)

--list
:   list the checks and exit

--only
:   run only the check NAME



## drain

Guide: [Drain](/docs/guide/how/drain.md)

usage: orch drain \[-h\] \[--reason TEXT\]

start no new work and let the started work finish, until orch undrain

start no new work and let the started work finish, until orch undrain

-h, --help
:   show this help message and exit

--reason
:   why, shown by orch status



## expedite

Guide: [Dispatch order](/docs/guide/how/dispatch-order.md)

usage: orch expedite \[-h\] \[--change NAME\] \[--repo REPO\] \[ticket\]

run a ticket tree or an OpenSpec change first

Tab completion offers open root tickets that are not expedited (at most 20); other tickets, closed ones included, still work when typed. An expedited candidate's change ticket is expedited too.

-h, --help
:   show this help message and exit

ticket
:   root ticket id

--change
:   OpenSpec change name

--repo
:   repo of the ticket or change



## flow

Guide: [Flow and graph](/docs/guide/how/flow-graph.md)

usage: orch flow \[-h\] ACTION ...

print orch's built-in flow of tickets, changes and pipeline

print orch's built-in flow of tickets, changes and pipeline

-h, --help
:   show this help message and exit



## flow drift

usage: orch flow drift \[-h\] \[--repo DB\] \[--format {text,json}\]

group the recorded flow drift by signature

Read-only: reads the run journal only, takes no lock, reads no state and starts no process. Exits 1 when drift is recorded, 0 when none, 2 for an unknown repo.

-h, --help
:   show this help message and exit

--repo
:   only this repo (default: all repos)

--format
:   output format (default: text)



## flow show

usage: orch flow show \[-h\] \[--repo DB\] \[--level {pipeline,change,ticket}\] \[--format {text,mermaid,dot,bpmn,json}\]

print the flow as text, Mermaid, DOT, BPMN or JSON

Read-only: reads orch.toml only, takes no lock, reads no state and starts no process. Without --level every level prints: pipeline, change, ticket.

-h, --help
:   show this help message and exit

--repo
:   the repo (default: the system repo)

--level
:   print only this level (default: all three)

--format
:   output format (default: text)



## gate

Guide: [The gate](/docs/guide/how/gate.md)

usage: orch gate \[-h\] ACTION ...

replay a stage's gate for a ticket or branch

replay a stage's gate for a ticket or branch

-h, --help
:   show this help message and exit



## gate run

usage: orch gate run \[-h\] --stage {attempt,integration,base,release} \[--backend NAME\] \[--repo DB\] TICKET\|BRANCH

run the gate orch would run, and move nothing

Run the gate orch would run for a stage, in the ticket's worktree or a temporary detached worktree of the branch. It writes no state, journal line, ticket change or ref. A remote backend runs only when named with --backend. Exit code: 0 passed, 1 failed, 2 env, timeout or unavailable.

-h, --help
:   show this help message and exit

TICKET\|BRANCH
:   a ticket id or a branch name

--stage
:   the gate stage to replay

--backend
:   run this gate backend instead of the stage's own; repeat to compare

--repo
:   the repo of a branch (default: the only one)



## graph

Guide: [Flow and graph](/docs/guide/how/flow-graph.md)

usage: orch graph \[-h\] \[--change NAME\] \[--format {text,mermaid,dot,bpmn,json}\] \[TICKET\]

print the live tickets, changes and reviews as instances of the flow

Read-only: takes no lock, writes no state, journal or file, runs only bd list, show and ready, starts no agent. Without a selection it shows the open work and the tickets in review or waiting for approval of every repo.

-h, --help
:   show this help message and exit

TICKET
:   only this ticket and its tree

--change
:   only the tickets of this change

--format
:   output format (default: text)



## ids

Guide: [Id allocation](/docs/guide/how/id-allocation.md)

usage: orch ids \[-h\] \[--count COUNT\] \[--repo REPO\] prefix

reserve the next free ids of a prefix such as ADR-, REQ-

reserve the next free ids of a prefix such as ADR-, REQ-

-h, --help
:   show this help message and exit

prefix
:   id prefix, e.g. ADR-, REQ- or R-

--count
:   how many ids to reserve (1–20)

--repo
:   repo to reserve in (default: the only repo)



## init

usage: orch init \[-h\] \[--force\] \[--workspace\] \[--detect\] \[--json\]

write a template orch.toml here

write a template orch.toml here

-h, --help
:   show this help message and exit

--force
:   overwrite an existing orch.toml

--workspace
:   write the multi-repo workspace template

--detect
:   with --json: print what init detects, write nothing

--json
:   with --detect: print JSON



## logs

Guide: [Run journal](/docs/guide/how/run-journal.md)

usage: orch logs \[-h\] \[--repo REPO\] \[--last \| --run N\] ticket

list a ticket's journaled runs or print one run's log

Tab completion offers only tickets with journaled runs.

-h, --help
:   show this help message and exit

ticket
:   ticket id

--repo
:   repo of the ticket

--last
:   the ticket's last agent run

--run
:   the Nth agent run (1-based)



## metrics

Guide: [Run journal](/docs/guide/how/run-journal.md)

usage: orch metrics \[-h\] \[--since YYYY-MM-DD\] \[--host HOST\] \[--csv DIR\] \[--tests\]

sum the run journal per change, ticket, role, tool and day

sum the run journal per change, ticket, role, tool and day

-h, --help
:   show this help message and exit

--since
:   only runs since this day

--host
:   only lines of this host id, or 'unknown' for lines without one

--csv
:   also write the tables as CSV files into DIR

--tests
:   print the slowest tests, files and groups and the full-gate trend instead



## notify

Guide: [Notifications](/docs/guide/how/notifications.md)

usage: orch notify \[-h\]

send a notification for open human questions

Send a notification for open human questions using the configured notification channel. Use this to resend or check notifications on demand; orch run sends its own notifications as questions are filed.

-h, --help
:   show this help message and exit



## pause

Guide: [Pauses](/docs/guide/how/pauses.md)

usage: orch pause \[-h\] \[--all\] \[--for DURATION \| --until TIME\] \[--reason TEXT\] \[provider\]

pause one provider, or with --all every new ticket, until orch unpause or the given end

pause one provider, or with --all every new ticket, until orch unpause or the given end

-h, --help
:   show this help message and exit

provider
:   a provider of a configured tool

--all
:   hold every new ticket and agent run; merges continue

--for
:   \<n\>m, \<n\>h or \<n\>d

--until
:   HH:MM or YYYY-MM-DDTHH:MM, local time

--reason
:   why, shown by orch status



## pending

Guide: [Merge approval](/docs/guide/how/merge-approval.md)

usage: orch pending \[-h\]

list tickets waiting for approval

list tickets waiting for approval

-h, --help
:   show this help message and exit



## pipeline

Guide: [Change pipeline](/docs/guide/how/change-pipeline.md)

usage: orch pipeline \[-h\] \[--json\] ACTION ...

show and control the change pipeline of each repo

show and control the change pipeline of each repo

-h, --help
:   show this help message and exit

--json
:   print the pipelines as one JSON object



## pipeline pause

usage: orch pipeline pause \[-h\] \[--repo DB\]

stop the pipeline before its next step

stop the pipeline before its next step

-h, --help
:   show this help message and exit

--repo
:   the repo (default: the only one with a pipeline)



## pipeline resume

usage: orch pipeline resume \[-h\] \[--repo DB\]

continue a paused or held pipeline

continue a paused or held pipeline

-h, --help
:   show this help message and exit

--repo
:   the repo (default: the only one with a pipeline)



## pipeline skip

usage: orch pipeline skip \[-h\] \[--repo DB\] STEP

pass the current step without running it

pass the current step without running it

-h, --help
:   show this help message and exit

STEP
:   the current step of the run

--repo
:   the repo (default: the only one with a pipeline)



## pipeline start

usage: orch pipeline start \[-h\] \[--repo DB\] BATCH

start a run at propose, or choose the batch of the run before it

start a run at propose, or choose the batch of the run before it

-h, --help
:   show this help message and exit

BATCH
:   a batch name of orch candidates

--repo
:   the repo (default: the only one with a pipeline)



## plan

Guide: [Change pipeline](/docs/guide/how/change-pipeline.md)

usage: orch plan \[-h\] \[--file FILE\] \[--repo REPO\] \[--spec SPEC\] \[--change CHANGE\] \[text\]

turn a request or a spec into tickets

turn a request or a spec into tickets

-h, --help
:   show this help message and exit

text
:   the request in plain words

--file
:   read the request from FILE

--repo
:   repo to plan in (default: the system repo)

--spec
:   spec folder in the repo: a Spec Kit feature (specs/003-name) or an OpenSpec change (openspec/changes/name)

--change
:   OpenSpec change name; short for --spec openspec/changes/NAME



## prompts

Guide: [Prompts and plugins](/docs/guide/how/prompts-and-plugins.md)

usage: orch prompts \[-h\] \[--copy NAME\|all \[NAME\|all ...\]\] ACTION ...

list bundled prompts or copy them for customisation

list bundled prompts or copy them for customisation

-h, --help
:   show this help message and exit

--copy
:   copy these prompts (or all) into the workspace for customisation



## prompts show

usage: orch prompts show \[-h\] \[--repo DB\] \[--ticket ID\] \[--tool T\] \[--json\] \[ROLE\]

print the prompt a role or ticket gets, part by part

Tab completion offers open tickets with a \`role:\` label (at most 20); other tickets, closed ones and tickets beyond the bound included, still work when typed.

-h, --help
:   show this help message and exit

ROLE
:   a role of orch.toml \[roles\]

--repo
:   the repo (default: the only one of the level)

--ticket
:   show the next-run prompt of this ticket

--tool
:   fit to the budget of this tool of the role (default: the ticket's last tool, else the role's first)

--json
:   print the parts as one JSON object



## questions

Guide: [Questions and answers](/docs/guide/how/questions-and-answers.md)

usage: orch questions \[-h\] \[--all\] \[--triaged\]

list open questions for a human

list open questions for a human

-h, --help
:   show this help message and exit

--all
:   include questions for opus and system

--triaged
:   list questions answered without you (triaged or repeated), newest first



## queue

Guide: [Dispatch](/docs/guide/how/dispatch.md)

usage: orch queue \[-h\] \[--repo DB\] \[--all\] \[--json\]

show which tickets orch run starts next and, with --all, why others wait

show which tickets orch run starts next and, with --all, why others wait

-h, --help
:   show this help message and exit

--repo
:   only this repo

--all
:   also list the tickets that wait, with why

--json
:   print one JSON document



## release

Guide: [Change pipeline](/docs/guide/how/change-pipeline.md)

usage: orch release \[-h\] \[--json\] \[--repo DB\] ACTION ...

show and control the release pipeline of each repo

show and control the release pipeline of each repo

-h, --help
:   show this help message and exit

--json
:   print the release pipelines as JSON

--repo
:   the repo (default: all with a release table)



## release after

usage: orch release after \[-h\] \[--off\] \[--repo DB\] ID

flag a ticket so a release starts after it merges, or remove the flag

flag a ticket so a release starts after it merges, or remove the flag

-h, --help
:   show this help message and exit

ID
:   the open ticket to flag

--off
:   remove the flag instead of setting it

--repo
:   the repo (default: the only one with a release table)



## release pause

usage: orch release pause \[-h\] \[--repo DB\]

stop the release pipeline before its next step

stop the release pipeline before its next step

-h, --help
:   show this help message and exit

--repo
:   the repo (default: the only one with a release table)



## release resume

usage: orch release resume \[-h\] \[--repo DB\]

continue a paused or held release pipeline

continue a paused or held release pipeline

-h, --help
:   show this help message and exit

--repo
:   the repo (default: the only one with a release table)



## release skip

usage: orch release skip \[-h\] \[--repo DB\] STEP

pass the current step of the release run without running it

pass the current step of the release run without running it

-h, --help
:   show this help message and exit

STEP
:   the current step of the run

--repo
:   the repo (default: the only one with a release table)



## release start

usage: orch release start \[-h\] \[--repo DB\]

ask for a release run (the source is orch release start)

ask for a release run (the source is orch release start)

-h, --help
:   show this help message and exit

--repo
:   the repo (default: the only one with a release table)



## run

Guide: [Dispatch](/docs/guide/how/dispatch.md)

usage: orch run \[-h\] \[--once\] \[--max MAX\]

dispatch ready tickets to agents

dispatch ready tickets to agents

-h, --help
:   show this help message and exit

--once
:   run one pass, then stop

--max
:   stop after N tickets



## secret

Guide: [Secrets](/docs/guide/how/secrets.md)

usage: orch secret \[-h\] ACTION ...

store and check the secrets orch.toml refers to

store and check the secrets orch.toml refers to

-h, --help
:   show this help message and exit



## secret check

usage: orch secret check \[-h\] \[NAME ...\]

show where each secret resolves from, never its value

show where each secret resolves from, never its value

-h, --help
:   show this help message and exit

NAME
:   secret names (default: those orch.toml uses)



## secret list

usage: orch secret list \[-h\]

list the secret references of orch.toml and their sources

list the secret references of orch.toml and their sources

-h, --help
:   show this help message and exit



## secret rm

usage: orch secret rm \[-h\] NAME

remove a secret from the keyring

remove a secret from the keyring

-h, --help
:   show this help message and exit

NAME
:   the secret name



## secret set

usage: orch secret set \[-h\] NAME

store a secret in the keyring (value from stdin or a prompt)

store a secret in the keyring (value from stdin or a prompt)

-h, --help
:   show this help message and exit

NAME
:   the secret name



## skills

Guide: [Prompts and plugins](/docs/guide/how/prompts-and-plugins.md)

usage: orch skills \[-h\] ACTION ...

list or install the agent skills

list or install the agent skills

-h, --help
:   show this help message and exit



## skills install

usage: orch skills install \[-h\] \[--target {claude,agents,all}\] \[--dir D\] \[--force\] \[--check\]

write the skills into .claude/skills and .agents/skills

write the skills into .claude/skills and .agents/skills

-h, --help
:   show this help message and exit

--target
:   

--dir
:   directory to install into

--force
:   overwrite differing files

--check
:   write nothing; exit 1 if stale



## skills list

usage: orch skills list \[-h\]

list the resolved skills with source and description

list the resolved skills with source and description

-h, --help
:   show this help message and exit



## spec-constitution

usage: orch spec-constitution \[-h\] \[--repo REPO\]

print a Spec Kit constitution that points to AGENTS.md and ADRs

print a Spec Kit constitution that points to AGENTS.md and ADRs

-h, --help
:   show this help message and exit

--repo
:   repo to write the constitution for (default: the system repo)



## spec-context

usage: orch spec-context \[-h\] \[--repo REPO\] --format {speckit,openspec} \[--write\] \[--force\]

print the agent context of a repo: a Spec Kit constitution or OpenSpec config.yaml

print the agent context of a repo: a Spec Kit constitution or OpenSpec config.yaml

-h, --help
:   show this help message and exit

--repo
:   repo to print the context for (default: the system repo)

--format
:   speckit: the constitution; openspec: the text of openspec/config.yaml

--write
:   merge the openspec context into openspec/config.yaml of the repo; no commit

--force
:   with --write, replace an existing context and rules



## status

Guide: [Dispatch](/docs/guide/how/dispatch.md)

usage: orch status \[-h\]

show the dispatcher's state, tickets in review and running steps

show the dispatcher's state, tickets in review and running steps

-h, --help
:   show this help message and exit



## undrain

Guide: [Drain](/docs/guide/how/drain.md)

usage: orch undrain \[-h\]

end a drain: new work starts again

end a drain: new work starts again

-h, --help
:   show this help message and exit



## unexpedite

Guide: [Dispatch order](/docs/guide/how/dispatch-order.md)

usage: orch unexpedite \[-h\] \[--change NAME\] \[--repo REPO\] \[ticket\]

remove an expedite mark

Tab completion offers expedited tickets (at most 20); other tickets, closed ones included, still work when typed.

-h, --help
:   show this help message and exit

ticket
:   root ticket id

--change
:   OpenSpec change name

--repo
:   repo of the ticket or change



## unpause

Guide: [Pauses](/docs/guide/how/pauses.md)

usage: orch unpause \[-h\] \[provider\]

end a provider pause early; without a provider, every pause and the dispatch pause

end a provider pause early; without a provider, every pause and the dispatch pause

-h, --help
:   show this help message and exit

provider
:   provider to unpause (default: all)


