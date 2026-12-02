# Estrutura do repositório

- `embarcado/firmware/`: firmware da ESP32-CAM e exemplo de credenciais.
- `embarcado/`: coletor MQTT, simulador, testes e documentação embarcada.
- `api/`: API FastAPI para leituras, risco e imagens.
- `applications/dashboard/`: dashboard Streamlit integrado ao banco.
- `frontend/`: protótipo visual independente, sem dependência da ESP ou do broker.
- `src/`: preparação, modelo e regras de alerta.
- `docker-compose.yml`: infraestrutura local e configuração por ambiente.
- `schema.sql` e `migrations/`: estrutura do banco.
- `dags/`, `data/`, `reports/`, `notebooks/`: orquestração, dados, evidências e experimentos.

## Configuração entre computadores

1. Copie `.env.example` para `.env`.
2. No Docker, use `PLUVIA_BROKER=mosquitto`.
3. Na ESP ou fora do Docker, use o IPv4 do computador que hospeda o broker; nunca `localhost` na placa.
4. A autenticação do broker fica fora desta etapa para preservar o fluxo MQTT validado nos testes da ESP; deve ser integrada depois em uma mudança isolada.
