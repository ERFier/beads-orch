The test suite now resets the global config before and after every test, so a test that reads it must load one and no longer passes or fails by the order of the tests in a worker.
