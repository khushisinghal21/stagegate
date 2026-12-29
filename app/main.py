"""HTTP API. Run: uvicorn app.main:app --reload"""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Literal

import os

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from . import service


@asynccontextmanager
async def lifespan(_: FastAPI):
    with service.connect() as conn:
        service.init_schema(conn)
    yield


app = FastAPI(title="StageGate", version="0.1.0", lifespan=lifespan,
              description="Stage-gated escrow release for home construction.")
app.add_middleware(CORSMiddleware,
                   allow_origins=os.environ.get("STAGEGATE_WEB_ORIGINS", "http://localhost:3000").split(","),
                   allow_methods=["GET", "POST"], allow_headers=["Content-Type", "Idempotency-Key", "X-Actor"])


def db():
    conn = service.connect()
    try:
        yield conn
    finally:
        conn.close()


class InspectionIn(BaseModel):
    result: Literal["pass", "fail"]
    engineer_id: str = Field(min_length=1)
    photo_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    note: str = ""


@app.post("/checks/{check_id}/inspections", status_code=201)
def inspect(check_id: int, body: InspectionIn, conn=Depends(db)):
    if conn.execute("SELECT 1 FROM checks WHERE id = %s", (check_id,)).fetchone() is None:
        raise HTTPException(404, "check not found")
    row = service.add_inspection(conn, check_id, body.result, body.engineer_id, body.photo_sha256, body.note)
    return {"id": row["id"], "check_id": check_id, "result": row["result"]}


@app.get("/stages/{stage_id}/evaluation")
def evaluation(stage_id: int, conn=Depends(db)):
    try:
        return service.evaluate_stage(conn, stage_id).as_dict()
    except KeyError:
        raise HTTPException(404, "stage not found")


@app.post("/stages/{stage_id}/release")
def release(stage_id: int, idempotency_key: str = Header(..., min_length=8),
            x_actor: str = Header("unknown"), conn=Depends(db)):
    try:
        out = service.release(conn, stage_id, idempotency_key, x_actor)
    except KeyError:
        raise HTTPException(404, "stage not found")
    except service.KeyReused:
        raise HTTPException(422, "idempotency key already used for a different stage")
    except service.AlreadyReleased as e:
        raise HTTPException(409, {"detail": "stage already released", "release_id": e.release["id"]})
    rel = out["release"]
    return {"status": out["status"], "replayed": out["replayed"], "reasons": out["reasons"],
            "release": None if rel is None else {k: rel[k] for k in
                                                 ("id", "amount_paise", "retention_paise",
                                                  "penalty_paise", "payout_paise")}}


@app.get("/projects/{project_id}/ledger/verify")
def verify(project_id: int, conn=Depends(db)):
    return service.verify_ledger(conn, project_id)


@app.get("/contractors/first-pass")
def first_pass(conn=Depends(db)):
    return service.contractor_first_pass(conn)


@app.get("/projects")
def projects(conn=Depends(db)):
    return service.list_projects(conn)


@app.get("/projects/{project_id}")
def project(project_id: int, conn=Depends(db)):
    p = service.project_detail(conn, project_id)
    if p is None:
        raise HTTPException(404, "project not found")
    return p


@app.get("/stages/{stage_id}/checks")
def checks(stage_id: int, conn=Depends(db)):
    if conn.execute("SELECT 1 FROM stages WHERE id = %s", (stage_id,)).fetchone() is None:
        raise HTTPException(404, "stage not found")
    return service.stage_checks(conn, stage_id)
