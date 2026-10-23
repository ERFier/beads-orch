The change pipeline now waits safely when checking a proposed batch fails, instead of interrupting the dispatcher loop or selecting a batch it could not verify.
