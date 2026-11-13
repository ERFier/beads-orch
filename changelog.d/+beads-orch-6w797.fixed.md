A release flag (`orch release after <ticket>`) set while the ticket's merge job is already running now starts a release after the merge; the merge no longer relies on a ticket row read before the job started.
A failed read after the close is retried and still starts the flagged release.
