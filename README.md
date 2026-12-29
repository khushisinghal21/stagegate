# StageGate

**No stage payment leaves escrow until that stage's checks pass.**

StageGate is a small FastAPI + PostgreSQL service that decides whether a home-construction stage's escrow
payment can be released. I built it as a proof of concept after reading how Brick & Bolt runs construction:
no advance to the contractor at any stage, 470+ QASCON quality checks per floor, penalty-backed timelines and
a retention framework for contractor accountability. This is my guess at the core of that release decision,
written as code you can test.

Screens (Next.js, TypeScript, Tailwind CSS, in `web/`): a **site engineer** checklist (pass or fail each
check, photo hashed in the browser), a **project manager** view with the release button and the exact reason
for every hold, and a **homeowner** view of what was paid, what's in escrow and why. Bench results page
(synthetic data): `docs/index.html`. The release button keeps one `Idempotency-Key` per attempt, so a retry
after a network error can't pay twice.

| Project manager: release held | Site engineer: re-inspect with a photo |
|---|---|
| ![held](docs/screens/2_pm_held.png) | ![engineer](docs/screens/3_engineer.png) |
| **Project manager: paid with retention and delay penalty** | **Homeowner: what was paid and why** |
| ![partial](docs/screens/6_pm_partial.png) | ![owner](docs/screens/7_owner.png) |

Bench results page: ![demo](docs/demo.png)

## What it does

For each stage (footing, plinth beam, columns, roof slab, brickwork, MEP, plastering, finishing):

1. **Order.** Stage *n* is paid only after stage *n−1* was released.
2. **Checks.** Every check must be inspected. A failing **critical** or **major** check holds the stage.
3. **Evidence.** A critical or major pass needs a photo. If that photo was already used earlier in another
   stage or another house, the stage is held. One photo covering two checks in the same stage is fine, and the
   house the photo was copied *from* is not held for someone else's copy.
4. **Retention.** Each open **minor** item retains 2% of the stage amount (capped at 10%) until it is closed.
5. **Delay.** After a 3-day grace, 0.1% of the stage amount per day late is deducted (capped at 5%).
6. **Pay once.** `POST /stages/{id}/release` needs an `Idempotency-Key`. The stage row is locked
   (`SELECT … FOR UPDATE`), the same key replays the first answer, a new key on a paid stage gets `409`, and a
   `UNIQUE` constraint on `releases.stage_id` backs it up.
7. **Ledger.** Payout, retention and penalty entries are hash-chained per house, so editing any amount breaks
   the chain at that row.
8. **Contractor quality.** First-inspection fail rate on critical and major checks per contractor, flagged
   when it is more than 3 standard errors above the pooled rate.

Every decision is stored with its reasons (`decisions` table), held or not, so a site engineer or customer can
see exactly why money did not move.

## Results on a synthetic bench

`python -m sim.simulate` builds 200 houses (25 contractors, 8 stages each, 60 checks per stage: 96,000 checks,
about 100,000 inspections, ₹90.5 crore in escrow) and plants problems: open critical or major checks, passes
with no photo, photos copied from older houses, and checks never inspected.

| | |
|---|---|
| Stages with a planted problem held on the first pass | **235 / 235** |
| Stages paid with a problem | **0** |
| Clean stages held by mistake (incl. 190 that used one photo for two checks) | **0** |
| What a "pay when the stage is marked complete" policy would have paid on problem stages | **₹13.16 crore** |
| After re-inspecting the 259 fixed checks, stages released | **1,600 / 1,600** |
| 500 simultaneous release clicks on 50 stages (10 each, different keys) | **50 payouts, 450 refused** |
| Release decision latency, 60 checks per stage | **p50 11.1 ms, p95 12.1 ms** |
| Ledger tamper test (one amount edited) | **caught at the exact row** |
| Weak contractors flagged by first-pass fail rate | **3 of 3 planted, 0 of 22 others** |

The generator plants every problem, so the hold numbers check that the rules and the transaction code do what
they claim; they are not field results. The contractor flag is the one statistical part: it depends on sample
size, and with fewer houses per contractor it would miss more.

## Run it

```bash
pip install -r requirements.txt
docker compose up -d db                      # or any PostgreSQL 16
export STAGEGATE_DSN=postgresql://postgres:postgres@localhost:5432/stagegate
python -m app.demo                           # three demo houses
uvicorn app.main:app --reload                # API on :8000, docs at /docs

cd web && npm install && npm run dev         # UI on :3000 (NEXT_PUBLIC_API_URL defaults to :8000)

python -m pytest -q                          # 25 tests (set STAGEGATE_TEST_DSN / STAGEGATE_ADMIN_DSN)
python -m sim.simulate                       # rebuilds sim/results.json and docs/data.js
```

API: `GET /projects`, `GET /projects/{id}`, `GET /stages/{id}/checks`, `POST /checks/{id}/inspections`,
`GET /stages/{id}/evaluation` (dry run), `POST /stages/{id}/release` (header `Idempotency-Key`),
`GET /projects/{id}/ledger/verify`, `GET /contractors/first-pass`.

In the demo: Rao residence's columns stage has a failing critical check, so its release is held until the
engineer re-inspects it; Iyer residence's footing reuses a photo from Rao's footing; Sharma residence's footing
finished 12 days late with two minor items open, so it pays with retention and a delay penalty.

## Layout

```
app/rules.py     pure release rules (no database, no clock), easy to unit test
app/service.py   snapshot a stage, decide, lock, pay once, hash-chain the ledger
app/schema.sql   PostgreSQL schema: append-only inspections, decisions, releases, ledger
app/main.py      FastAPI endpoints
app/demo.py      three demo houses for the UI
web/             Next.js + TypeScript + Tailwind screens: engineer, project manager, homeowner
sim/simulate.py  the synthetic bench above
tests/           rule tests, PostgreSQL tests (concurrency, replay, tamper), API tests (25)
```

## What I'd ask the Brick & Bolt team

When a site engineer fails a QASCON check, does that hold the escrow release for that stage automatically, or
does a person sign off? And is a photo checked against earlier uploads, or only for being present?

Khushi Singhal · khushisinghal736@gmail.com · linkedin.com/in/khushi-singhal-200421kh · github.com/khushisinghal21
