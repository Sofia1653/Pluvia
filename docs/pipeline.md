# Pipeline do PLUVIA: do sensor ao risco por bairro

Este documento descreve como o lado embarcado (ESP32-CAM e ultrassom) e o lado de machine learning se juntam. O diagrama está em
[`arquitetura_integrada.png`](arquitetura_integrada.png) (o do fluxo só embarcado continua em [`arquitetura_pluvia.png`](arquitetura_pluvia.png)).

## A ideia em uma frase

O modelo estima a **propensão** a alagar de cada bairro (chuva, maré, histórico e características do bairro); o sensor mede o **nível da água
agora** em um ponto e a foto mostra esse ponto. O sistema junta as três fontes em um nível de alerta de 0 a 3 e usa o sensor e a foto
também para **conferir o modelo** (validação cruzada). O sensor não entra como variável do modelo: não há histórico de leituras para treinar.

## Passo a passo dos dados

1. **ESP32-CAM** lê o ultrassom a cada 2 s e fotografa a cada 10 s; publica no MQTT (`pluvia/sensor01/leituras` e `/camera`).
2. **Coletor** (`embarcado/coletor.py`) valida e grava a leitura em `leituras_sensor` (com o bairro e `nivel_agua_cm`) e a foto em disco e em
   `fotos_sensor`. Se o nível passa do limite, manda e-mail (`embarcado/alerta_email.py`).
3. **`pluvia_ingestao`** (a cada 15 min) classifica as fotos novas pela API (`POST /imagem`, CLIP) e agrega o sensor por dia em `sensor_dia`.
4. **`pluvia_clima`** (de hora em hora) busca a chuva no Open-Meteo e calcula a maré harmônica (`src/mare.py`).
5. **`pluvia_inferencia`** (de hora em hora) monta as variáveis de hoje para os 78 bairros (`src/features_hoje.py`), chama `POST /previsao/lote`
   da API (que carrega o modelo do MLflow) e grava em `previsoes`.
6. **`pluvia_preparacao`** (de hora em hora) junta, por sensor e dia, chuva, maré, nível do sensor, fotos e a previsão em `dados_campo_dia`
   e marca as divergências (validação cruzada).
7. **API** `POST /risco` devolve o nível do modelo, do sensor, da foto e o **final** (o maior), dizendo qual fonte o determinou.
   Com `cenario_modelo` (`A` ou `B`) usa só a previsão desse modelo; sem ele, a mais recente de qualquer modelo.
8. **Painel web** (`frontend/`, HTML/CSS/JS servido pela API) mostra tudo e o estado de cada serviço.

## Tabelas do banco (`schema.sql`; bancos antigos usam `migrations/`)

| Tabela | O que guarda | Quem grava |
|---|---|---|
| `leituras_sensor` | distância, nível da água e bairro de cada leitura | coletor |
| `fotos_sensor` | caminho da foto e, depois, a classe e a confiança | coletor; a ingestão classifica |
| `sensores` | id do sensor, id do tópico, bairro e altura de montagem | cadastro (`importar_dataset.py`) |
| `sensor_dia` | máximo, média e mediana do nível e contagem de fotos por dia | `pluvia_ingestao` |
| `observacoes_chuva`, `mare_prevista` | chuva horária (Open-Meteo) e maré horária | `pluvia_clima` |
| `previsoes` | probabilidade e nível por bairro, com cenário, modelo, versão e as variáveis usadas | `pluvia_inferencia` |
| `dados_campo_dia` | tabela pronta para treino e validação com dados de campo, com as marcas de divergência | `pluvia_preparacao` |
| `dataset_historico`, `unidades` | os 227 mil dias-bairro de 2014 a 2021 e os 78 bairros | `importar_dataset.py` |

`dados_campo_dia` é o ponto de partida para um futuro retreino com dados de campo: `campo.carregar_dados_campo(conn)` devolve a tabela como
`DataFrame` para notebooks, scripts de treino e para registrar no MLflow.

## Como o nível é decidido

- **Sensor:** fração da altura de montagem ocupada pela água (`nivel_agua_cm / altura`): 25%, 50% e 75% = Atenção, Alerta e Crítico. É a mesma
  regra do painel e do alerta por e-mail (`PLUVIA_LIMITES_AGUA_PCT`). A altura vem de `sensores.altura_montagem_cm` ou de `PLUVIA_ALTURA_CM`.
  Leitura com mais de 10 minutos não conta (sensor offline).
- **Foto:** água acumulada = Alerta, lixo = Atenção, normal e fora de contexto = 0. Só vale com confiança de 60% ou mais e foto de até 15 minutos
  (o classificador tem 4 classes, então o acaso é 25%).
- **Modelo:** nível 0 a 3 pelos cortes de probabilidade guardados na ficha do modelo.
- **Final:** o maior dos três (`src/fusao.py`, usado pela API e pelo dashboard). Sensor e foto nunca reduzem o nível do modelo.

Os limites são provisórios: calibrar com o sensor instalado (por exemplo com um balde ou tanque).

## Modelos A e B

