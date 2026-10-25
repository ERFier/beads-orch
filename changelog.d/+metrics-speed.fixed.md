`orch metrics` and the ranking step read each repo's tickets once instead of one `bd show` per ticket, so they no longer stall for minutes on a busy machine. The output is unchanged.
