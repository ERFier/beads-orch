When several self-restart requests are collected in one pass and the re-exec fails, all of them now end held with the same "restart failed" reason, even if a stop arrives meanwhile.
