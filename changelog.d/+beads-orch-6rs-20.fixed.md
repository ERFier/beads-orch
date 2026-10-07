Fix `toml_str` to reject DEL (U+007F), which the TOML spec forbids in basic strings but the earlier `ord(c) < 0x20` guard missed.
