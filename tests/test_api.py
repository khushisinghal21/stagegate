from fastapi.testclient import TestClient

from app import seed
from app.main import app


def test_api_flow(conn):
    ct = seed.contractor(conn, "Acme")
    p = seed.project(conn, ct, "H1", "Bengaluru", [seed.simple_stage(n_critical=1, n_major=0, n_minor=0)])
    sid = p["stages"][0]; cid = p["checks"][sid]["C0"]
    with TestClient(app) as client:
        assert client.post(f"/checks/{cid}/inspections", json={"result": "pass", "engineer_id": "e1",
                                                               "photo_sha256": "bad"}).status_code == 422
        r = client.post(f"/checks/{cid}/inspections",
                        json={"result": "pass", "engineer_id": "e1", "photo_sha256": seed.photo("p")})
        assert r.status_code == 201
        assert client.get(f"/stages/{sid}/evaluation").json()["status"] == "release"
        assert client.post(f"/stages/{sid}/release").status_code == 422          # no Idempotency-Key
        r = client.post(f"/stages/{sid}/release", headers={"Idempotency-Key": "k-00000001"})
        assert r.status_code == 200 and r.json()["release"]["payout_paise"] == 400_000_00
        again = client.post(f"/stages/{sid}/release", headers={"Idempotency-Key": "k-00000001"})
        assert again.json()["replayed"] is True
        assert client.post(f"/stages/{sid}/release", headers={"Idempotency-Key": "k-00000002"}).status_code == 409
        assert client.get(f"/projects/{p['id']}/ledger/verify").json()["ok"] is True
        assert client.get("/stages/999999/evaluation").status_code == 404


def test_read_endpoints(conn):
    ct = seed.contractor(conn, "Acme")
    p = seed.project(conn, ct, "H1", "Bengaluru", [seed.simple_stage(n_critical=1, n_major=0, n_minor=1)])
    sid = p["stages"][0]
    with TestClient(app) as client:
        lst = client.get("/projects").json()
        assert lst[0]["name"] == "H1" and lst[0]["stages"] == 1
        d = client.get(f"/projects/{p['id']}").json()
        assert d["stages"][0]["status"] == "open" and d["ledger"]["ok"]
        cs = client.get(f"/stages/{sid}/checks").json()
        assert [c["severity"] for c in cs] == ["critical", "minor"] and cs[0]["result"] is None
        assert client.get("/projects/999").status_code == 404
        assert client.get("/stages/999/checks").status_code == 404
        r = client.options("/projects", headers={"Origin": "http://localhost:3000",
                                                 "Access-Control-Request-Method": "GET"})
        assert r.headers["access-control-allow-origin"] == "http://localhost:3000"
