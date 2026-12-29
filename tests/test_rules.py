from datetime import date

from app import rules
from app.rules import CheckState as C, StageIn

P = "a" * 64
STAGE = StageIn(1, 10, 2, "Ground-floor slab", 1_000_000_00, date(2026, 12, 1), date(2026, 12, 1))
TODAY = date(2026, 12, 29)


def clean():
    return [C("C1", "critical", "pass", P), C("M1", "major", "pass", "b" * 64), C("m1", "minor", "pass", None)]


def ev(checks, prev=True, uses=None, stage=STAGE):
    return rules.evaluate(stage, checks, prev, uses or {}, TODAY)


def test_clean_stage_releases_full_amount():
    d = ev(clean())
    assert d.status == rules.RELEASE and d.payout_paise == STAGE.amount_paise and d.reasons == []


def test_open_critical_holds():
    cs = clean(); cs[0] = C("C1", "critical", "fail", P)
    d = ev(cs)
    assert d.status == rules.HOLD and "critical" in d.reasons[0] and d.payout_paise == 0


def test_open_major_holds():
    cs = clean(); cs[1] = C("M1", "major", "fail", None)
    assert ev(cs).status == rules.HOLD


def test_uninspected_check_holds():
    assert ev(clean() + [C("m2", "minor", None, None)]).status == rules.HOLD


def test_severe_pass_without_photo_holds_but_minor_does_not():
    cs = clean(); cs[0] = C("C1", "critical", "pass", None)
    assert ev(cs).status == rules.HOLD
    assert ev(clean()).status == rules.RELEASE  # m1 passes with no photo and that's fine


def test_photo_reused_from_another_stage_holds():
    d = ev(clean(), uses={P: [(99, 7)]})
    assert d.status == rules.HOLD and "project 99, stage 7" in d.reasons[0]


def test_same_photo_twice_inside_one_stage_is_fine():
    cs = [C("C1", "critical", "pass", P), C("C2", "critical", "pass", P)]
    assert ev(cs).status == rules.RELEASE


def test_previous_stage_must_be_released_first():
    assert ev(clean(), prev=False).status == rules.HOLD
    first = StageIn(1, 10, 1, "Excavation", 100_00, date(2026, 12, 1), date(2026, 12, 1))
    assert ev(clean(), prev=False, stage=first).status == rules.RELEASE


def test_open_minors_release_with_capped_retention():
    two = clean()[:2] + [C("m1", "minor", "fail", None), C("m2", "minor", "fail", None)]
    d = ev(two)
    assert d.status == rules.PARTIAL and d.retention_paise == STAGE.amount_paise * 4 // 100
    many = clean()[:2] + [C(f"m{i}", "minor", "fail", None) for i in range(9)]
    assert ev(many).retention_paise == STAGE.amount_paise // 10  # capped at 10%


def test_delay_penalty_after_grace_and_capped():
    late = StageIn(1, 10, 2, "Slab", 1_000_000_00, date(2026, 12, 1), date(2026, 12, 14))  # 13 days, 10 after grace
    d = ev(clean(), stage=late)
    assert d.days_late == 10 and d.penalty_paise == late.amount_paise * 10 // 1000
    very = StageIn(1, 10, 2, "Slab", 1_000_000_00, date(2026, 10, 1), date(2026, 12, 14))
    assert ev(clean(), stage=very).penalty_paise == very.amount_paise * 5 // 100
    on_time = StageIn(1, 10, 2, "Slab", 1_000_000_00, date(2026, 12, 1), date(2026, 12, 4))
    assert ev(clean(), stage=on_time).penalty_paise == 0


def test_unfinished_stage_counts_days_late_until_today():
    open_ = StageIn(1, 10, 2, "Slab", 1_000_000_00, date(2026, 12, 20), None)
    assert ev(clean(), stage=open_).days_late == 6


def test_money_adds_up():
    cs = clean()[:2] + [C("m1", "minor", "fail", None)]
    late = StageIn(1, 10, 2, "Slab", 777_777_77, date(2026, 12, 1), date(2026, 12, 20))
    d = ev(cs, stage=late)
    assert d.payout_paise + d.retention_paise + d.penalty_paise == late.amount_paise
