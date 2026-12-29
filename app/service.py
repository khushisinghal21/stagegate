"""Database side: load a stage snapshot, decide, and release money at most once."""
from __future__ import annotations

import hashlib
import json
import os
from datetime import date
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from . import rules

DSN = os.environ.get("STAGEGATE_DSN", "postgresql://postgres@/stagegate?host=/tmp&port=5433")


class AlreadyReleased(Exception):
    def __init__(self, release: dict):
        super().__init__("stage already released")
        self.release = release


class KeyReused(Exception):
    pass


def connect(dsn: str = DSN) -> psycopg.Connection:
    return psycopg.connect(dsn, row_factory=dict_row, autocommit=True)


def init_schema(conn: psycopg.Connection, reset: bool = False) -> None:
    if reset:
        conn.execute("DROP TABLE IF EXISTS ledger, releases, decisions, inspections, checks, "
                     "stages, projects, contractors CASCADE")
    conn.execute((Path(__file__).with_name("schema.sql")).read_text())


def _snapshot(conn, stage: dict) -> tuple[rules.StageIn, list[rules.CheckState], bool, dict]:
    st = rules.StageIn(stage["id"], stage["project_id"], stage["seq"], stage["name"],
                       stage["amount_paise"], stage["planned_end"], stage["actual_end"])
    prev_released = True
    if stage["seq"] > 1:
        row = conn.execute("SELECT status FROM stages WHERE project_id = %s AND seq = %s",
                           (stage["project_id"], stage["seq"] - 1)).fetchone()
        prev_released = bool(row and row["status"] == "released")
    rows = conn.execute(
        """SELECT c.code, c.severity, i.result, i.photo_sha256, i.inspected_at
             FROM checks c
             LEFT JOIN LATERAL (
               SELECT result, photo_sha256, inspected_at FROM inspections
                WHERE check_id = c.id ORDER BY inspected_at DESC, id DESC LIMIT 1) i ON true
            WHERE c.stage_id = %s ORDER BY c.code""", (stage["id"],)).fetchall()
    checks = [rules.CheckState(r["code"], r["severity"], r["result"], r["photo_sha256"]) for r in rows]
    # A photo only counts as copied if it was already used somewhere else BEFORE this inspection,
    # so the house it was copied from is not held for someone else's copy.
    seen: dict[str, object] = {}
    for r in rows:
        if r["photo_sha256"] and r["result"] == "pass" and r["severity"] in rules.SEVERE:
            seen[r["photo_sha256"]] = max(seen.get(r["photo_sha256"], r["inspected_at"]), r["inspected_at"])
    uses: dict[str, list[tuple[int, int]]] = {}
    if seen:
        for r in conn.execute(
                """SELECT DISTINCT u.photo, s.project_id, s.id AS stage_id
                     FROM unnest(%s::text[], %s::timestamptz[]) AS u(photo, at)
                     JOIN inspections i ON i.photo_sha256 = u.photo AND i.inspected_at < u.at
                     JOIN checks c ON c.id = i.check_id JOIN stages s ON s.id = c.stage_id
                    WHERE s.id <> %s ORDER BY s.project_id, s.id""",
                (list(seen), list(seen.values()), stage["id"])):
            uses.setdefault(r["photo"], []).append((r["project_id"], r["stage_id"]))
    return st, checks, prev_released, uses


def evaluate_stage(conn, stage_id: int, today: date | None = None) -> rules.Decision:
    """Dry run: what would happen if someone pressed release now."""
    stage = conn.execute("SELECT * FROM stages WHERE id = %s", (stage_id,)).fetchone()
    if stage is None:
        raise KeyError(stage_id)
    return rules.evaluate(*_snapshot(conn, stage), today=today or date.today())


def _chain(prev: str, project_id: int, stage_id: int, kind: str, amount: int) -> str:
    return hashlib.sha256(f"{prev}|{project_id}|{stage_id}|{kind}|{amount}".encode()).hexdigest()


