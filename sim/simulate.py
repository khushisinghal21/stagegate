"""Synthetic test bench: 200 houses, 8 stages each, 60 checks per stage.

The generator plants the problems, so this measures whether the rules and the transaction
code do what they claim. It is not field data. Run: python -m sim.simulate
"""
from __future__ import annotations

import json
import math
import random
import statistics
import threading
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from app import rules, seed, service

RNG = random.Random(7)
TODAY = date(2026, 12, 29)
STAGES = [("Excavation and footing", 10), ("Plinth beam", 8), ("Ground-floor columns", 12),
          ("Roof slab", 18), ("Brickwork", 14), ("Electrical and plumbing", 12),
          ("Plastering", 12), ("Flooring and finishing", 14)]
N_CRIT, N_MAJ, N_MIN = 6, 18, 36
CONTRACTORS, PER_CONTRACTOR, BAD = 25, 8, {4, 13, 21}
PLANT = {"critical_open": 0.04, "major_open": 0.04, "no_photo": 0.03,
         "copied_photo": 0.03, "uninspected": 0.02}
BENIGN_SAME_STAGE_REUSE = 0.15
OUT = Path(__file__).resolve().parent.parent


def ts(d: date, hours: float) -> datetime:
    return datetime(d.year, d.month, d.day, 9, tzinfo=timezone.utc) + timedelta(hours=hours)


def build(conn) -> list[dict]:
    """Create contractors, houses, stages and checks; return the plan for inspections."""
    houses = []
    cids = [seed.contractor(conn, f"Contractor {i:02d}") for i in range(1, CONTRACTORS + 1)]
    for ci, ct in enumerate(cids, start=1):
        base = RNG.uniform(0.07, 0.09) if ci in BAD else RNG.uniform(0.025, 0.045)
        for h in range(PER_CONTRACTOR):
            budget = RNG.randint(30, 60) * 100_000 * 100  # 30 to 60 lakh INR, in paise
            start = date(2026, 3, 1) + timedelta(days=RNG.randint(0, 60))
            stages, end = [], start
            for name, w in STAGES:
                end = end + timedelta(days=20)
                r = RNG.random()
                delay = RNG.randint(-2, 3) if r < 0.75 else RNG.randint(4, 30) if r < 0.95 else RNG.randint(31, 60)
                stages.append({"name": name, "amount_paise": budget * w // 100, "planned_end": end,
                               "actual_end": end + timedelta(days=delay),
                               "checks": [(f"C{i:02d}", f"critical item {i}", "critical") for i in range(N_CRIT)] +
                                         [(f"M{i:02d}", f"major item {i}", "major") for i in range(N_MAJ)] +
                                         [(f"m{i:02d}", f"minor item {i}", "minor") for i in range(N_MIN)]})
            p = seed.project(conn, ct, f"House {ci:02d}-{h + 1}", RNG.choice(
                ["Bengaluru", "Mysuru", "Chennai", "Hyderabad", "Pune", "Noida"]), stages)
            houses.append({"project": p, "contractor": ci, "base_fail": base, "stages": stages})
    return houses


