-- 001_initial_schema.sql
-- Agreed Phase 1 schema. Change only together (see AGENTS.md).
-- Requires PostgreSQL with the TimescaleDB extension.

CREATE EXTENSION IF NOT EXISTS timescaledb;

-- Markets being tracked and where they settle
CREATE TABLE markets (
  ticker        TEXT PRIMARY KEY,
  venue         TEXT NOT NULL CHECK (venue IN ('kalshi', 'polymarket')),
  city          TEXT,
  station_id    TEXT,                   -- settling station, from the rulebook
  threshold_f   NUMERIC,
  close_time    TIMESTAMPTZ
);

-- Price snapshots
CREATE TABLE prices (
  ts            TIMESTAMPTZ NOT NULL,   -- our receive time (chrony-synced)
  ticker        TEXT REFERENCES markets,
  yes_bid       NUMERIC,
  yes_ask       NUMERIC,
  last_price    NUMERIC
);
SELECT create_hypertable('prices', 'ts');
CREATE INDEX ON prices (ticker, ts DESC);

-- Station readings
CREATE TABLE observations (
  ts            TIMESTAMPTZ NOT NULL,   -- observation time
  fetched_at    TIMESTAMPTZ NOT NULL,   -- when we saw it (latency study)
  station_id    TEXT NOT NULL,
  temp_f        NUMERIC,
  product       TEXT,                   -- 'hourly' or 'daily_climate_report'
  is_final      BOOLEAN DEFAULT FALSE
);
SELECT create_hypertable('observations', 'ts');
CREATE INDEX ON observations (station_id, ts DESC);

-- Which stations count as neighbours
CREATE TABLE station_neighbors (
  station_id    TEXT,
  neighbor_id   TEXT,
  distance_km   NUMERIC,
  PRIMARY KEY (station_id, neighbor_id)
);

-- What the anomaly engine flagged
CREATE TABLE anomalies (
  ts            TIMESTAMPTZ NOT NULL,
  station_id    TEXT,
  kind          TEXT,                   -- 'neighbor_divergence', 'revision', ...
  delta_f       NUMERIC,
  replay        BOOLEAN DEFAULT FALSE,  -- true when raised in replay mode
  detail        JSONB
);

-- Daily copies of each market's rules text
CREATE TABLE rule_snapshots (
  ts            TIMESTAMPTZ NOT NULL,
  ticker        TEXT,
  venue         TEXT,
  text_hash     TEXT,
  rules_text    TEXT
);
CREATE INDEX ON rule_snapshots (ticker, ts DESC);