def release(conn, stage_id: int, idempotency_key: str, actor: str,
            today: date | None = None) -> dict:
    """Try to release a stage's escrow amount.

    Safe to call twice: the same key returns the first answer, and a different key on an
    already-released stage raises AlreadyReleased. Concurrent calls serialize on the stage row.
    """
    today = today or date.today()
    with conn.transaction():
        stage = conn.execute("SELECT * FROM stages WHERE id = %s FOR UPDATE", (stage_id,)).fetchone()
        if stage is None:
            raise KeyError(stage_id)
        prior = conn.execute("SELECT * FROM decisions WHERE idempotency_key = %s",
                             (idempotency_key,)).fetchone()
        if prior is not None:
            if prior["stage_id"] != stage_id:
                raise KeyReused(idempotency_key)
            rel = conn.execute("SELECT * FROM releases WHERE idempotency_key = %s",
                               (idempotency_key,)).fetchone()
            return {"replayed": True, "status": prior["status"], "reasons": prior["reasons"],
                    "release": rel}
        if stage["status"] == "released":
            rel = conn.execute("SELECT * FROM releases WHERE stage_id = %s", (stage_id,)).fetchone()
            raise AlreadyReleased(rel)

        # Lock the project row too, so ledger entries for one house form a single chain.
        project = conn.execute("SELECT * FROM projects WHERE id = %s FOR UPDATE",
                               (stage["project_id"],)).fetchone()
        decision = rules.evaluate(*_snapshot(conn, stage), today=today)
        conn.execute("""INSERT INTO decisions (stage_id, idempotency_key, status, reasons, decided_by)
                        VALUES (%s, %s, %s, %s, %s)""",
                     (stage_id, idempotency_key, decision.status, Jsonb(decision.reasons), actor))
        if decision.status == rules.HOLD:
            conn.execute("UPDATE stages SET status = 'held' WHERE id = %s", (stage_id,))
            return {"replayed": False, "status": decision.status, "reasons": decision.reasons,
                    "release": None}

        rel = conn.execute(
            """INSERT INTO releases (stage_id, idempotency_key, amount_paise, retention_paise,
                                     penalty_paise, payout_paise)
               VALUES (%s, %s, %s, %s, %s, %s) RETURNING *""",
            (stage_id, idempotency_key, decision.amount_paise, decision.retention_paise,
             decision.penalty_paise, decision.payout_paise)).fetchone()
        head = project["ledger_head"]
        for kind, amount in (("payout", decision.payout_paise), ("retention", decision.retention_paise),
                             ("penalty", decision.penalty_paise)):
            if amount <= 0:
                continue
            h = _chain(head, project["id"], stage_id, kind, amount)
            conn.execute("""INSERT INTO ledger (project_id, stage_id, kind, amount_paise, prev_hash, hash)
                            VALUES (%s, %s, %s, %s, %s, %s)""",
                         (project["id"], stage_id, kind, amount, head, h))
            head = h
        conn.execute("UPDATE projects SET ledger_head = %s WHERE id = %s", (head, project["id"]))
        conn.execute("UPDATE stages SET status = 'released' WHERE id = %s", (stage_id,))
        return {"replayed": False, "status": decision.status, "reasons": decision.reasons,
                "release": rel}


def verify_ledger(conn, project_id: int) -> dict:
    """Recompute the hash chain; report the first row that no longer matches."""
    head = ""
    rows = conn.execute("SELECT * FROM ledger WHERE project_id = %s ORDER BY id", (project_id,)).fetchall()
    for r in rows:
        expect = _chain(head, r["project_id"], r["stage_id"], r["kind"], r["amount_paise"])
        if r["prev_hash"] != head or r["hash"] != expect:
            return {"ok": False, "entries": len(rows), "broken_at_ledger_id": r["id"]}
        head = r["hash"]
    stored = conn.execute("SELECT ledger_head FROM projects WHERE id = %s", (project_id,)).fetchone()
    return {"ok": stored["ledger_head"] == head, "entries": len(rows), "broken_at_ledger_id": None}


