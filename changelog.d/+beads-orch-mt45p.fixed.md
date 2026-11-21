Release-pipeline `command:` steps such as the install no longer wait for gate CPU capacity: they use their own past run times, or a small fixed need, instead of the gate estimate.
