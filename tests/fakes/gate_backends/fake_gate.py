"""Emit a configured gate result, optionally consuming a sequence of outcomes."""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main() -> int:
    options = json.loads(sys.argv[1])
    outcome = options.get("outcome", "pass")
    if options.get("outcome_file"):
        path = Path(options["outcome_file"])
        lines = path.read_text(encoding="utf-8").splitlines()
        if lines:
            outcome = lines.pop(0)
            path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    print(
        json.dumps(
            {
                "status": outcome,
                "steps": options.get("steps", []),
                "failed_tests": options.get("failed_tests", []),
                "output": options.get("output", ""),
            }
        )
    )
    return 0 if outcome == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