def add_inspection(conn, check_id: int, result: str, engineer_id: str,
                   photo_sha256: str | None, note: str = "") -> dict:
    """Record an inspection. If the stage was held, it goes back to open for a fresh decision."""
    with conn.transaction():
        row = conn.execute(
            """INSERT INTO inspections (check_id, result, engineer_id, photo_sha256, note)
               VALUES (%s, %s, %s, %s, %s) RETURNING *""",
            (check_id, result, engineer_id, photo_sha256, note)).fetchone()
        conn.execute("""UPDATE stages SET status = 'open'
                         WHERE id = (SELECT stage_id FROM checks WHERE id = %s) AND status = 'held'""",
                     (check_id,))
        return row


def contractor_first_pass(conn) -> list[dict]:
    """First-inspection fail rate on critical and major checks, per contractor."""
    return conn.execute(
        """WITH first AS (
             SELECT DISTINCT ON (i.check_id) i.check_id, i.result
               FROM inspections i ORDER BY i.check_id, i.inspected_at, i.id)
           SELECT p.contractor_id, ct.name, count(*) AS checks,
                  count(*) FILTER (WHERE f.result = 'fail') AS first_fails
             FROM first f JOIN checks c ON c.id = f.check_id
             JOIN stages s ON s.id = c.stage_id JOIN projects p ON p.id = s.project_id
             JOIN contractors ct ON ct.id = p.contractor_id
            WHERE c.severity IN ('critical', 'major')
            GROUP BY p.contractor_id, ct.name ORDER BY p.contractor_id""").fetchall()


# ---- read models for the UI -------------------------------------------------

def list_projects(conn) -> list[dict]:
    return conn.execute(
        """SELECT p.id, p.name, p.city, ct.name AS contractor,
                  count(s.id) AS stages,
                  count(s.id) FILTER (WHERE s.status = 'released') AS released,
                  count(s.id) FILTER (WHERE s.status = 'held') AS held,
                  coalesce(sum(s.amount_paise), 0) AS amount_paise
             FROM projects p JOIN contractors ct ON ct.id = p.contractor_id
             LEFT JOIN stages s ON s.project_id = p.id
            GROUP BY p.id, ct.name ORDER BY p.id""").fetchall()


def project_detail(conn, project_id: int) -> dict | None:
    p = conn.execute("""SELECT p.id, p.name, p.city, ct.name AS contractor
                          FROM projects p JOIN contractors ct ON ct.id = p.contractor_id
                         WHERE p.id = %s""", (project_id,)).fetchone()
    if p is None:
        return None
    stages = conn.execute(
        """SELECT s.id, s.seq, s.name, s.amount_paise, s.planned_end, s.actual_end, s.status,
                  d.status AS last_decision, d.reasons AS last_reasons, d.created_at AS decided_at,
                  r.payout_paise, r.retention_paise, r.penalty_paise,
                  (SELECT count(*) FROM checks c WHERE c.stage_id = s.id) AS checks
             FROM stages s
             LEFT JOIN LATERAL (SELECT status, reasons, created_at FROM decisions
                                 WHERE stage_id = s.id ORDER BY id DESC LIMIT 1) d ON true
             LEFT JOIN releases r ON r.stage_id = s.id
            WHERE s.project_id = %s ORDER BY s.seq""", (project_id,)).fetchall()
    return dict(p, stages=stages, ledger=verify_ledger(conn, project_id))


def stage_checks(conn, stage_id: int) -> list[dict]:
    return conn.execute(
        """SELECT c.id, c.code, c.title, c.severity,
                  i.result, i.photo_sha256, i.engineer_id, i.inspected_at, i.note
             FROM checks c
             LEFT JOIN LATERAL (SELECT result, photo_sha256, engineer_id, inspected_at, note
                                  FROM inspections WHERE check_id = c.id
                                 ORDER BY inspected_at DESC, id DESC LIMIT 1) i ON true
            WHERE c.stage_id = %s
            ORDER BY CASE c.severity WHEN 'critical' THEN 0 WHEN 'major' THEN 1 ELSE 2 END, c.code""",
        (stage_id,)).fetchall()
