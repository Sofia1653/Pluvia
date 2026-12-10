# Estrutura do repositório

- `esp32-esp8266/`: firmware da ESP32-CAM (PlatformIO) e exemplo de credenciais.
- `embarcado/`: coletor MQTT, simulador, testes e documentação embarcada.
- `applications/api/`: API FastAPI para leituras, risco e imagens.
- `frontend/`: painel web (HTML, CSS e JavaScript puros, sem build), servido pela API; rotas `/painel/*` em `applications/api/painel.py`.
- `applications/dashboard/`: versão antiga do painel em Streamlit, fora do Compose; a API ainda usa `classificador.py`.
- `schematics/`: esquemático das ligações.
- `docs/`: relatório técnico (CSBC), guia de montagem, arquiteturas (`arquitetura_integrada.png` e a só embarcada) e [`pipeline.md`](pipeline.md).
- `src/`: preparação, modelo e regras de alerta.
- `docker-compose.yml`: infraestrutura local e configuração por ambiente.
- `schema.sql` e `migrations/`: estrutura do banco.
- `dags/`, `data/`, `reports/`, `notebooks/`: orquestração, dados, evidências e experimentos.

## Configuração entre computadores

1. Copie `.env.example` para `.env`.
2. No Docker, use `PLUVIA_BROKER=mosquitto`.
3. Na ESP ou fora do Docker, use o IPv4 do computador que hospeda o broker; nunca `localhost` na placa.
4. A autenticação do broker fica fora desta etapa para preservar o fluxo MQTT validado nos testes da ESP; deve ser integrada depois em uma mudança isolada.
