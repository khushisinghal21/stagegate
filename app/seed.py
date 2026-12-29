"""Helpers to create projects, stages and checks (used by tests and the simulation)."""
from __future__ import annotations

import hashlib
from datetime import date


def photo(tag: str) -> str:
    """A stand-in for the SHA-256 of an uploaded site photo."""
    return hashlib.sha256(tag.encode()).hexdigest()


def contractor(conn, name: str) -> int:
    return conn.execute("INSERT INTO contractors (name) VALUES (%s) RETURNING id", (name,)).fetchone()["id"]


def project(conn, contractor_id: int, name: str, city: str, stages: list[dict]) -> dict:
    """stages: [{name, amount_paise, planned_end, actual_end, checks: [(code, title, severity)]}]
    Returns {"id": project_id, "stages": [stage_id...], "checks": {stage_id: {code: check_id}}}."""
    pid = conn.execute("INSERT INTO projects (name, city, contractor_id) VALUES (%s, %s, %s) RETURNING id",
                       (name, city, contractor_id)).fetchone()["id"]
    out = {"id": pid, "stages": [], "checks": {}}
    for seq, s in enumerate(stages, start=1):
        sid = conn.execute(
            """INSERT INTO stages (project_id, seq, name, amount_paise, planned_end, actual_end)
               VALUES (%s, %s, %s, %s, %s, %s) RETURNING id""",
            (pid, seq, s["name"], s["amount_paise"], s["planned_end"], s.get("actual_end"))).fetchone()["id"]
        out["stages"].append(sid)
        out["checks"][sid] = {}
        for code, title, sev in s["checks"]:
            cid = conn.execute("INSERT INTO checks (stage_id, code, title, severity) VALUES (%s, %s, %s, %s) "
                               "RETURNING id", (sid, code, title, sev)).fetchone()["id"]
            out["checks"][sid][code] = cid
    return out


def simple_stage(name: str = "Plinth beam", amount_inr: int = 400_000, planned_end=date(2026, 12, 1),
                 actual_end=date(2026, 12, 1), n_critical=2, n_major=2, n_minor=3) -> dict:
    checks = ([(f"C{i}", f"critical {i}", "critical") for i in range(n_critical)] +
              [(f"M{i}", f"major {i}", "major") for i in range(n_major)] +
              [(f"m{i}", f"minor {i}", "minor") for i in range(n_minor)])
    return {"name": name, "amount_paise": amount_inr * 100, "planned_end": planned_end,
            "actual_end": actual_end, "checks": checks}
