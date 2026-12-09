-- O firmware agora publica sensor01 tambem no JSON (antes era PLUVIA_01). sensor01 passa a ser um sensor cadastrado com id
-- proprio e herda o bairro e a altura do PLUVIA_01, que fica como id legado do historico. Idempotente.
UPDATE sensores SET alias_topico = NULL, descricao = 'Id antigo do firmware (leituras ate 03/12): mantido para o historico'
 WHERE sensor_id = 'PLUVIA_01' AND alias_topico = 'sensor01';
INSERT INTO sensores (sensor_id, alias_topico, unidade_id, altura_montagem_cm, descricao)
  SELECT 'sensor01', 'sensor01', unidade_id, altura_montagem_cm, 'ESP32-CAM do ponto de demonstracao (firmware: topico e JSON sensor01)'
  FROM sensores WHERE sensor_id = 'PLUVIA_01'
ON CONFLICT DO NOTHING;
INSERT INTO sensores (sensor_id, alias_topico, descricao)
  VALUES ('sensor01', 'sensor01', 'ESP32-CAM do ponto de demonstracao (firmware: topico e JSON sensor01)')
ON CONFLICT DO NOTHING;
