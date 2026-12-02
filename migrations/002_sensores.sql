-- Para bancos criados antes da tabela sensores (o schema.sql so roda em volume vazio).
-- Execute uma vez: psql "$PLUVIA_DB_URL" -f migrations/002_sensores.sql   (e idempotente)
CREATE TABLE IF NOT EXISTS sensores (
  sensor_id          text PRIMARY KEY,
  alias_topico       text UNIQUE,
  unidade_id         int REFERENCES unidades,
  altura_montagem_cm real CHECK (altura_montagem_cm > 0),
  descricao          text
);
INSERT INTO sensores (sensor_id, alias_topico, descricao) VALUES
  ('PLUVIA_01',   'sensor01',    'ESP32-CAM do ponto de demonstracao (firmware: topico sensor01, JSON PLUVIA_01)'),
  ('simulador01', 'simulador01', 'Simulador MQTT (embarcado/simulador.py, padrao)'),
  ('demo',        'demo',        'Simulador MQTT usado nos exemplos do README')
ON CONFLICT DO NOTHING;
ALTER TABLE fotos_sensor ADD COLUMN IF NOT EXISTS classe text;
ALTER TABLE fotos_sensor ADD COLUMN IF NOT EXISTS confianca real CHECK (confianca BETWEEN 0 AND 1);
CREATE INDEX IF NOT EXISTS fotos_sensor_ts_idx ON fotos_sensor (sensor_id, ts_utc DESC);
