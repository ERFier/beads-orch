## Global options

Dispatch Beads tickets to coding agents in git worktrees, gate their work, and merge it after approval; for one repo or a workspace of repos.

-h, --help
:   show this help message and exit

--config
:   path to orch.toml (default: $ORCH_CONFIG or search upward)

--version
:   show orch's version and exit

## answer

usage: orch answer \[-h\] \[--note NOTE\] \[--general\] qid answer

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

usage: orch approve \[-h\] ids \[ids ...\]

record approvals; orch run merges the approved tickets



-h, --help
:   show this help message and exit

ids
:   ticket ids to approve



## ask

usage: orch ask \[-h\] --blocks BLOCKS --question QUESTION \[--context CONTEXT\]
                \[--option OPTION\] \[--suggest SUGGEST\]
                \[--answerer {opus,human,system}\] \[--db DB\]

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

usage: orch backlog \[-h\] --title TITLE \[--details DETAILS\] \[--from FROM_\]
                    \[--type {task,bug,feature,chore}\] \[--db DB\]

file an out-of-scope finding as a backlog ticket



-h, --help
:   show this help message and exit

--title
:   ticket title

--details
:   ticket description

--from
:   ticket the finding was discovered in

--type
:   ticket type

--db
:   repo to file it in (default: found by --from)



## candidates

usage: orch candidates \[-h\] \[--json\] ACTION ...

rank and batch open OpenSpec candidates, apply accepted proposals



-h, --help
:   show this help message and exit

--json
:   print the ranking as one JSON object



## candidates accept

usage: orch candidates accept \[-h\] N\|all \[N\|all ...\]

apply the shown rows with these numbers, or all of them



-h, --help
:   show this help message and exit

N\|all
:   row numbers from orch candidates



## candidates pin

usage: orch candidates pin \[-h\] \[--clear\] \[CANDIDATE ...\]

put the batches of these candidates first



-h, --help
:   show this help message and exit

CANDIDATE
:   open candidate ids, in order (batch names work for now, deprecated)

--clear
:   remove all pins



## candidates rank

usage: orch candidates rank \[-h\]

create a ranking ticket unless one is open



-h, --help
:   show this help message and exit



## completion

usage: orch completion \[-h\] {bash}

print a shell completion script



-h, --help
:   show this help message and exit

shell
:   the shell to print the script for



## doctor

usage: orch doctor \[-h\] \[--gate\] \[--live\] \[--list\] \[--only NAME\]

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



## expedite

usage: orch expedite \[-h\] \[--change NAME\] \[--repo REPO\] \[ticket\]

run a ticket tree or an OpenSpec change first



-h, --help
:   show this help message and exit

ticket
:   root ticket id

--change
:   OpenSpec change name

--repo
:   repo of the ticket or change



## ids

usage: orch ids \[-h\] \[--count COUNT\] \[--repo REPO\] prefix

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

usage: orch init \[-h\] \[--force\] \[--workspace\]

write a template orch.toml here



-h, --help
:   show this help message and exit

--force
:   overwrite an existing orch.toml

--workspace
:   write the multi-repo workspace template



## logs

usage: orch logs \[-h\] \[--repo REPO\] \[--last \| --run N\] ticket

list a ticket's journaled runs or print one run's log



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

usage: orch metrics \[-h\] \[--since YYYY-MM-DD\] \[--host HOST\] \[--csv DIR\]
                    \[--tests\]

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

usage: orch notify \[-h\]

send a notification for open human questions



-h, --help
:   show this help message and exit



## pause

usage: orch pause \[-h\] \[--all\] \[--for DURATION \| --until TIME\] \[--reason TEXT\]
                  \[provider\]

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

usage: orch pending \[-h\]

list tickets waiting for approval



-h, --help
:   show this help message and exit



## pipeline

usage: orch pipeline \[-h\] \[--json\] ACTION ...

show and control the change pipeline of each repo



-h, --help
:   show this help message and exit

--json
:   print the pipelines as one JSON object



## pipeline pause

