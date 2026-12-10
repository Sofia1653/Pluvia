-- Indice para as consultas por sensor do front-end (serie, ultima leitura). Idempotente.
CREATE INDEX IF NOT EXISTS leituras_sensor_sensor_ts_idx ON leituras_sensor (sensor_id, ts_utc DESC);
