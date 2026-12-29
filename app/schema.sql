-- StageGate schema (PostgreSQL 16)
CREATE TABLE IF NOT EXISTS contractors (
  id   serial PRIMARY KEY,
  name text NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
  id            serial PRIMARY KEY,
  name          text NOT NULL,
  city          text NOT NULL,
  contractor_id int  NOT NULL REFERENCES contractors(id),
  ledger_head   text NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS stages (
  id           serial PRIMARY KEY,
  project_id   int    NOT NULL REFERENCES projects(id),
  seq          int    NOT NULL,
  name         text   NOT NULL,
  amount_paise bigint NOT NULL CHECK (amount_paise > 0),
  planned_end  date   NOT NULL,
  actual_end   date,
  status       text   NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'held', 'released')),
  UNIQUE (project_id, seq)
);

CREATE TABLE IF NOT EXISTS checks (
  id       serial PRIMARY KEY,
  stage_id int  NOT NULL REFERENCES stages(id),
  code     text NOT NULL,
  title    text NOT NULL,
  severity text NOT NULL CHECK (severity IN ('critical', 'major', 'minor')),
  UNIQUE (stage_id, code)
);

-- Append-only: a re-inspection adds a row; the latest row per check counts.
CREATE TABLE IF NOT EXISTS inspections (
  id           bigserial   PRIMARY KEY,
  check_id     int         NOT NULL REFERENCES checks(id),
  result       text        NOT NULL CHECK (result IN ('pass', 'fail')),
  engineer_id  text        NOT NULL,
  photo_sha256 text,
  inspected_at timestamptz NOT NULL DEFAULT now(),
  note         text        NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS inspections_latest ON inspections (check_id, inspected_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS inspections_photo  ON inspections (photo_sha256);

-- Every release attempt is recorded once per idempotency key, held or not.
CREATE TABLE IF NOT EXISTS decisions (
  id              bigserial PRIMARY KEY,
  stage_id        int  NOT NULL REFERENCES stages(id),
  idempotency_key text NOT NULL UNIQUE,
  status          text NOT NULL,
  reasons         jsonb NOT NULL,
  decided_by      text NOT NULL,
  created_at      timestamptz NOT NULL DEFAULT now()
);

-- At most one release per stage, whatever happens upstream.
CREATE TABLE IF NOT EXISTS releases (
  id              bigserial PRIMARY KEY,
  stage_id        int    NOT NULL UNIQUE REFERENCES stages(id),
  idempotency_key text   NOT NULL UNIQUE REFERENCES decisions(idempotency_key),
  amount_paise    bigint NOT NULL,
  retention_paise bigint NOT NULL,
  penalty_paise   bigint NOT NULL,
  payout_paise    bigint NOT NULL,
  created_at      timestamptz NOT NULL DEFAULT now()
);

-- Hash-chained per project: editing any row breaks every hash after it.
CREATE TABLE IF NOT EXISTS ledger (
  id           bigserial PRIMARY KEY,
  project_id   int    NOT NULL REFERENCES projects(id),
  stage_id     int    NOT NULL REFERENCES stages(id),
  kind         text   NOT NULL CHECK (kind IN ('payout', 'retention', 'penalty')),
  amount_paise bigint NOT NULL,
  prev_hash    text   NOT NULL,
  hash         text   NOT NULL,
  created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ledger_project ON ledger (project_id, id);