| | Cenário A | Cenário B |
|---|---|---|
| Usa a chuva do dia e o pico horário | sim | não (só acumulados de 1 a 30 dias) |
| PR-AUC na validação (leave-one-year-out) | 0,057 | 0,020 |
| Quando usar | se a chuva do dia é conhecida | previsão de hoje (a DAG usa este) |

A DAG usa o B porque a chuva de hoje ainda não aconteceu por inteiro e, além disso, o Open-Meteo subestima o pico horário do INMET que treinou o modelo.

## Validação cruzada (`src/validacao.py`)

Para cada sensor e dia, compara o maior nível de cada fonte e marca:
- **modelo subestimou:** o sensor ficou 2 níveis (ou mais) acima do modelo;
- **alarme sem confirmação:** o modelo previu Alerta ou Crítico e o sensor ficou em Normal;
- **foto e ultrassom divergem:** a distância entre eles é de 2 níveis ou mais (um deles pode estar errado: sensor obstruído, câmera suja).

Cada marca é uma pista, não um veredito: o sensor cobre um ponto e o modelo, o bairro inteiro. Se faltar uma das fontes, a marca fica vazia
(nunca "falsa"). O dashboard lista os dias e explica cada divergência. É a resposta para "e se o sensor falhar?" e para "como o sensor ajuda o modelo?".

## Cenários simulados

Não vai chover na apresentação, então `pluvia_inferencia` aceita um parâmetro de cenário (`real`, `chuva_moderada`, `chuva_forte`, `chuva_extrema`)
que **substitui a chuva dos últimos dias**. O cenário fica gravado em `previsoes.cenario` e o dashboard avisa quando não é `real`. O
`chuva_extrema` fica dentro do máximo observado no treino (ontem 100 mm, 7 dias cerca de 270 mm, pico de 44 mm/h). Para disparar:

```bash
docker compose exec airflow-scheduler airflow dags trigger pluvia_inferencia --conf '{"cenario": "chuva_extrema", "modelo": "B"}'
```

## Alertas

- **Nível da água:** e-mail do coletor quando o nível chega a Alerta, com confirmação em leituras seguidas e aviso de normalização.
- **Falha de DAG:** `src/alertas_dag.py` registra no log e manda e-mail quando uma tarefa falha depois de todas as retentativas, no máximo um e-mail por DAG
  por hora. Usa as mesmas variáveis `ALERTA_EMAIL_*` do coletor; sem elas, só o log.

## Primeira subida e variáveis

`docker compose up -d` faz sozinho: sobe os serviços, **restaura o retrato do MLflow** (`data/mlflow_snapshot.tar.gz`: experimentos, runs, métricas e os dois
modelos registrados, gerados pelos notebooks 01 e 02 com semente fixa), **importa o dataset** e cadastra os bairros se `csv/dataset_ml_bairro_dia_completo.csv`
existir, e **ativa as DAGs** do pipeline. O que continua manual:

1. colocar o CSV do dataset (47 MB, fora do Git) em `csv/` antes de subir, ou depois e rodar `docker compose run --rm dados-init`;
2. configurar o e-mail de alerta no `.env` (opcional).

| Variável | Para quê | Padrão |
|---|---|---|
| `PLUVIA_ALTURA_CM` | altura de montagem do ultrassom, em cm | 30 |
| `PLUVIA_LIMITES_AGUA_PCT` | limites do nível do sensor, em % da altura | 25,50,75 |
| `PLUVIA_BAIRRO_SENSOR` | bairro monitorado pelos sensores (nome do dataset) | Afogados |
| `PLUVIA_ATIVAR_DAGS` | `0` impede o Compose de ativar as DAGs | 1 |
| `ALERTA_EMAIL_USUARIO`, `_SENHA`, `_DESTINO` | e-mail de alerta (nível e falha de DAG) | vazio (desligado) |
| `POSTGRES_PORTA` | porta do Postgres no seu computador | 5432 |
| `MLFLOW_PORTA` | porta do MLflow no seu computador (no macOS o AirPlay ocupa a 5000) | 5000 |

Para regenerar o retrato depois de rodar os notebooks de novo: `sh data/gerar_retrato_mlflow.sh`. Para refazer tudo do zero: `docker compose down -v`.

## Limitações conhecidas

- A chuva em tempo real vem do Open-Meteo, que **subestima o INMET** do treino: em 2018 e 2019, cerca de 22% no total diário e 64% no pico horário, e só
  3 dos 21 dias acima de 30 mm aparecem acima de 30 mm. O INMET A301 não tem dados desde 2022.
- O histórico de alagamentos (Defesa Civil) acaba em 2021: para hoje ele entra **neutro** (nenhum alagamento nos últimos 365 dias).
- O modelo tem pouco poder (PR-AUC 0,057 no cenário A contra 0,0007 do acaso): erra casos, e os níveis altos são raros por construção.
- O dataset histórico não tem nível medido; validar o risco previsto contra o sensor é o trabalho futuro que `dados_campo_dia` prepara.
- O retreino automático (treinar, registrar e promover se a métrica melhorar) não foi implementado: a imagem do Airflow não tem scikit-learn nem MLflow.
- Os limites do sensor são provisórios e o teste com o ESP32 real, com água de verdade, ainda precisa ser feito.
