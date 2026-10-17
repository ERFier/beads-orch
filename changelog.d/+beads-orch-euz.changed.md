`orch run` reads `bd ready` once per database and loop pass and uses the labels it returns instead of calling `bd show` for each ticket, so a loop pass makes fewer `bd` calls.
