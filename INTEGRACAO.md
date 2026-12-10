# Integração dos embarcados

> O pipeline completo (sensor, Airflow, modelo, API e dashboard) está descrito em [`docs/pipeline.md`](docs/pipeline.md). Este documento detalha o contrato do lado embarcado.

O ESP32-CAM lê o ultrassom e envia dados ao Mosquitto. O coletor assina os tópicos, valida as mensagens e grava as leituras no PostgreSQL; os JPEGs são salvos no volume compartilhado com o dashboard e registrados em `fotos_sensor`. Cada leitura recebe o bairro (`unidade_id`) e o `nivel_agua_cm` a partir da tabela `sensores`. A API e o ML ainda têm fluxo próprio: o sensor não é feature do modelo histórico, e `src/alerta.py` ainda espera um CSV que o coletor atual não produz. A integração automática (DAG do Airflow e fusão na API) é a próxima etapa.

## Execução com Docker

1. Copie `.env.example` para `.env` e altere as senhas. Em PowerShell: `Copy-Item .env.example .env`.
2. Execute `docker compose up -d --build` na raiz. Acompanhe com `docker compose logs -f mosquitto postgres coletor`.
3. Abra o painel em http://localhost:8000 e a API em http://localhost:8000/docs. A placa deve usar o IP do computador na rede como broker, não `localhost`.
4. Sem placa: `docker compose --profile simulador up -d --build simulador`. O simulador publica distância fixa de 20 cm por padrão. Veja opções com `docker compose run --rm simulador --help`; para foto, use o simulador local conforme `embarcado/README.md`.

O `schema.sql` completo é executado automaticamente apenas na criação de um volume PostgreSQL vazio. Em um banco existente criado pelo esquema completo anterior de integration, aplique `migrations/001_leituras_sensor.sql` com psql. Um banco criado apenas com o esquema reduzido desta branch precisa de migração adicional para as tabelas e views da API/ML. Preserve os dados antes de recriar o volume.

## Contrato MQTT

- `pluvia/<id>/leituras`: JSON UTF-8, por exemplo `{"sensor_id":"sensor01","distancia_cm":12.5}`. Distância numérica finita entre 2 e 400 cm. O timestamp é atribuído pelo PostgreSQL na recepção; não é o horário medido pela placa.
- `pluvia/<id>/camera`: bytes JPEG, até 2 MiB; o identificador do tópico deve conter apenas letras ASCII, números, `_` ou `-`. O coletor verifica marcadores JPEG, sem decodificar a imagem.
- O firmware publica `sensor01` no tópico (`pluvia/sensor01/...`) e no JSON, então o dashboard associa a câmera ao sensor automaticamente. Leituras antigas gravadas como `PLUVIA_01` continuam no histórico com esse nome. A tabela `sensores` liga cada id ao bairro (`unidade_id`) e à altura de montagem; o `alias_topico` serve para um id de tópico diferente do `sensor_id`, quando houver, e o coletor grava o `sensor_id` cadastrado. Sensor não cadastrado continua sendo gravado, com o id recebido, sem bairro.
- `nivel_agua_cm` = altura de montagem − distância, com mínimo 0. A altura vem de `sensores.altura_montagem_cm` ou, se vazia, de `PLUVIA_ALTURA_CM`; sem nenhuma das duas fica NULL. `fotos_sensor.caminho` é relativo a `data/` (ex.: `imagens/sensor01/<data>.jpg`).
- O broker local é anônimo e sem TLS; use apenas em rede controlada.

A conexão MQTT é refeita pelo cliente e as assinaturas são solicitadas novamente em `on_connect`. As mensagens são recebidas em QoS 0; uma interrupção pode causar perda. O coletor registra a falha de banco e segue operando, mas descarta a leitura que falhou. Se o banco falhar ao registrar uma foto, o arquivo é mantido em disco, mas fica sem linha em `fotos_sensor`. O estudo para recuperação está em `embarcado/ROBUSTEZ.md`.

## CSV para o modelo via MQTT

`embarcado/csv_mqtt_modelo.py` manda um recorte de `csv/dataset_ml_bairro_dia_completo.csv` ao modelo pelo broker e compara a previsão com o que aconteceu (`alagou_estrito`). São dois processos:

- **ponte** (serviço `ponte-modelo`, perfil `modelo-mqtt`): assina `pluvia/modelo/entrada`, chama `POST /previsao/lote` da API e publica em `pluvia/modelo/saida`. Suba com `docker compose --profile modelo-mqtt up -d --build ponte-modelo`, ou rode local com `python embarcado/csv_mqtt_modelo.py ponte --api http://127.0.0.1:8000`.
- **enviar**: lê o CSV, filtra e publica em lotes de até 500 linhas; espera as respostas e imprime bairro, data, probabilidade, nível e se alagou. Ex.: `python embarcado/csv_mqtt_modelo.py enviar --bairro Afogados --de 2019-06-01 --ate 2019-06-30` ou `... enviar --so-alagou --quantidade 50`.

Entrada: `{"lote_id", "cenario_modelo": "A"|"B", "linhas": [...]}`; saída: `{"lote_id", "modelo", "versao", "resultados": [{"bairro", "data", "probabilidade", "nivel_risco"}]}` ou `{"lote_id", "erro"}`. As colunas `alagou_*` nunca saem do lado de quem envia. A ponte usa um id fixo com sessão persistente (`PLUVIA_ID_PONTE`, padrão `pluvia-ponte-modelo`): o broker guarda os lotes que chegam enquanto ela reinicia. Rode uma ponte só, porque duas com o mesmo id derrubam uma à outra. O padrão é o cenário A, porque o CSV histórico tem a chuva do dia; os dias do CSV estão no treino do modelo, então o resultado demonstra a comunicação, não mede desempenho.

O painel web (http://localhost:8000, servido pela API) lê leituras, fotos e previsões do banco, e o risco, as métricas e a saúde da API. A classe de cada foto vem de `fotos_sensor` (a DAG `pluvia_ingestao` a classifica), não de arquivo local. A previsão por bairro continua sem usar o sensor; o sensor e a foto entram na fusão do nível final. Os limites de alerta (do painel, em % da altura, e da API, em cm) precisam de calibração real e ainda são independentes; ver `applications/dashboard/README.md`.