def inspect_all(conn, houses: list[dict]) -> dict[int, set[str]]:
    """Write inspections and plant problems. Returns {stage_id: set(planted problem kinds)}."""
    planted: dict[int, set[str]] = {}
    benign: set[int] = set()
    rows = []
    severe_photos: list[tuple[str, datetime]] = []  # earlier photos someone could copy
    for hz in houses:
        p = hz["project"]
        for si, sid in enumerate(p["stages"]):
            st = hz["stages"][si]
            day = st["actual_end"] - timedelta(days=2)
            kinds = {k for k, pr in PLANT.items() if RNG.random() < pr}
            older = [ph for ph, at in severe_photos if at < ts(day, 6)]
            if "copied_photo" in kinds and not older:
                kinds.discard("copied_photo")
            planted[sid] = kinds
            codes = list(p["checks"][sid])
            severe = [c for c in codes if c[0] in "CM"]
            target = {k: RNG.choice([c for c in severe if c.startswith("C")] if k == "critical_open" else
                                    [c for c in severe if c.startswith("M")] if k == "major_open" else
                                    severe if k in ("no_photo", "copied_photo") else codes)
                      for k in kinds}
            shared = RNG.sample(severe, 2) if RNG.random() < BENIGN_SAME_STAGE_REUSE else None
            shared_photo = seed.photo(f"shared-{sid}") if shared else None
            if shared and not kinds:
                benign.add(sid)
            for code in codes:
                cid = p["checks"][sid][code]
                sev = code[0]
                if target.get("uninspected") == code:
                    continue
                own_photo = shared_photo if shared and code in shared else seed.photo(f"{sid}-{code}")
                fail_p = hz["base_fail"] if sev in "CM" else 0.06
                first_fail = RNG.random() < fail_p
                stays_open = (target.get("critical_open") == code or target.get("major_open") == code or
                              (sev == "m" and first_fail and RNG.random() < 0.3))
                photo1 = own_photo if sev in "CM" else None
                if first_fail or stays_open:
                    rows.append((cid, "fail", f"eng-{hz['contractor']}", photo1, ts(day, 0), "first inspection"))
                    if stays_open:
                        continue
                    photo1 = seed.photo(f"{sid}-{code}-fixed") if sev in "CM" else None
                if target.get("no_photo") == code:
                    photo1 = None
                if target.get("copied_photo") == code:
                    photo1 = RNG.choice(older)
                rows.append((cid, "pass", f"eng-{hz['contractor']}", photo1, ts(day, 6), ""))
                if photo1 and sev in "CM" and target.get("copied_photo") != code:
                    severe_photos.append((photo1, ts(day, 6)))
    with conn.cursor() as cur, cur.copy("COPY inspections (check_id, result, engineer_id, photo_sha256, "
                                        "inspected_at, note) FROM STDIN") as cp:
        for r in rows:
            cp.write_row(r)
    return planted, benign


def first_pass(conn, houses, planted):
    tally = {"stages": 0, "released": 0, "partial": 0, "held_own_problem": 0, "held_after_earlier_hold": 0,
             "held_clean": 0, "released_with_problem": 0}
    money = {"escrow": 0, "paid": 0, "retained": 0, "penalty": 0, "held": 0, "naive_at_risk": 0}
    reasons: dict[str, int] = {}
    lat = []
    for hz in houses:
        blocked = False
        for si, sid in enumerate(hz["project"]["stages"]):
            amount = hz["stages"][si]["amount_paise"]
            tally["stages"] += 1
            money["escrow"] += amount
            bad = bool(planted[sid])
            if bad:
                money["naive_at_risk"] += amount
            t0 = time.perf_counter()
            out = service.release(conn, sid, str(uuid.uuid4()), "sim", TODAY)
            lat.append((time.perf_counter() - t0) * 1000)
            if out["status"] == rules.HOLD:
                money["held"] += amount
                for r in out["reasons"]:
                    k = r.split(":")[0]
                    k = "previous stage not released" if k.startswith("previous") else " ".join(
                        w for w in k.split() if not w[0].isdigit())
                    reasons[k] = reasons.get(k, 0) + 1
                if bad:
                    tally["held_own_problem"] += 1
                elif blocked:
                    tally["held_after_earlier_hold"] += 1
                else:
                    tally["held_clean"] += 1
                blocked = True
            else:
                rel = out["release"]
                tally["partial" if out["status"] == rules.PARTIAL else "released"] += 1
                money["paid"] += rel["payout_paise"]
                money["retained"] += rel["retention_paise"]
                money["penalty"] += rel["penalty_paise"]
                if bad:
                    tally["released_with_problem"] += 1
    return tally, money, reasons, lat


