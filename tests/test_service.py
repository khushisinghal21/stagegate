import threading
import uuid
from datetime import date

import pytest

from app import rules, seed, service
from tests.conftest import TEST_DSN

TODAY = date(2026, 12, 29)


def house(conn, n_stages=2, name="H1"):
    ct = seed.contractor(conn, "Acme Builders")
    return seed.project(conn, ct, name, "Bengaluru", [seed.simple_stage(f"S{i}") for i in range(n_stages)])


def pass_all(conn, proj, stage_idx, tag=""):
    sid = proj["stages"][stage_idx]
    for code, cid in proj["checks"][sid].items():
        sev_photo = None if code.startswith("m") else seed.photo(f"{proj['id']}-{sid}-{code}{tag}")
        service.add_inspection(conn, cid, "pass", "eng-1", sev_photo)


def key():
    return str(uuid.uuid4())


def test_clean_release_writes_one_release_and_a_valid_ledger(conn):
    p = house(conn, 1); pass_all(conn, p, 0)
    out = service.release(conn, p["stages"][0], key(), "pm", TODAY)
    assert out["status"] == rules.RELEASE and out["release"]["payout_paise"] == 400_000_00
    assert service.verify_ledger(conn, p["id"]) == {"ok": True, "entries": 1, "broken_at_ledger_id": None}


def test_same_key_twice_is_replayed_not_paid_twice(conn):
    p = house(conn, 1); pass_all(conn, p, 0); k = key()
    a = service.release(conn, p["stages"][0], k, "pm", TODAY)
    b = service.release(conn, p["stages"][0], k, "pm", TODAY)
    assert b["replayed"] and b["release"]["id"] == a["release"]["id"]
    assert conn.execute("SELECT count(*) AS n FROM releases").fetchone()["n"] == 1


def test_new_key_after_release_is_refused(conn):
    p = house(conn, 1); pass_all(conn, p, 0)
    service.release(conn, p["stages"][0], key(), "pm", TODAY)
    with pytest.raises(service.AlreadyReleased):
        service.release(conn, p["stages"][0], key(), "pm", TODAY)


def test_key_reused_for_another_stage_is_refused(conn):
    p = house(conn, 2); pass_all(conn, p, 0); pass_all(conn, p, 1); k = key()
    service.release(conn, p["stages"][0], k, "pm", TODAY)
    with pytest.raises(service.KeyReused):
        service.release(conn, p["stages"][1], k, "pm", TODAY)


def _hammer(stage_id, keys):
    results, errors = [], []

    def worker(k):
        c = service.connect(TEST_DSN)
        try:
            results.append(service.release(c, stage_id, k, "pm", TODAY))
        except service.AlreadyReleased:
            errors.append("already")
        finally:
            c.close()
    ts = [threading.Thread(target=worker, args=(k,)) for k in keys]
    [t.start() for t in ts]; [t.join() for t in ts]
    return results, errors


def test_twenty_concurrent_clicks_with_different_keys_pay_once(conn):
    p = house(conn, 1); pass_all(conn, p, 0)
    results, errors = _hammer(p["stages"][0], [key() for _ in range(20)])
    assert len(results) == 1 and len(errors) == 19
    assert conn.execute("SELECT count(*) AS n FROM ledger WHERE kind = 'payout'").fetchone()["n"] == 1


def test_twenty_concurrent_retries_with_the_same_key_pay_once(conn):
    p = house(conn, 1); pass_all(conn, p, 0); k = key()
    results, errors = _hammer(p["stages"][0], [k] * 20)
    assert len(results) == 20 and sum(r["replayed"] for r in results) == 19 and not errors
    assert conn.execute("SELECT count(*) AS n FROM releases").fetchone()["n"] == 1


def test_stage_two_cannot_be_paid_before_stage_one(conn):
    p = house(conn, 2); pass_all(conn, p, 0); pass_all(conn, p, 1)
    out = service.release(conn, p["stages"][1], key(), "pm", TODAY)
    assert out["status"] == rules.HOLD and "previous stage" in out["reasons"][0]


def test_hold_then_fix_then_release(conn):
    p = house(conn, 1); sid = p["stages"][0]; pass_all(conn, p, 0)
    c0 = p["checks"][sid]["C0"]
    service.add_inspection(conn, c0, "fail", "eng-1", seed.photo("crack"), "honeycombing in column")
    held = service.release(conn, sid, key(), "pm", TODAY)
    assert held["status"] == rules.HOLD
    assert conn.execute("SELECT status FROM stages WHERE id = %s", (sid,)).fetchone()["status"] == "held"
    service.add_inspection(conn, c0, "pass", "eng-2", seed.photo("crack-fixed"), "re-cast and cured")
    assert service.release(conn, sid, key(), "pm", TODAY)["status"] == rules.RELEASE


def test_photo_copied_from_another_house_holds(conn):
    p1 = house(conn, 1, "H1"); pass_all(conn, p1, 0)
    p2 = house(conn, 1, "H2"); sid = p2["stages"][0]
    for code, cid in p2["checks"][sid].items():
        photo = seed.photo(f"{p1['id']}-{p1['stages'][0]}-C0") if code == "C0" else seed.photo(f"x-{code}")
        service.add_inspection(conn, cid, "pass", "eng-9", None if code.startswith("m") else photo)
    out = service.release(conn, sid, key(), "pm", TODAY)
    assert out["status"] == rules.HOLD and "reuse a photo" in out["reasons"][0]
    # The house the photo was copied FROM is not punished for the copy.
    assert service.release(conn, p1["stages"][0], key(), "pm", TODAY)["status"] == rules.RELEASE


def test_tampering_with_a_ledger_amount_is_detected(conn):
    p = house(conn, 2); pass_all(conn, p, 0); pass_all(conn, p, 1)
    service.release(conn, p["stages"][0], key(), "pm", TODAY)
    service.release(conn, p["stages"][1], key(), "pm", TODAY)
    first = conn.execute("SELECT id FROM ledger ORDER BY id LIMIT 1").fetchone()["id"]
    conn.execute("UPDATE ledger SET amount_paise = amount_paise + 100000 WHERE id = %s", (first,))
    assert service.verify_ledger(conn, p["id"]) == {"ok": False, "entries": 2, "broken_at_ledger_id": first}


def test_open_minor_retention_and_delay_penalty_reach_the_ledger(conn):
    ct = seed.contractor(conn, "Slow Builders")
    st = seed.simple_stage("Slab", planned_end=date(2026, 12, 1), actual_end=date(2026, 12, 14))
    p = seed.project(conn, ct, "H3", "Pune", [st]); sid = p["stages"][0]; pass_all(conn, p, 0)
    service.add_inspection(conn, p["checks"][sid]["m0"], "fail", "eng-1", None, "skirting gap")
    out = service.release(conn, sid, key(), "pm", TODAY)
    assert out["status"] == rules.PARTIAL
    kinds = {r["kind"]: r["amount_paise"] for r in conn.execute("SELECT kind, amount_paise FROM ledger")}
    assert kinds == {"payout": 400_000_00 - 8_000_00 - 4_000_00, "retention": 8_000_00, "penalty": 4_000_00}
    assert service.verify_ledger(conn, p["id"])["ok"]
