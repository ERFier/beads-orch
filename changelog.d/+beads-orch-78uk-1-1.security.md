Pipeline command steps now wait for running agent runs and no agent starts until orch restarted, so an agent's reinstall of orch during a release install always stops the loop for a human.