def fix_and_retry(conn, houses, planted):
    """Site engineers fix every planted problem with a fresh re-inspection; releases are retried in order."""
    fixed = 0
    for hz in houses:
        p = hz["project"]
        for sid in p["stages"]:
            if not planted[sid]:
                continue
            for code, cid in p["checks"][sid].items():
                row = conn.execute("""SELECT result, photo_sha256 FROM inspections WHERE check_id = %s
                                      ORDER BY inspected_at DESC, id DESC LIMIT 1""", (cid,)).fetchone()
                severe = code[0] in "CM"
                reused = severe and row and row["photo_sha256"] and conn.execute(
                    """SELECT 1 FROM inspections i JOIN checks c ON c.id = i.check_id
                        WHERE i.photo_sha256 = %s AND c.stage_id <> %s LIMIT 1""",
                    (row["photo_sha256"], sid)).fetchone()
                if row is None or (severe and (row["result"] == "fail" or not row["photo_sha256"] or reused)):
                    service.add_inspection(conn, cid, "pass", "eng-reinspect", seed.photo(f"{sid}-{code}-re"),
                                           "re-inspected after fix")
                    fixed += 1
    released = 0
    for hz in houses:
        for sid in hz["project"]["stages"]:
            st = conn.execute("SELECT status FROM stages WHERE id = %s", (sid,)).fetchone()["status"]
            if st != "released":
                service.release(conn, sid, str(uuid.uuid4()), "sim", TODAY)
            released += conn.execute("SELECT status FROM stages WHERE id = %s",
                                     (sid,)).fetchone()["status"] == "released"
    return fixed, released


def concurrency(conn, houses_n=50, clicks=10):
    ct = seed.contractor(conn, "Concurrency test")
    stages = []
    for i in range(houses_n):
        p = seed.project(conn, ct, f"Click test {i}", "Bengaluru", [seed.simple_stage()])
        sid = p["stages"][0]
        for code, cid in p["checks"][sid].items():
            service.add_inspection(conn, cid, "pass", "e", None if code[0] == "m" else seed.photo(f"cc-{sid}-{code}"))
        stages.append(sid)
    paid, refused = 0, 0
    lock = threading.Lock()

    def click(sid):
        nonlocal paid, refused
        c = service.connect()
        try:
            service.release(c, sid, str(uuid.uuid4()), "double-clicker", TODAY)
            with lock:
                paid += 1
        except service.AlreadyReleased:
            with lock:
                refused += 1
        finally:
            c.close()
    threads = [threading.Thread(target=click, args=(sid,)) for sid in stages for _ in range(clicks)]
    [t.start() for t in threads]; [t.join() for t in threads]
    rows = conn.execute("SELECT count(*) AS n FROM releases WHERE stage_id = ANY(%s)", (stages,)).fetchone()["n"]
    return {"stages": houses_n, "attempts": houses_n * clicks, "payouts": paid, "refused": refused,
            "release_rows": rows}


def contractor_flags(conn):
    rows = service.contractor_first_pass(conn)
    rows = [r for r in rows if r["name"].startswith("Contractor")]
    n = sum(r["checks"] for r in rows); f = sum(r["first_fails"] for r in rows)
    pooled = f / n
    out = []
    for r in rows:
        rate = r["first_fails"] / r["checks"]
        z = (rate - pooled) / math.sqrt(pooled * (1 - pooled) / r["checks"])
        cnum = int(r["name"].split()[-1])
        out.append({"contractor": r["name"], "checks": r["checks"], "first_fail_rate": round(rate, 4),
                    "z": round(z, 2), "flagged": z > 3, "planted_bad": cnum in BAD})
    return pooled, out


