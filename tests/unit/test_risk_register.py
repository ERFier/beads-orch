"""Every risk the threat model rates in bold has a row in the risk register.

Convention: a bold ``**R-n**`` in ``docs/security/threat-model.md`` is a rated or cited risk
and must have a register row ``| **R-n** |`` in ``docs/security/risk-register.md``.
An unbolded ``R-n`` is history (for example the unused draft R-189) and is not checked.
Requirement: "The risk register is rated under the scope" (openspec change
risk-register-r206, threat-modelling spec).
"""

from __future__ import annotations

import re
from pathlib import Path

RATED_PATTERN = r"\*\*(R-\d+)\*\*"
ROW_PATTERN = r"^\| \*\*(R-\d+)\*\*"


def _number(risk_id: str) -> int:
    return int(risk_id.split("-", 1)[1])


def missing_rows(threat_model: str, register: str) -> list[str]:
    """Return the rated risk ids with no register row, sorted by number."""
    rated = set(re.findall(RATED_PATTERN, threat_model))
    rows = set(re.findall(ROW_PATTERN, register, re.M))
    return sorted(rated - rows, key=_number)


def test_threat_model_risks_have_register_rows() -> None:
    root = Path(__file__).resolve().parents[2]
    threat_model = (root / "docs/security/threat-model.md").read_text(encoding="utf-8")
    register = (root / "docs/security/risk-register.md").read_text(encoding="utf-8")
    missing = missing_rows(threat_model, register)
    assert missing == [], (
        "threat-model.md rates risks with no row in risk-register.md: " + ", ".join(missing)
    )


def test_missing_rows_names_the_missing_risk() -> None:
    threat_model = "→ **R-206** and **R-205**"
    register = "| **R-205** | x |"
    assert missing_rows(threat_model, register) == ["R-206"]


def test_missing_rows_ignores_unbolded_ids() -> None:
    threat_model = "R-189 draft, ADR-0004"
    assert missing_rows(threat_model, "") == []
