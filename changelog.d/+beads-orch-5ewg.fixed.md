Rank bug step: fold entries are read at most MAX_BATCHES (100) and their drops are logged at most 20 lines plus one summary line, so a large bug step result no longer produces hundreds of log lines.
