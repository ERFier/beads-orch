Fixed a test-only leak: the dedup cache of the Beads state mirror outlived a test, so a later test could miss the ticket's metadata; `fire()` itself saves its transition before it returns.