usage: orch pipeline pause \[-h\] \[--repo DB\]

stop the pipeline before its next step



-h, --help
:   show this help message and exit

--repo
:   the repo (default: the only one with a pipeline)



## pipeline resume

usage: orch pipeline resume \[-h\] \[--repo DB\]

continue a paused or held pipeline



-h, --help
:   show this help message and exit

--repo
:   the repo (default: the only one with a pipeline)



## pipeline skip

usage: orch pipeline skip \[-h\] \[--repo DB\] STEP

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



-h, --help
:   show this help message and exit

BATCH
:   a batch name of orch candidates

--repo
:   the repo (default: the only one with a pipeline)



## plan

usage: orch plan \[-h\] \[--file FILE\] \[--repo REPO\] \[--spec SPEC\]
                 \[--change CHANGE\]
                 \[text\]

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

usage: orch prompts \[-h\] \[--copy NAME\|all \[NAME\|all ...\]\] ACTION ...

list bundled prompts or copy them for customisation



-h, --help
:   show this help message and exit

--copy
:   copy these prompts (or all) into the workspace for customisation



## prompts show

usage: orch prompts show \[-h\] \[--repo DB\] \[--ticket ID\] \[--json\] \[ROLE\]

print the prompt a role or ticket gets, part by part



-h, --help
:   show this help message and exit

ROLE
:   a role of orch.toml \[roles\]

--repo
:   the repo (default: the only one of the level)

--ticket
:   show the next-run prompt of this ticket

--json
:   print the parts as one JSON object



## questions

usage: orch questions \[-h\] \[--all\] \[--triaged\]

list open questions for a human



-h, --help
:   show this help message and exit

--all
:   include questions for opus and system

--triaged
:   list questions answered without you (triaged or repeated), newest first



## queue

usage: orch queue \[-h\] \[--repo DB\] \[--all\] \[--json\]

show which tickets orch run starts next and, with --all, why others wait



-h, --help
:   show this help message and exit

--repo
:   only this repo

--all
:   also list the tickets that wait, with why

--json
:   print one JSON document



## run

usage: orch run \[-h\] \[--once\] \[--max MAX\]

dispatch ready tickets to agents



-h, --help
:   show this help message and exit

--once
:   run one pass, then stop

--max
:   stop after N tickets



## secret

usage: orch secret \[-h\] ACTION ...

store and check the secrets orch.toml refers to



-h, --help
:   show this help message and exit



## secret check

usage: orch secret check \[-h\] \[NAME ...\]

show where each secret resolves from, never its value



-h, --help
:   show this help message and exit

NAME
:   secret names (default: those orch.toml uses)



## secret list

usage: orch secret list \[-h\]

list the secret references of orch.toml and their sources



-h, --help
:   show this help message and exit



## secret rm

usage: orch secret rm \[-h\] NAME

remove a secret from the keyring



-h, --help
:   show this help message and exit

NAME
:   the secret name



## secret set

usage: orch secret set \[-h\] NAME

store a secret in the keyring (value from stdin or a prompt)



-h, --help
:   show this help message and exit

NAME
:   the secret name



## spec-constitution

usage: orch spec-constitution \[-h\] \[--repo REPO\]

print a Spec Kit constitution that points to AGENTS.md and ADRs



-h, --help
:   show this help message and exit

--repo
:   repo to write the constitution for (default: the system repo)



## status

usage: orch status \[-h\]

show the dispatcher's state, tickets in review and running steps



-h, --help
:   show this help message and exit



## unexpedite

usage: orch unexpedite \[-h\] \[--change NAME\] \[--repo REPO\] \[ticket\]

remove an expedite mark



-h, --help
:   show this help message and exit

ticket
:   root ticket id

--change
:   OpenSpec change name

--repo
:   repo of the ticket or change



## unpause

usage: orch unpause \[-h\] \[provider\]

end a provider pause early; without a provider, every pause and the dispatch pause



-h, --help
:   show this help message and exit

provider
:   provider to unpause (default: all)


