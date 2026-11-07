orch ready queue: `bd ready` returns at most 100 rows by default, so orch never dispatched tickets past row 100; ready() now asks for all rows.
