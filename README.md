# PLUVIA — monitoramento de alagamentos com ESP32-CAM (Grupo 2)

Projeto da disciplina **Sistemas Embarcados** (CESAR School), professores Bella Nunes, Jymmy Barreto, Erick Simões e Diego Bezerra.
Tema: **Ciências, vida e ambiente**.

**Integrantes**

| Nome | GitHub |
|---|---|
| Beatriz Victória Costa Pinto | [@biacosta7](https://github.com/biacosta7) |
| Gabrielle Mastellari Velozo | [@gabsvelozo](https://github.com/gabsvelozo) |
| Júlio César Aragão Vilas Bôas | [@JulioVilasBoas](https://github.com/JulioVilasBoas) |
| Maria Cláudia Rodrigues Corrêa de Oliveira Andrade | [@Maria-ClaudiaA](https://github.com/Maria-ClaudiaA) |
| Maria Fernanda Oliveira de Moura Duarte | [@nananmoura](https://github.com/nananmoura) |
| Nina Henrique França Fernandes Bento de Sá | [@ninahffbs](https://github.com/ninahffbs) |
| Sofia Gomes Tenório | [@Sofia1653](https://github.com/Sofia1653) |

**Google Sites do projeto:** [sites.google.com/cesar.school/pluvia](https://sites.google.com/cesar.school/pluvia)

O PLUVIA monitora pontos críticos de alagamento no Recife. Uma ESP32-CAM com sensor ultrassônico HC-SR04
mede a distância até a superfície da água e fotografa o ponto. Os dados vão por Wi-Fi e MQTT até um broker
Mosquitto. Um coletor Python valida e grava as leituras no PostgreSQL e as fotos em disco e manda um alerta por
e-mail quando o nível da água sobe, e um painel web (HTML, CSS e JavaScript, servido pela API) mostra o nível em tempo real. O modelo de risco por bairro (chuva, maré e histórico) fica
em [pluvia-ml](https://github.com/ninahffbs/pluvia-ml). Neste repositório, o pipeline de ML (DAGs do Airflow, MLflow e API) calcula o risco de hoje por bairro e o combina com o sensor e a foto no `/risco` (`src/fusao.py`).

- **Relatório técnico (CSBC):** [`docs/Projeto_Embarcados_Grupo2.pdf`](docs/Projeto_Embarcados_Grupo2.pdf)
- **Esquemático:** [`schematics/esquematico_pluvia.png`](schematics/esquematico_pluvia.png)
- **Guia de montagem e problemas comuns:** [`docs/guia_montagem.md`](docs/guia_montagem.md)
- **Evidências do teste de bancada:** [`docs/evidencias/`](docs/evidencias/) (monitor serial, MQTT, banco, foto, dashboard e alerta por e-mail)

![Arquitetura integrada](docs/arquitetura_integrada.png)

O diagrama acima mostra o sistema completo (sensor, coleta, dados, Airflow, modelo, API e dashboard). O fluxo só do lado embarcado, usado no relatório de embarcados, está em [`docs/arquitetura_pluvia.png`](docs/arquitetura_pluvia.png). O pipeline de ML está descrito em [`docs/pipeline.md`](docs/pipeline.md).

## Estrutura do repositório

```
├── README.md
├── docs/                  # Relatório em PDF (CSBC), guia de montagem, arquitetura
├── applications/
│   ├── api/               # API FastAPI (leituras, risco com fusão, previsão em lote, métricas e imagens)
│   └── dashboard/         # versão antiga em Streamlit (fora do Compose; só o classificador é usado pela API)
├── frontend/              # painel web em HTML, CSS e JS puros (ponto monitorado, risco por bairro, modelo e sistema)
├── esp32-esp8266/         # Firmware da ESP32-CAM (PlatformIO, tarefas FreeRTOS)
├── schematics/            # Esquemático das ligações (PNG e SVG)
├── embarcado/             # Coletor MQTT, simulador da placa, testes e Mosquitto
├── src/                   # Preparação de dados, modelo, fusão, maré, chuva e variáveis de hoje
├── dags/                  # DAGs do Airflow (ingestão, clima, inferência)
├── notebooks/, reports/   # Experimentos de ML e prints do MLflow
├── schema.sql, migrations/# Estrutura do banco PostgreSQL
└── docker-compose.yml     # Mosquitto, PostgreSQL, coletor, API (que serve o painel), MLflow, Airflow
```

Mais detalhes em [`docs/estrutura.md`](docs/estrutura.md) e [`INTEGRACAO.md`](INTEGRACAO.md).

## Requisitos

**Hardware**

| Componente | Função | Ligação |
|---|---|---|
| ESP32-CAM AI Thinker (OV2640) | Processamento, Wi-Fi, MQTT e câmera | Alimentação estável de 5 V |
| HC-SR04 | Distância até a água | TRIG → GPIO14, ECHO → GPIO15 (via resistor), VCC 5 V, GND comum |
| Conversor USB-serial FTDI | Gravação e monitor serial | RX/TX cruzados, GND comum, jumper em 5 V |
| Protoboard, jumpers, resistores | Montagem | — |

GPIO14 e GPIO15 são compartilhados com o microSD: opere **sem cartão** inserido.

**Software**

- VSCode + PlatformIO (firmware)
- Docker e Docker Compose (Mosquitto, PostgreSQL e demais serviços)
- Python 3.11+

## Como rodar

### 1. Firmware

1. Copie `esp32-esp8266/include/secrets.example.h` para `secrets.h` na mesma pasta e preencha a rede Wi-Fi
   (2,4 GHz) e o IPv4 do computador que hospeda o broker (nunca `localhost`).
2. Dentro de `esp32-esp8266/`, grave com `pio run -e esp32cam -t upload` e acompanhe com
   `pio device monitor` (9600 baud). O ambiente `teste-camera` grava um teste isolado da câmera e do
   ultrassom, sem MQTT. O passo a passo com fotos está em `docs/guia_montagem.md`.

### 2. Infraestrutura (Docker)

```bash
cp .env.example .env              # troque as senhas
docker compose up -d mosquitto postgres coletor api
```

O painel web fica em http://localhost:8000 (também em http://localhost:8501). No Windows, libere a porta 1883 no firewall (comando no guia).
Para subir tudo, inclusive API (porta 8000), MLflow (5000) e Airflow (8080): `docker compose up -d`.

### 3. Pipeline de ML (previsão de risco por bairro)

O `docker compose up -d` já restaura o retrato do MLflow (os dois modelos registrados e as métricas, em `data/mlflow_snapshot.tar.gz`), importa o dataset
e ativa as DAGs. O único passo manual é colocar o arquivo `dataset_ml_bairro_dia_completo.csv` (47 MB, fora do Git) em `csv/`: antes de subir, ou
depois, rodando `docker compose run --rm dados-init` (sem o arquivo, o serviço avisa e termina sem erro).

1. **Previsões:** a `pluvia_inferencia` roda de hora em hora. Para a demonstração, dispare-a com um cenário simulado:
   `docker compose exec airflow-scheduler airflow dags trigger pluvia_inferencia --conf '{"cenario": "chuva_extrema", "modelo": "B"}'` (cenários simulados ficam sempre rotulados).
2. **API:** `/docs` em http://localhost:8000. `POST /risco` devolve o nível do modelo, do sensor, da foto e o final.
3. **Treinar de novo (opcional, ~40 min):** rode os notebooks `01_eda_preparacao` e `02_modelagem_mlflow` com `MLFLOW_TRACKING_URI=http://localhost:5000` e, depois,
   `sh data/gerar_retrato_mlflow.sh` para atualizar o retrato.

O funcionamento completo (tabelas, DAGs, regras de nível, validação cruzada, alertas e limitações) está em [`docs/pipeline.md`](docs/pipeline.md).

### 4. Sem Docker (opcional)

```bash
pip install -r requirements.txt
export PLUVIA_DB_URL=postgresql://pluvia:SENHA@localhost:5432/pluvia
python embarcado/coletor.py                         # PLUVIA_BROKER define o IP do broker
# o painel é servido pela API: uvicorn api.main:app (dentro de applications/), em http://localhost:8000
```

### 5. Simulador (plano B sem hardware)

```bash
python embarcado/simulador.py --broker 127.0.0.1 --sensor simulador01 --variar
```

Publica uma leitura a cada 2 s até Ctrl+C. Opções: `--quantidade`, `--intervalo`, `--distancia`,
`--foto caminho.jpg`, `--minimo/--maximo/--periodo` (com `--variar`). Também roda como serviço:
`docker compose --profile simulador up -d simulador`.

## Alerta por e-mail

O coletor envia um e-mail quando o nível da água chega à faixa **Alerta** (50% da altura de montagem) em duas leituras
seguidas, outro se subir para **Crítico** e um aviso quando o nível fica abaixo do limite por 5 leituras
seguidas (10 s). Enquanto continuar alto, repete
a cada 10 minutos. Para ligar com Gmail:

1. Ative a verificação em 2 etapas da conta Google e gere uma senha de app em
   https://myaccount.google.com/apppasswords.
2. No `.env`, preencha `ALERTA_EMAIL_USUARIO`, `ALERTA_EMAIL_SENHA` (a senha de app) e `ALERTA_EMAIL_DESTINO`
   (um ou mais e-mails separados por vírgula). Os demais ajustes estão comentados no `.env.example`.
3. Recrie o coletor: `docker compose up -d --build coletor`. O log mostra `Alerta por e-mail: ligado para ...`.

Para testar sem molhar o sensor, aproxime a mão a menos de 15 cm do ultrassom por alguns segundos (com a altura
padrão de 30 cm) ou rode o simulador com `--distancia 5`.

## Tópicos MQTT

| Tópico | Publica | Assina | Conteúdo |
|---|---|---|---|
| `pluvia/sensor01/leituras` | ESP32-CAM | coletor | JSON `{"sensor_id":"sensor01","distancia_cm":12.34}` a cada 2 s |
| `pluvia/sensor01/camera` | ESP32-CAM | coletor | JPEG 320×240 (≈3–5 KB) a cada 10 s |

O nível da água é `nivel_agua_cm = PLUVIA_ALTURA_CM - distancia_cm`.

## Testes

```bash
python -m unittest embarcado.test_coletor embarcado.test_alerta_email embarcado.test_simulador -v
python -m unittest discover -s tests -v       # alerta, modelo, ingestão, clima, inferência, fusão, painel
python -m pytest applications/api/test_api.py -q   # API (precisa do Compose no ar: banco, MLflow e modelo)
```

O teste de integração `embarcado/test_integracao_mqtt.py` usa broker e PostgreSQL reais e só roda com
`PLUVIA_TEST_DB_URL` (e opcionalmente `PLUVIA_TEST_BROKER`) definidas; detalhes em `embarcado/ROBUSTEZ.md`.

## Limitações conhecidas

- Comunicação em IPv4; IPv6 não foi implementado.
- Broker sem autenticação e sem TLS (uso apenas em rede controlada).
- Timestamp atribuído na recepção, não pela placa (sem NTP).
- Limiares de nível provisórios, a calibrar no local de instalação.

## Integrantes

Beatriz Victória Costa Pinto · Gabrielle Mastellari Velozo · Júlio César Aragão Vilas Bôas ·
Maria Cláudia Rodrigues Corrêa de Oliveira Andrade · Maria Fernanda Oliveira de Moura Duarte ·
Nina Henrique França Fernandes Bento de Sá · Sofia Gomes Tenório
