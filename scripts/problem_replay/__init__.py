"""Replay a stored problem report as a test that is red on the build it came from.

- ``report``: reads a report from the private store or a file; the black box form is read tolerantly
  (older forms stay readable, unknown fields and events are kept or skipped); ``Missing`` names the part
  that cannot be read.
- ``scenarios``: the known bug shapes. Each turns a recording into a minimal case of made-up text.
- ``group``: reports of the same bug (same scenario and signature) merge into one case.
- ``case``: the case file read by the drivers, ``tests/replay/cases/*.json``.
- ``run``: runs one case on a checkout through its driver (Swift timeline, server pytest, simulator tap).
"""

from .case import Case, Layer
from .group import Group, Unreplayable, merge
from .report import Missing, Report, from_file, from_store
from .run import Outcome, Result, run_case
from .scenarios import replay

__all__ = ["Case", "Group", "Layer", "Missing", "Outcome", "Report", "Result", "Unreplayable", "from_file",
           "from_store", "merge", "replay", "run_case"]