def main():
    conn = service.connect()
    service.init_schema(conn, reset=True)
    t0 = time.time()
    houses = build(conn)
    planted, benign_stages = inspect_all(conn, houses)
    n_insp = conn.execute("SELECT count(*) AS n FROM inspections").fetchone()["n"]
    n_checks = conn.execute("SELECT count(*) AS n FROM checks").fetchone()["n"]
    tally, money, reasons, lat = first_pass(conn, houses, planted)
    benign_held = sum(1 for sid in benign_stages if conn.execute(
        "SELECT reasons FROM decisions WHERE stage_id = %s ORDER BY id LIMIT 1", (sid,)).fetchone()["reasons"]
        and any("reuse" in r for r in conn.execute(
            "SELECT reasons FROM decisions WHERE stage_id = %s ORDER BY id LIMIT 1", (sid,)).fetchone()["reasons"]))
    ledgers = [service.verify_ledger(conn, hz["project"]["id"]) for hz in houses]
    victim = conn.execute("SELECT id, project_id FROM ledger ORDER BY random() LIMIT 1").fetchone()
    conn.execute("UPDATE ledger SET amount_paise = amount_paise - 50000 WHERE id = %s", (victim["id"],))
    tamper = service.verify_ledger(conn, victim["project_id"])
    conn.execute("UPDATE ledger SET amount_paise = amount_paise + 50000 WHERE id = %s", (victim["id"],))
    fixed, released_after = fix_and_retry(conn, houses, planted)
    conc = concurrency(conn)
    pooled, flags = contractor_flags(conn)
    planted_counts = {k: sum(k in v for v in planted.values()) for k in PLANT}
    lat.sort()
    res = {
        "setup": {"houses": len(houses), "contractors": CONTRACTORS, "stages": tally["stages"],
                  "checks": n_checks, "inspections": n_insp, "planted": planted_counts,
                  "stages_with_a_planted_problem": sum(bool(v) for v in planted.values()),
                  "clean_stages_with_one_photo_for_two_checks": len(benign_stages),
                  "of_those_held_for_photo_reuse": benign_held},
        "first_pass": tally, "hold_reasons": reasons,
        "money_inr": {k: round(v / 100) for k, v in money.items()},
        "latency_ms": {"p50": round(statistics.median(lat), 2), "p95": round(lat[int(len(lat) * 0.95)], 2),
                       "max": round(lat[-1], 2)},
        "ledger": {"projects_verified": sum(l["ok"] for l in ledgers), "projects": len(ledgers),
                   "tamper_detected": not tamper["ok"], "tamper_row": victim["id"],
                   "reported_row": tamper["broken_at_ledger_id"]},
        "after_fixes": {"checks_reinspected": fixed, "stages_released": released_after,
                        "stages": tally["stages"]},
        "concurrency": conc,
        "contractors": {"pooled_first_fail_rate": round(pooled, 4), "rows": flags,
                        "flagged": [f["contractor"] for f in flags if f["flagged"]],
                        "planted_bad": [f["contractor"] for f in flags if f["planted_bad"]]},
        "runtime_s": round(time.time() - t0, 1),
    }
    sample_h = next(hz for hz in houses if any(planted[s] for s in hz["project"]["stages"][:5])
                    and hz["contractor"] in BAD)
    res["sample"] = sample_project(conn, sample_h)
    (OUT / "sim" / "results.json").write_text(json.dumps(res, indent=1, default=str))
    (OUT / "docs" / "data.js").write_text("window.SG = " + json.dumps(res, default=str) + ";\n")
    print(json.dumps({k: v for k, v in res.items() if k not in ("sample", "contractors")}, indent=1, default=str))
    print("flagged", res["contractors"]["flagged"], "planted", res["contractors"]["planted_bad"])


def sample_project(conn, hz):
    """The first-pass decisions for one house, for the demo page."""
    p = hz["project"]
    rows = conn.execute(
        """SELECT s.seq, s.name, s.amount_paise, s.planned_end, s.actual_end, d.status, d.reasons
             FROM stages s JOIN LATERAL (SELECT status, reasons FROM decisions WHERE stage_id = s.id
                                          ORDER BY id LIMIT 1) d ON true
            WHERE s.project_id = %s ORDER BY s.seq""", (p["id"],)).fetchall()
    proj = conn.execute("SELECT name, city FROM projects WHERE id = %s", (p["id"],)).fetchone()
    return {"name": proj["name"], "city": proj["city"], "contractor": f"Contractor {hz['contractor']:02d}",
            "stages": [dict(r, amount_inr=r["amount_paise"] // 100) for r in rows]}


if __name__ == "__main__":
    main()
