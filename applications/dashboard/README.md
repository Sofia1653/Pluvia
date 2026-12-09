# Dashboard PLUVIA

Mostra, a cada 5 segundos, o nível da água medido pelo sensor ultrassônico e as fotos da ESP32-CAM
com a análise da IA (lixo / água acumulada / normal). Lê as medições do PostgreSQL e as fotos gravadas pelo `embarcado/coletor.py`.

O painel tem quatro abas (em `docker compose up` ele sobe em http://localhost:8501):

| Aba | O que mostra |
|---|---|
| 📍 Ponto monitorado | O painel original do sensor e das fotos, e abaixo dele a **integração com o pipeline de ML**: status integrado (sensor + foto + modelo), a foto classificada pela DAG, a tabela sensor × imagem × modelo e o mapa do bairro monitorado |
| 🗺️ Risco por bairro | Previsão de hoje (ou de outra data) dos 78 bairros em cores, mapa, tabela e histórico das previsões gravadas pela DAG |
| 📊 Modelo | As métricas e o painel de validação originais (modelo ativo da API) e, abaixo, o modelo usado nas previsões de hoje (cenário B), eventos por nível, PR-AUC por ano e importância das variáveis |
| 🩺 Sistema | Semáforo de PostgreSQL, broker, coletor/sensor, API, MLflow e Airflow; última mensagem recebida; alerta se o sensor parar; última execução e último sucesso de cada DAG |

## Instalar (uma vez)

Na raiz do repositório:

```
pip install -r applications/dashboard/requirements.txt
```

Para a análise das fotos com IA (opcional, cerca de 1 GB de download na primeira vez):

```
pip install -r applications/dashboard/requirements-ia.txt
```

Sem a IA, o dashboard funciona normalmente e mostra só o nível da água e as fotos.

## Rodar

São três janelas de terminal, todas na raiz do repositório:

1. Broker: `docker start mosquitto`
2. Inicie o PostgreSQL e configure `PLUVIA_DB_URL` nos terminais do coletor e do dashboard, conforme o README da raiz.
3. Coletor: `python embarcado/coletor.py`
4. Dashboard: `streamlit run applications/dashboard/app.py`

O navegador abre sozinho em `http://localhost:8501`.

O seletor de sensor e o intervalo de datas filtram o grafico de leituras. Os indicadores de nivel atual,
tempo desde a ultima leitura e maximo do dia usam o sensor selecionado, independentemente do periodo do
grafico. O dia segue o fuso America/Recife; o nivel maximo usa a menor distancia medida no dia e a altura
configurada na barra lateral. Apos 10 minutos sem leitura, o painel avisa e deixa o status como sem leitura recente.

Fotos usam o identificador do topico MQTT da camera, que pode ser diferente do `sensor_id` das leituras.
A placa atual usa `sensor01` nos dois lugares; leituras antigas gravadas como `PLUVIA_01` exigem
selecionar a camera `sensor01` manualmente. Quando os nomes coincidem, a camera e selecionada por padrao; caso contrario,
nenhuma e associada ate a escolha manual. A associacao vale para a sessao e deve ser confirmada para cada
sensor. Somente a ultima foto recente da camera associada pode contribuir para o status. Fotos antigas
podem ser exibidas, mas nao alteram o status. Configure os tres limites em ordem crescente.

## Como o status é calculado

- **Nível da água** = altura do sensor até o fundo seco − distância medida. A altura é ajustada na barra lateral.
- **Nível do sensor** (0 a 3) pela fração da altura ocupada pela água: Atenção ≥ 25%, Alerta ≥ 50%, Crítico ≥ 75%.
- **Nível da imagem**: lixo/obstrução = Atenção (1); água acumulada = Alerta (2).
- **Status do ponto** = o maior dos dois. Os níveis 0 a 3 são os mesmos do modelo de risco por bairro.

## Sobre a IA de imagem

Primeira versão: CLIP (`openai/clip-vit-base-patch32`) em modo zero-shot, que compara a foto com descrições
em texto e não precisa de treino. As descrições estão em `classificador.py`. A classe "fora de contexto" evita
alarmes falsos nos testes de bancada (rostos, mesa). Próximo passo (Semana 16): treinar um modelo próprio
com fotos do ponto real.

## Integração com o pipeline de ML

As partes abaixo foram acrescentadas ao painel original e leem o banco (`previsoes`, `fotos_sensor`, `sensores`), a API, o MLflow, o Airflow e o broker.

Variáveis de ambiente (no Compose já estão configuradas):

| Variável | Para quê | Padrão |
|---|---|---|
| `PLUVIA_DB_URL` | PostgreSQL (obrigatória) | — |
| `PLUVIA_API_URL` | API (risco, métricas, saúde) | `http://api:8000` no painel original; `http://localhost:8000` nos acréscimos |
| `PLUVIA_MLFLOW_URL` | MLflow (tabela por nível, figuras) | `http://localhost:5000` |
| `PLUVIA_AIRFLOW_URL`, `AIRFLOW_ADMIN_USER`, `AIRFLOW_ADMIN_PASSWORD` | Airflow (saúde e última execução das DAGs) | `http://localhost:8080` |
| `PLUVIA_BROKER`, `PLUVIA_BROKER_PORTA` | teste de conexão com o broker | `localhost`, `1883` |

O Airflow precisa aceitar login por senha na API REST (`AIRFLOW__API__AUTH_BACKENDS`, já no `docker-compose.yml`).

**Status integrado** (aba do ponto) = o maior entre o nível do sensor (limites da barra lateral), o da foto classificada pela DAG e o do modelo do bairro, usando `src/fusao.py`, a mesma função que a API usa:
- Foto: lixo = Atenção (1), água acumulada = Alerta (2); só vale com confiança de 60% ou mais e foto de até 15 min.
- Modelo: o do bairro do sensor, na previsão de hoje da DAG `pluvia_inferencia` (cenário escolhido na aba de risco).
- A API aplica a mesma regra (limites em % da altura de montagem, 25/50/75 por padrão em `PLUVIA_LIMITES_AGUA_PCT`; altura do sensor cadastrada em `sensores` ou `PLUVIA_ALTURA_CM`) e o mesmo vale para o alerta por e-mail do coletor. Só os limites ajustados na barra lateral são locais ao painel; os limites padrão são provisórios, a calibrar com o sensor instalado.

O **Status do ponto** original (sensor + análise local da imagem) continua como era.

Cenários simulados (`chuva_moderada`, `chuva_forte`, `chuva_extrema`) vêm sempre com um aviso. A chuva em tempo real vem do Open-Meteo, que subestima o INMET usado no treino (cerca de 22% no total diário e 64% no pico horário). A classificação das fotos no banco é feita pela DAG (a cada 15 min), então a foto mais nova pode aparecer "aguardando IA" por alguns minutos.
