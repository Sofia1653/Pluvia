-- Para bancos criados antes da tabela dados_campo_dia (o schema.sql so roda em volume vazio). Idempotente.
CREATE TABLE IF NOT EXISTS dados_campo_dia (                     -- dados de campo por sensor e dia local (DAG pluvia_preparacao): chuva, mare, sensor, foto e modelo
  sensor_id                 text NOT NULL,
  dia                       date NOT NULL,
  unidade_id                int REFERENCES unidades,
  chuva_dia_mm              real,                  -- Open-Meteo (src/chuva.py); NULL se faltam horas validas
  chuva_max_1h_mm           real,
  chuva_d1_mm               real,
  chuva_ult3d_mm            real,
  chuva_ult7d_mm            real,
  chuva_ult15d_mm           real,
  chuva_ult30d_mm           real,
  mare_max_dia_m            real,                  -- mare harmonica (src/mare.py)
  mare_min_dia_m            real,
  mare_amp_dia_m            real,
  n_leituras                int NOT NULL DEFAULT 0,
  altura_cm                 real,                  -- altura de montagem usada para converter o nivel em %
  nivel_max_cm              real,                  -- do sensor_dia
  nivel_mediano_cm          real,
  nivel_sensor_max          smallint,              -- 0-3, pelo maximo do dia (src/fusao.py)
  n_fotos_classif           int NOT NULL DEFAULT 0,
  n_fotos_lixo              int NOT NULL DEFAULT 0,
  n_fotos_agua              int NOT NULL DEFAULT 0,
  nivel_foto_max            smallint,              -- 0-3, pela foto mais grave do dia (so conta confianca >= minima)
  prob_modelo_max           real,                  -- previsoes do dia (cenario real): maior probabilidade e maior nivel
  nivel_modelo_max          smallint,
  modelo_nome               text,
  modelo_subestimou         boolean,               -- sensor 2 niveis (ou mais) acima do modelo
  alarme_sem_confirmacao    boolean,               -- modelo em Alerta ou Critico e o sensor ficou em Normal
  foto_sensor_divergem      boolean,               -- foto e ultrassom 2 niveis (ou mais) distantes
  atualizado_em             timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (sensor_id, dia)
);
