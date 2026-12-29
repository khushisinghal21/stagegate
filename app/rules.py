"""Release rules for one construction stage.

Pure functions only: no database, no clock. The service layer loads a snapshot of
the stage and passes it in, so every rule can be tested on plain data.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

RELEASE = "release"   # full stage amount (minus any delay penalty) leaves escrow
PARTIAL = "partial"   # released, but part is retained until minor items are closed
HOLD = "hold"         # nothing leaves escrow

SEVERE = ("critical", "major")


@dataclass(frozen=True)
class Policy:
    retention_per_minor_bp: int = 200   # 2% of the stage amount per open minor item
    retention_cap_bp: int = 1000        # never retain more than 10%
    penalty_per_day_bp: int = 10        # 0.1% of the stage amount per day late
    penalty_cap_bp: int = 500           # never deduct more than 5% for delay
    grace_days: int = 3


@dataclass(frozen=True)
class StageIn:
    id: int
    project_id: int
    seq: int
    name: str
    amount_paise: int
    planned_end: date
    actual_end: date | None


@dataclass(frozen=True)
class CheckState:
    """A check and its latest inspection (result is None if never inspected)."""
    code: str
    severity: str
    result: str | None
    photo_sha256: str | None


@dataclass
class Decision:
    status: str
    reasons: list[str] = field(default_factory=list)
    amount_paise: int = 0
    retention_paise: int = 0
    penalty_paise: int = 0
    payout_paise: int = 0
    days_late: int = 0

    def as_dict(self) -> dict:
        return dict(status=self.status, reasons=self.reasons, amount_paise=self.amount_paise,
                    retention_paise=self.retention_paise, penalty_paise=self.penalty_paise,
                    payout_paise=self.payout_paise, days_late=self.days_late)


def _bp(amount: int, bp: int) -> int:
    return amount * bp // 10_000


def days_late(stage: StageIn, today: date, policy: Policy) -> int:
    end = stage.actual_end or today
    return max(0, (end - stage.planned_end).days - policy.grace_days)


def evaluate(stage: StageIn, checks: list[CheckState], prev_released: bool,
             other_photo_uses: dict[str, list[tuple[int, int]]], today: date,
             policy: Policy = Policy()) -> Decision:
    """Decide whether this stage's escrow amount can be released.

    other_photo_uses maps a photo hash to the (project_id, stage_id) pairs where the same
    photo had already been used, before this inspection, OUTSIDE this stage. One photo covering
    two checks in the same stage is normal; an older photo from another stage or house is not.
    """
    reasons: list[str] = []

    if stage.seq > 1 and not prev_released:
        reasons.append("previous stage has not been released")

    uninspected = [c.code for c in checks if c.result is None]
    if uninspected:
        reasons.append(f"{len(uninspected)} check(s) never inspected: {', '.join(uninspected[:3])}")

    for sev in SEVERE:
        open_ = [c.code for c in checks if c.severity == sev and c.result == "fail"]
        if open_:
            reasons.append(f"{len(open_)} {sev} check(s) failing: {', '.join(open_[:3])}")

    no_photo = [c.code for c in checks
                if c.severity in SEVERE and c.result == "pass" and not c.photo_sha256]
    if no_photo:
        reasons.append(f"{len(no_photo)} critical/major pass(es) without photo evidence: {', '.join(no_photo[:3])}")

    reused = []
    for c in checks:
        if c.severity in SEVERE and c.result == "pass" and c.photo_sha256 in other_photo_uses:
            where = other_photo_uses[c.photo_sha256][0]
            reused.append(f"{c.code} (same photo as project {where[0]}, stage {where[1]})")
    if reused:
        reasons.append(f"{len(reused)} pass(es) reuse a photo from another stage: {'; '.join(reused[:2])}")

    late = days_late(stage, today, policy)
    if reasons:
        return Decision(HOLD, reasons, amount_paise=stage.amount_paise, days_late=late)

    open_minor = sum(1 for c in checks if c.severity == "minor" and c.result == "fail")
    retention = min(_bp(stage.amount_paise, policy.retention_per_minor_bp * open_minor),
                    _bp(stage.amount_paise, policy.retention_cap_bp))
    penalty = min(_bp(stage.amount_paise, policy.penalty_per_day_bp * late),
                  _bp(stage.amount_paise, policy.penalty_cap_bp))
    out: list[str] = []
    if open_minor:
        out.append(f"{open_minor} minor item(s) open: retaining {retention / 100:,.0f} INR until closed")
    if penalty:
        out.append(f"{late} day(s) late after grace: {penalty / 100:,.0f} INR delay penalty")
    status = PARTIAL if open_minor else RELEASE
    return Decision(status, out, amount_paise=stage.amount_paise, retention_paise=retention,
                    penalty_paise=penalty, payout_paise=stage.amount_paise - retention - penalty,
                    days_late=late)
