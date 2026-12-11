"""One case's failure: its record for the block record's failed list and its one line; every case_failed and case_skipped line is made here.
Relaunch: one launch again of a case, its record for the block record's relaunched list."""
from __future__ import annotations

import dataclasses

from cryptobench.shared.device.instrumentation import CRASH, LAUNCH_TIMEOUT, TEST_FAILED

CASE_FAILED, CASE_SKIPPED = "case_failed", "case_skipped"
# a launch discarded hot or capped: its relaunch code and its rule's
TEMPERATURE_DISCARDED, CLOCK_CAPPED = "temperature_discarded", "clock_capped"
HOOK, TEMPERATURE, RULE, TIMEOUT, SKIPPED = "hook", "temperature", "rule", "timeout", "skipped"
CLASSES = (HOOK, TEMPERATURE, RULE, TIMEOUT, CRASH, LAUNCH_TIMEOUT, TEST_FAILED, SKIPPED)


@dataclasses.dataclass(frozen=True)
class Failure:
    case: str
    code: str
    cls: str
    detail: str = ""

    @property
    def line(self) -> str:
        if self.cls == SKIPPED:
            return f"{CASE_SKIPPED}: {self.case}: {self.code}"
        named = self.cls if self.code == self.cls else f"{self.cls}: {self.code}"
        return f"{CASE_FAILED}: {self.case}: {named}" + (f": {self.detail}" if self.detail else "")

    @property
    def record(self) -> dict:
        return {"case": self.case, "code": self.code, "class": self.cls, "detail": self.detail}


@dataclasses.dataclass(frozen=True)
class Relaunch:
    case: str
    attempt: int
    code: str

    @property
    def record(self) -> dict:
        return {"case": self.case, "attempt": self.attempt, "code": self.code}


def failure(case: str, code: str, cls: str, detail: str = "") -> Failure:
    if cls not in CLASSES:
        raise ValueError(f"{cls}: not a failure class, one of {CLASSES}")
    return Failure(case, code, cls, detail)


def lines(records) -> list[str]:
    """The line each block-record failed entry was logged as."""
    return [Failure(record["case"], record["code"], record["class"], record["detail"]).line for record in records]
