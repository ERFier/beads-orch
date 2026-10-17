Gate-timeout tests no longer fail under load: the steps that must finish before a timeout now get a 10 s budget while the timed-out command sleeps 60 s.
