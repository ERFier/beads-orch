Planning no longer adds a cross-change wait that would close a dependency cycle or make the change that started first wait for a later one; it logs both tickets, the shared path and the existing chain.
orch now raises a "no work can start: dependency cycle" alarm and sets `needs-human` when the open tickets of in-flight changes are all blocked and nothing runs for 10 minutes.
