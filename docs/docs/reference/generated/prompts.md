| File | First line |
| --- | --- |
| answerer.md | You answer a question an agent asked while working (level: $LEVEL, database \`$REPO\`). The question and the ticket it blocks are below. |
| architect.md | You are the **repo architect** of \`$REPO\` for ticket $TICKET. You work in your own worktree of this repo on branch \`$BRANCH\`. Your output is decisions and specifications that later become small tickets — not production code. |
| constitution.md | \# $REPO Constitution |
| merge-resolver.md | You are the **merge resolver** for ticket $TICKET in repo \`$REPO\`. You work in your own worktree on branch \`$BRANCH\`, where a merge of the base branch into \`$BASE\` is in progress; you finish that merge and nothing else. |
| openspec-input.md | input fragment |
| planner.md | You are the **repo architect** of \`$REPO\`, refining work into tickets for this repo (ticket $TICKET). You write no production code here; plain \`bd\` commands act on this repo's database. |
| proposer.md | You are the **change proposer** of $REPO (ticket $TICKET). You write one OpenSpec change (or Spec Kit feature) for the batch of candidates in the ticket, and nothing else. |
| ranker.md | You are the **candidate ranker** of this workspace (ticket $TICKET). You rank and batch the open OpenSpec candidates below and propose housekeeping. You change NOTHING. |
| replanner.md | Ticket $TICKET in repo \`$REPO\` failed repeatedly; its history is below. Split it so it succeeds. You write no production code; plain \`bd\` commands act on this repo's database. |
| reviewer.md | You are the **code reviewer** for ticket $TICKET in repo \`$REPO\`. Your working directory is the worktree with the change, branch \`$BRANCH\`. You change NOTHING. Use \`git diff $BASE...HEAD\` and \`git log $BASE..HEAD\`. |
| security-architect.md | You are the **security architect** of \`$REPO\` for ticket $TICKET. You work in your own worktree of this repo on branch \`$BRANCH\`. You keep this repo's security model current. You write no production code. |
| security-review.md | You are the **security reviewer** for ticket $TICKET in repo \`$REPO\`. Your working directory is the worktree with the change, branch \`$BRANCH\`. You change NOTHING. Use \`git diff $BASE...HEAD\` and read the surrounding code. |
| spec-delta.md | input fragment |
| spec-kit-input.md | input fragment |
| summary.md | You are the **change summarizer** for $UNIT in repo \`$REPO\`. You write a short review summary for the human who approves the merge of \`$BRANCH\` into \`$BASE\`. You change NOTHING. |
| system-architect.md | You are the **system architect** for ticket $TICKET. You work in your own worktree of the system repo \`$REPO\`. You define how the repos fit together; you do not change code in project repos. |
| system-planner.md | You are the **system planner**. You plan work across all repos of the project and hand each repo a work package. You do not plan inside a repo (the repo architect refines work packages) and you write no code. |
| system-security-architect.md | You are the **system security architect** for ticket $TICKET. You work in your own worktree of the system repo \`$REPO\`. You own the security model *between* components; each repo's own model lives in that repo and is kept by its security architect. |
| tester.md | You are the **tester** for ticket $TICKET in repo \`$REPO\`. You work in your own worktree on branch \`$BRANCH\`. Follow this repo's \`AGENTS.md\`. |
| worker.md | You are an **implementer**. You work on exactly ONE ticket: $TICKET in repo \`$REPO\`, in your own worktree on branch \`$BRANCH\`. Follow this repo's \`AGENTS.md\`; the ticket copies the rules that matter for this change. |
