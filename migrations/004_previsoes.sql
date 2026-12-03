-- Para bancos criados antes das colunas extras de previsoes (o schema.sql so roda em volume vazio). Idempotente.
ALTER TABLE previsoes ADD COLUMN IF NOT EXISTS cenario     text NOT NULL DEFAULT 'real';   -- real | chuva_moderada | chuva_forte (demonstracao)
ALTER TABLE previsoes ADD COLUMN IF NOT EXISTS modelo_nome text;                            -- nome no Model Registry (ex.: risco_alagamento_cenario_B)
ALTER TABLE previsoes ADD COLUMN IF NOT EXISTS run_id      text;                            -- execucao da DAG que gerou; retentativas atualizam em vez de duplicar
ALTER TABLE previsoes ADD COLUMN IF NOT EXISTS features    jsonb;                           -- entradas usadas (auditoria: por que o modelo previu isso)
CREATE UNIQUE INDEX IF NOT EXISTS previsoes_run_idx ON previsoes (run_id, unidade_id, rotulo, modelo_nome, cenario);
CREATE INDEX IF NOT EXISTS previsoes_alvo_idx ON previsoes (data_alvo, unidade_id, gerada_em DESC);
