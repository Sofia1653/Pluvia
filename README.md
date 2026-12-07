# PLUVIA — sistema embarcado (Grupo 2)

O PLUVIA estima o risco de alagamento em pontos críticos do Recife cruzando chuva, maré e histórico de
ocorrências com um modelo de Machine Learning. Este repositório tem a parte embarcada: uma ESP32-CAM com
sensor ultrassônico e câmera que mede o nível da água e fotografa o ponto, enviando tudo por MQTT, mais o
coletor e o dashboard. O modelo de risco por bairro fica em [pluvia-ml](https://github.com/ninahffbs/pluvia-ml).

![Arquitetura](docs/arquitetura_pluvia.png)

## Estrutura

O mapa completo de pastas está em [`docs/estrutura.md`](docs/estrutura.md). O protótipo visual independente fica em `frontend/`; o dashboard operacional continua em `applications/dashboard/`.

| Caminho | Conteúdo |
|---|---|
| `embarcado/firmware/` | Firmware da ESP32-CAM (sensor + câmera + MQTT) |
| `src/teste_camera.cpp` | Teste isolado da câmera (foto no navegador, sem MQTT) |
| `embarcado/firmware/include/secrets.example.h` | Modelo de configuração de rede do firmware |
| `embarcado/coletor.py` | Assina o broker e salva leituras no PostgreSQL e fotos em `data/imagens/` |
| `embarcado/simulador.py` | Simula a ESP32 publicando leituras e, opcionalmente, uma foto via MQTT |
| `frontend/` | Protótipo visual independente, sem broker ou hardware |
| `applications/dashboard/` | Dashboard Streamlit: sensor e fotos, risco por bairro, métricas do modelo e saúde do sistema |
| `schematics/` | Esquemático das ligações |
| `docs/` | Guia de montagem, gravação e solução de problemas; diagrama da arquitetura |
| `embarcado/test_coletor.py`, `tests/` | Testes do coletor, do modelo, do alerta e do dashboard |

## Como rodar

1. Crie `embarcado/firmware/include/secrets.h` a partir do exemplo, com a rede Wi-Fi (2,4 GHz) e o IP do computador do broker.
2. Grave o firmware com o PlatformIO (ambiente `esp32cam`; veja o passo a passo em `docs/guia_montagem.md`).
3. Broker: `docker run -d --name mosquitto -p 1883:1883 eclipse-mosquitto mosquitto -c /mosquitto-no-auth.conf`
   (depois, só `docker start mosquitto`). No Windows, libere a porta 1883 no firewall (comando no guia).
4. Banco: copie `.env.example` para `.env`, escolha uma senha e execute `docker compose up -d postgres`.
   A tabela e criada automaticamente na primeira inicializacao do volume.
5. Instale as dependencias com `pip install -r requirements.txt`. Configure `PLUVIA_DB_URL`
   para `postgresql://pluvia:SENHA@localhost:5432/pluvia`, usando a senha escolhida (caracteres especiais
   na URL devem ser codificados). No PowerShell: `$env:PLUVIA_DB_URL = 'postgresql://pluvia:SENHA@localhost:5432/pluvia'`.
6. Coletor: `python embarcado/coletor.py` (outro computador: defina `PLUVIA_BROKER` com o IP dele).
7. Dashboard: no Docker Compose ele já sobe em http://localhost:8501. Para rodar fora do Docker: `pip install -r applications/dashboard/requirements.txt`, configure `PLUVIA_DB_URL` e, se quiser as abas de risco, modelo e sistema, `PLUVIA_API_URL`, `PLUVIA_MLFLOW_URL`, `PLUVIA_AIRFLOW_URL`, `AIRFLOW_ADMIN_USER`/`AIRFLOW_ADMIN_PASSWORD` e `PLUVIA_BROKER`, e execute
   `streamlit run applications/dashboard/app.py`.

As leituras novas ficam no banco; o CSV antigo nao e importado automaticamente. As imagens ficam em disco e cada uma e registrada em `fotos_sensor`. A tabela `unidades` nasce vazia: depois de subir o banco, rode `python api/importar_dataset.py` (com `PLUVIA_DB_URL`) para carregar o dataset historico, cadastrar os bairros e ligar o sensor ao bairro de `PLUVIA_BAIRRO_SENSOR`.
Se o banco ficar indisponivel, a leitura que falhar sera informada no log e nao sera reenviada; o coletor
continua tentando salvar as proximas mensagens. Para testar: `python -m unittest discover -s test -v`.

## Simulacao e teste de integracao

Com o broker e o banco iniciados e o coletor conectado, execute em outro terminal:

```powershell
python src/simulador.py --broker 127.0.0.1 --sensor simulador01 --distancia 20
```

O simulador envia uma leitura a cada dois segundos ate Ctrl+C. Para uma demonstracao curta, acrescente
`--quantidade 5`; para enviar uma imagem JPEG existente, acrescente `--foto caminho/para/foto.jpg`.
Use `--intervalo` e `--porta` para mudar a frequencia e a porta do broker. As leituras simuladas ficam
no banco identificadas pelo nome do sensor, e as fotos sao salvas pelo coletor na pasta desse sensor.

O teste automatizado usa broker e PostgreSQL reais com `schema.sql` ja aplicado. Em um banco de teste,
configure no PowerShell e execute:

```powershell
$env:PLUVIA_TEST_DB_URL = 'postgresql://pluvia:SENHA@localhost:5432/pluvia'
$env:PLUVIA_TEST_BROKER = '127.0.0.1'
python -m unittest discover -s test -v
```

Se necessario, defina `PLUVIA_TEST_BROKER_PORTA`. O teste cria um identificador de sensor exclusivo e
remove suas leituras ao terminar. Sem `PLUVIA_TEST_DB_URL`, somente esse teste de integracao e pulado.
Ele usa as funcoes reais do coletor, mas nao exige um processo separado do coletor. Para a demonstracao
manual, execute o coletor e o simulador em terminais separados.

## Tópicos MQTT

| Tópico | Publica | Assina | Conteúdo |
|---|---|---|---|
| `pluvia/sensor01/leituras` | ESP32-CAM | coletor | JSON `{"sensor_id":"PLUVIA_01","distancia_cm":12.34}` a cada 2 s |
| `pluvia/sensor01/camera` | ESP32-CAM | coletor | JPEG 320×240 (≈3–5 KB) a cada 10 s |

## Integrantes

Beatriz Victória Costa Pinto · Gabrielle Mastellari Velozo · Júlio César Aragão Vilas Bôas ·
Sofia Gomes Tenório · Nina Henrique França Fernandes Bento de Sá · Thiago Vinnícius de Vasconcelos Brayner ·
Maria Cláudia Rodrigues Corrêa de Oliveira Andrade
