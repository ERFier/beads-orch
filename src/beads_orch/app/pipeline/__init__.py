"""The change and release pipelines (ADR-0026, ADR-0103) (legacy-dissolution P2-11).

Importing the package imports every step module, so the built-in steps register; it
re-exports nothing (the run machinery is in `run`).
"""

from . import (  # noqa: F401 - imported so the built-in steps register
    human,
    propose,
    release,
    run,
)
