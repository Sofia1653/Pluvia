# Dashboard PLUVIA

Painel Streamlit que se atualiza a cada 5 segundos, em quatro abas. Em `docker compose up` ele sobe em http://localhost:8501.

| Aba | O que mostra | De onde vem |
|---|---|---|
| 📍 Ponto monitorado | Nível da água, série temporal, status do ponto, KPIs, última foto com a classificação, relação sensor × imagem × modelo, mapa do ponto | banco (leituras, fotos, `fotos_sensor.classe`) e `POST /risco` da API |
| 🗺️ Risco por bairro | Previsão de hoje (ou outra data) dos 78 bairros em cores, mapa, tabela, histórico das previsões gravadas pela DAG, bairros em alerta | banco (`previsoes`) |
| 📊 Modelo | Versão em produção, PR-AUC, ROC-AUC, recall/precisão/F1 no top 1%, tabela de eventos por nível (matriz de confusão), PR-AUC por ano, importância das variáveis | `GET /metricas` da API e artefatos do MLflow |
| 🩺 Sistema | Semáforo de PostgreSQL, broker, coletor e sensor, API, MLflow e Airflow; "última mensagem recebida há X"; alerta se o sensor parar; última execução e último sucesso de cada DAG | banco, API, MLflow, Airflow e broker |

Nada vem de arquivo local, exceto o próprio JPEG das fotos (volume do coletor, `data/`). Se a API, o MLflow ou o Airflow
estiverem fora, a tela mostra um aviso e segue funcionando; se o banco estiver fora, mostra o erro e mantém a aba Sistema.

## Rodar fora do Docker

```
pip install -r applications/dashboard/requirements.txt
streamlit run applications/dashboard/app.py
```

Variáveis de ambiente (no Compose já estão configuradas):

| Variável | Para quê | Padrão |
|---|---|---|
| `PLUVIA_DB_URL` | PostgreSQL (obrigatória) | — |
| `PLUVIA_API_URL` | API (risco, métricas, saúde) | `http://localhost:8000` |
| `PLUVIA_MLFLOW_URL` | MLflow (tabela por nível, figuras) | `http://localhost:5000` |
| `PLUVIA_AIRFLOW_URL`, `AIRFLOW_ADMIN_USER`, `AIRFLOW_ADMIN_PASSWORD` | Airflow (saúde e última execução das DAGs) | `http://localhost:8080` |
| `PLUVIA_BROKER`, `PLUVIA_BROKER_PORTA` | teste de conexão com o broker | `localhost`, `1883` |

O Airflow precisa aceitar login por senha na API REST (`AIRFLOW__API__AUTH_BACKENDS`, já no `docker-compose.yml`).

## Como o status do ponto é calculado

- **Nível da água** = altura do sensor até o fundo seco − distância medida. A altura é ajustada na barra lateral.
- **Nível do sensor** (0 a 3) pela fração da altura ocupada pela água: Atenção ≥ 25%, Alerta ≥ 50%, Crítico ≥ 75% (ajustáveis).
- **Nível da foto**: lixo = Atenção (1), água acumulada = Alerta (2). Só vale se a classificação tiver confiança de 60% ou mais e a foto tiver até 15 min.
- **Nível do modelo**: o do bairro do sensor, na previsão de hoje da DAG `pluvia_inferencia` (cenário escolhido na aba de risco).
- **Status do ponto** = o maior dos três (`src/fusao.py`, a mesma função que a API usa). Com mais de 10 minutos sem leitura, o painel avisa e mostra "Sem leitura recente".

A API calcula o próprio nível final com limiares em centímetros definidos no servidor (`PLUVIA_LIMIARES_AGUA_CM`, padrão 5, 15 e 30 cm).
Os dois conjuntos de limites ainda são independentes e provisórios: calibrar com o sensor instalado. A tela mostra o nível final da API como legenda da tabela de relação.

## Cenários simulados e limitações

- Previsões com cenário diferente de `real` (`chuva_moderada`, `chuva_forte`, `chuva_extrema`) são da demonstração e vêm com um aviso: a chuva foi substituída.
- A chuva em tempo real vem do Open-Meteo, que subestima o INMET usado no treino (cerca de 22% no total diário e 64% no pico horário).
- A tabela por nível (matriz de confusão) só existe no MLflow para o cenário A; para o B a aba informa que não há.
- A classificação das fotos é feita pela DAG (a cada 15 min), então a foto mais nova pode aparecer "aguardando IA" por alguns minutos.
- O CLIP (`classificador.py`) agora roda só na API; o dashboard não precisa mais de `torch`.
