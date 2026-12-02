-- Para bancos criados antes da tabela sensor_dia (o schema.sql so roda em volume vazio). Idempotente.
CREATE TABLE IF NOT EXISTS sensor_dia (                          -- agregado diario do sensor (DAG pluvia_ingestao); dia local America/Recife
  sensor_id          text NOT NULL,
  dia                date NOT NULL,
  unidade_id         int REFERENCES unidades,
  n_leituras         int NOT NULL DEFAULT 0,
  nivel_max_cm       real,                           -- nivel_agua_cm: maximo, media e mediana do dia (a mediana filtra ruido do ultrassom)
  nivel_medio_cm     real,
  nivel_mediano_cm   real,
  n_fotos            int NOT NULL DEFAULT 0,
  n_fotos_classif    int NOT NULL DEFAULT 0,         -- fotos ja classificadas (denominador das fracoes)
  n_fotos_lixo       int NOT NULL DEFAULT 0,
  n_fotos_agua       int NOT NULL DEFAULT 0,
  atualizado_em      timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (sensor_id, dia)
);
