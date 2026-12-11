Situação em 10/12/2026  

- Fase 1 (núcleo de dados): concluída; falta demonstrar a publicação MQTT e a persistência (CC 1).  
- Fase 2 (ML): concluída, com o modelo registrado no MLflow do Compose local, a seção "Protocolo" no notebook 02 e os prints no relatório de AM.  
- Fase 3 (integração): feita no código e verificada no Compose com o sensor simulado, de ponta a ponta: ingestão, clima, inferência, preparação com validação cruzada, aviso de falha das DAGs, `/risco` com fusão, dashboard (painel do Thiago preservado) e diagrama integrado. Falta o `docker compose up` completo numa máquina limpa, a rodada com o ESP32 real, a calibração dos limiares e (opcional) o retreino.  
- Fase 4 (documentação): o relatório de embarcados, as evidências de bancada, o README completo e as instruções de execução estão feitos (Beatriz e Sofia). Os dois relatórios estão no template oficial da SBC (Embarcados em `docs/`, AM em `reports/`) e os diagramas estão atualizados. Faltam os integrantes com @ e o link do Sites no README. Pelo grupo, o firmware ganhou tarefas FreeRTOS e LED indicador, e o coletor, o alerta por e-mail (ver `docs/pendencias_embarcados.md`). Os prazos de 03/12 já passaram; a Mostra TechDesign é em 12/12.  
- Legenda: [x] feito e verificado · [~] parcial, ou implementado e testado mas ainda não executado ponta a ponta · [ ] pendente.  

Fase 1 — Núcleo de dados e infraestrutura (integração, parte 1\)

- [x]  ~~Banco de dados (Postgres) no lugar do CSV, alimentado pelo coletor MQTT. Preservar os testes de test/test\_coletor.py.~~  
- [x]  ~~docker-compose.yml inicial com Mosquitto, Postgres e coletor; depois crescer com os demais serviços. Criar Dockerfile e requirements.txt.~~  
- [~]  Demonstrar a publicação MQTT e a persistência no banco (CC 1 da Ideação).  
- [x] ~~Tabela sensores (sensor, unidade, altura de montagem, alias do tópico) e coletor preenchendo unidade\_id e nivel\_agua\_cm.~~ Feito em `schema.sql` e `migrations/002_sensores.sql`. A tabela `unidades` nasce vazia: `applications/api/importar_dataset.py` a popula e liga o sensor ao bairro de `PLUVIA_BAIRRO_SENSOR` (padrão Afogados). Falta incluir esse script no Compose.  
- [x] ~~Unificar PLUVIA\_01 com sensor01.~~ O firmware passou a publicar `sensor01` também no JSON (Beatriz, 03/12). `sensor01` é um sensor cadastrado em `sensores` (com o bairro) e `PLUVIA_01` ficou como id legado do histórico (`migrations/005_sensor01.sql`).  
- [x] ~~Gravar as fotos em fotos\_sensor.~~ Feito (caminho relativo a `data/`). A classificação (`classe`, `confianca`) fica para a DAG de ingestão, na Fase 3.  

Fase 2 — Modelagem em paralelo (pode ser feita por outra parte do grupo durante a Fase 1\)  
Dados e EDA (15%)

- [x]  ~~Bootstrap dataset em data/ (ou documentar onde fica) com instrução de como obtê-lo, já que tem 227 mil linhas.~~  
- [x]  ~~Estatísticas descritivas em tabela (média, desvio, mínimo, máximo, quartis, % de ausentes por coluna) e a proporção de positivos (evento raro: dizer o desbalanceamento em número).~~  
- [x]  ~~Tratamento de dados com justificativa por decisão, uma frase cada: ausentes (por que dias\_desde\_ultimo\_alag fica vazia e como foi imputada), normalização (necessária para KNN e MLP, desnecessária para árvores), encoding de bairro e regional (one-hot ou target encoding, e o risco de vazamento), colunas removidas por vazamento (n\_registros\_alag\*).~~  
- [x]  ~~No mínimo 5 visualizações, cada uma com um parágrafo de interpretação ("o que mostra" e "o que isso significa para o modelo"). Sugestão: taxa de alagamento por faixa de chuva; ocorrências por mês ou ano; alagamentos por bairro; ausentes por coluna; correlação entre variáveis de chuva e maré; distribuição do nível do sensor.~~  
- [x] ~~Preparação reproduzível: a função de limpeza é a mesma no notebook e na DAG do Airflow, importada de src/, para não divergir.~~ Todas as DAGs importam de `src/` (chuva, maré, fusão, campo, validação). A limpeza, a normalização e o encoding do modelo (`src/preparacao.py`) rodam dentro do `ModeloRisco`, o mesmo no notebook, na API e na inferência.  
- [x] ~~Métricas e protocolo (definir ANTES de treinar, a especificação pede "métricas previamente definidas")~~  
- [x]  ~~Escolher e justificar as métricas para evento raro: PR-AUC, recall nos top 1% e F1 da classe positiva, não acurácia. Escrever isso numa seção "Protocolo" do notebook.~~ Seção "1. Protocolo de avaliação" do notebook 02.

Baseline e comparação (30%)

- [x]  ~~Baseline (regressão logística), com justificativa e métricas em conjunto de validação; registrado no MLflow como experimento próprio (CC 3).~~  
- [x]  ~~Comparar pelo menos 3 modelos da lista: KNN, Árvore de Decisão, Random Forest, AdaBoost, MLP, todos com o mesmo protocolo, no mesmo split e registrados no MLflow (CC 4). Para o desbalanceamento, tratar com class\_weight ou amostragem e dizer qual foi usada.~~  
- [x]  ~~Tabela final com média e desvio de cada métrica por modelo, e a escolha do modelo final justificada.~~  
- [x]  ~~Visualizações da comparação: matriz de confusão, curvas ROC e PR de todos os modelos no mesmo gráfico, gráfico de erro, importância de variáveis; mais a análise crítica (qual modelo ganhou, por quê, onde falha).~~

Validação

- [x]  ~~Holdout: manter o split cronológico (2014–17 treino, 2018–21 teste) e dizer que separa o futuro do passado.~~  
- [x]  ~~Validação cruzada: k-fold estratificado, ou leave-one-year-out justificado (respeita o tempo e evita vazamento entre dias vizinhos). Informar média e desvio entre folds.~~  
- [x]  ~~Análise de estabilidade: variação das métricas entre folds/anos (o notebook já nota que 2018 tem 1 positivo).~~  
- [x]  ~~Overfitting/underfitting: comparar desempenho de treino × validação, com curva de aprendizado ou tabela por modelo; interpretar.~~  
- [x]  ~~Leave-One-Out: a especificação diz "quando aplicável". Escrever que não é aplicável (227 mil linhas) e por quê, em vez de ignorar.~~

Hiperparâmetros (CC 5\)

- [x]  ~~Escolher o modelo a otimizar e a técnica (Grid, Random ou Optuna), justificando (ex.: Optuna pelo custo de busca).~~  
- [x]  ~~Documentar: estratégia, espaço de busca (parâmetro e faixas), número de tentativas, métrica otimizada e a validação usada dentro da busca.~~  
- [x]  ~~Cada tentativa registrada no MLflow (run aninhada), com o melhor resultado comparado ao modelo sem otimização.~~

MLflow (CC 3, 4, 5\)

- [x]  ~~Servidor MLflow no Compose, com armazenamento persistente (banco e pasta de artefatos).~~  
- [x]  ~~Três experimentos separados: baseline, comparacao-modelos, otimizacao.~~  
- [x]  ~~Em cada run: parâmetros, métricas, artefatos (gráficos, matriz de confusão, tabela) e o modelo salvo com assinatura de entrada.~~  
- [x]  ~~Registrar o modelo final no Model Registry (ex.: pluvia-risco, estágio Production) para a API carregar por nome.~~ Regenerado no Compose local em 03/12 (notebooks 01 e 02, semente fixa): `risco_alagamento` e `risco_alagamento_cenario_B`, alias `campeao`. O volume do MLflow não vai para o Git: cada máquina precisa rodar os notebooks (~40 min).  
- [x]  ~~Prints da interface do MLflow comparando runs, para o relatório.~~

Prints em `reports/prints_mlflow/`, usados no relatório de AM.

Fase 3 — Pipeline e integração (parte 2\)  
Depende das Fases 1 e 2\.

Infraestrutura:

- [x]  ~~Serviço do Airflow no Compose (webserver/scheduler, com o banco de metadados dele, separado do Postgres dos dados) e DAGs montadas em volume.~~

	  
Ingestão:

- [x] ~~\[Obrigatório\] DAG de ingestão: lê as leituras e fotos novas do banco desde a última execução. Deve ser idempotente: rodar duas vezes não duplica dados.~~ `pluvia_ingestao`, a cada 15 min. Testada no Compose com o simulador: rodar de novo não duplica.  
- [x] ~~\[Obrigatório\] Classificação das fotos novas dentro da DAG (CLIP, ou chamada a POST /imagem), gravando \`classe\` e \`confianca\` em \`fotos\_sensor\`.~~ Feito via `POST /imagem` da API; grava `classe` e `confianca`. Foto sem arquivo ou recusada vira `arquivo_ausente`/`invalida` e sai da fila.  
- [x] ~~\[Obrigatório\] Fonte de chuva em tempo real (INMET A301 ou Open-Meteo) e maré harmônica para a data atual, gravadas no banco. Sem isso não existe "previsão de hoje".~~ `pluvia_clima` (de hora em hora): chuva do Open-Meteo e maré harmônica (`src/mare.py`, erro de 0,0005 m contra o treino). Limitação: o Open-Meteo subestima o INMET do treino (~22% no total diário, ~64% no pico horário) e o INMET A301 não tem dados em tempo real.  

	  
	Preparação:

- [x] ~~\[Obrigatório\] Agregação diária do sensor em \`sensor\_dia\` (nível máximo, mediana em janela para filtrar ruído do ultrassom, fração de fotos com lixo ou água), com \`ON CONFLICT\` na chave (sensor, dia).~~ Tabela `sensor_dia`, upsert na chave (sensor, dia).  
- [x] ~~\[Obrigatório\] DAG de preparação: limpeza, tratamento de ausentes e montagem das features do dia atual com o mesmo `src/preparacao.py` do notebook de EDA (normalização, encoding). Grava uma tabela pronta para treino.~~ Duas partes: as variáveis de hoje por bairro saem de `preparar_features` (`pluvia_inferencia`, `src/features_hoje.py`; o histórico de alagamentos entra neutro); a tabela pronta com dados de campo (`dados_campo_dia`: chuva, maré, nível do sensor, fotos e previsão por sensor e dia) é gravada pela `pluvia_preparacao`.  
- [~]  \[Obrigatório\] Disponibilização para treino: a saída da preparação fica num local que o notebook, o script de treino e o MLflow leiam (tabela ou arquivo versionado). `dados_campo_dia` no Postgres, com `campo.carregar_dados_campo(conn)` que a devolve como `DataFrame`. Os notebooks ainda treinam com o dataset histórico: a tabela de campo é a base de um futuro retreino (hoje tem poucos dias).  
    
  Inferência:  
- [x] ~~\[Obrigatório\] Passo de inferência: depois da preparação, chama a API e grava as previsões em `previsoes` (com `modelo_versao`), para o dashboard mostrar. Dispara por agendamento.~~ `pluvia_inferencia` (de hora em hora) verificada no Compose em 06/12: 3 execuções com sucesso (uma agendada, sem ninguém disparar), 78 bairros cada, modelo B v1.  
- [x] ~~\[Obrigatório\] Parâmetro de cenário na DAG (ex.: "chuva forte hoje") para a demonstração, já que não vai chover na apresentação. Dizer abertamente que é cenário simulado.~~ Cenários `real`, `chuva_moderada`, `chuva_forte` e `chuva_extrema` e escolha do modelo A ou B, gravados em `previsoes.cenario`. Verificado: `real` deixa os 78 bairros no nível 0; `chuva_extrema` (modelo B) dá 66 no nível 1, 9 no 2 e 2 no 3.  
- [x] ~~\[Obrigatório\] Fusão por regra do nível (`nivel_modelo`, `nivel_sensor`, `nivel_foto`, `nivel_final` = máximo).~~ Feita no `/risco` (`src/fusao.py`) e não gravada em `previsoes`: sensor e foto mudam a cada minuto e só existem nos bairros com sensor. Verificada ao vivo: Afogados com 18 cm de água (nível 2) e modelo em 0 dá `nivel_final` 2, origem sensor. Limiares provisórios. O `src/alerta.py` (lê CSV) está obsoleto e ainda não foi removido.  
    
  Validação cruzada:  
- [x] ~~Tarefa que cruza `previsoes` com `sensor_dia` e registra "modelo subestimou" (modelo nível baixo, sensor nível alto).~~ `pluvia_preparacao` (tarefa `cruzar_previsao_sensor`, `src/validacao.py`), com seção no dashboard. Também marca "alarme sem confirmação". Verificado no Compose.  
- [x] ~~Tarefa que registra "leitura inconsistente" quando foto e ultrassom divergem. Responde "e se o sensor falhar?".~~ Marca `foto_sensor_divergem` (2 níveis ou mais de distância), listada e explicada no dashboard. Verificado no Compose.  
    
  Retreino:  
- [ ] \[Se der tempo; tratar como trabalho futuro no relatório\] DAG que treina, registra no MLflow e promove o modelo se a métrica melhorar. O sensor só vira feature quando houver meses de leituras.

  Operação e demonstração  
- [x] ~~\[Obrigatório\] Agendamento, retentativas e alertas de falha configurados.~~ Agendamento e retentativas (3, com espera crescente) nas DAGs; aviso de falha por e-mail (`src/alertas_dag.py`, no máximo 1 por DAG por hora) com as mesmas variáveis `ALERTA_EMAIL_*` do coletor. Testado com SMTP simulado; o envio real depende de configurar o e-mail no `.env`.  
- [x] ~~\[Obrigatório\] Testar a DAG com dados novos chegando do ESP32 (ou do simulador com `--variar`) durante a demonstração.~~ Verificado com o simulador (publicação → MQTT → banco → DAG → API → dashboard). Falta repetir com o ESP32 real.  
- [x] ~~\[Obrigatório\] Prints da interface do Airflow com as DAGs executadas, para o relatório e a apresentação.~~ Em `reports/prints_airflow/`, usados no relatório de AM.

      API 

- [x]  ~~API de inferência (FastAPI) em applications/api/:~~  
- [x]  ~~Carrega o modelo do Model Registry do MLflow pelo nome, sem caminho de arquivo fixo.~~  
- [x] ~~POST /risco (bairro, data): busca a leitura do sensor no banco e devolve probabilidade, nível 0–3, nível medido e versão do modelo usada.~~ Aceita a data de hoje (lê `previsoes`) e devolve `nivel_modelo`, `nivel_sensor`, `nivel_foto`, `nivel_final`, `origens_final`, `sensor_status` e a versão; leitura com mais de 10 min não conta. Verificado ao vivo e com 22 testes.  
- [x] ~~`POST /previsao/lote` (usado pela DAG de inferência) e `GET /metricas` com as métricas sem o prefixo de cenário (`pr_auc`, não `A_pr_auc`).~~ Verificados no Compose.  
- [x]  ~~POST /imagem (ou dentro de /risco): classificação da foto (lixo, água, normal), movida do dashboard para a API.~~  
- [x]  ~~GET /saude (status do modelo, do banco e do broker), GET /metricas (métricas do modelo ativo) e GET /leituras (últimas leituras).~~  
- [x]  ~~Validação de entrada (Pydantic), erros claros e documentação automática em /docs, que serve de demonstração.~~  
- [x]  ~~Teste automatizado dos endpoints.~~  
- [~]  Integração do modelo ao pipeline com consumo automático de novos dados (CC 7): demonstrar que uma leitura nova gera uma previsão nova sem ninguém rodar nada à mão. A DAG roda sozinha de hora em hora e o `/risco` reflete uma leitura nova do sensor na hora (`nivel_final`). Mas a probabilidade do modelo não depende do sensor, só de chuva e maré: a "previsão nova" vem da chuva nova, não da leitura. Dizer isso na apresentação.  


      Dashboard (front-end web em HTML/CSS/JS, servido pela API; o Streamlit foi substituído)

- [x]  ~~Dashboard (agora front-end web `frontend/`, antes Streamlit; bloco "Funcionalidade do dashboard" e 15 pts do Embarcados). Hoje ele lê arquivos do coletor; precisa passar a consumir a API e o banco. Deve ter, cada um verificável na demonstração:~~  
- [x] ~~Interatividade: seletor de bairro e de ponto, intervalo de datas e atualização automática; ajuste dos limiares na barra lateral (já existe a altura do sensor).~~ Sensor (ponto), datas e limiares na aba do ponto; data, cenário/modelo e bairro na aba de risco. Atualiza a cada 5 s.  
- [x] ~~Dados da infraestrutura em tempo real: nível da água atual e série temporal do sensor, última foto com a classificação, vindos do banco ou da API (não de arquivo).~~ Leituras, foto e classe vêm do banco (`fotos_sensor`); só o JPEG vem do volume do coletor.  
- [x] ~~Indicadores (KPIs): nível atual, status do ponto (0–3), máximo do dia, tempo desde a última leitura, contagem de alertas.~~ Leituras em alerta no período e bairros em alerta pela previsão de hoje.  
- [x] ~~Previsões/inferências do modelo: risco por bairro e dia, com o nível de risco em cores e histórico das previsões gravadas pela DAG.~~ Mapa e tabela dos 78 bairros por cenário e modelo, e histórico do bairro nos últimos 7 dias.  
- [x] ~~Métricas do modelo: PR-AUC, recall, matriz de confusão e versão do modelo em produção, lidas da API ou do MLflow.~~ Seção do Thiago (PR #14): PR-AUC, ROC-AUC, recall top 1% e 5% e o painel de validação com matriz de confusão, curvas ROC/PR e risco por decil, via `/metricas` e `/metricas/painel`. Acrescentamos o cenário B (o da DAG), eventos por nível, PR-AUC por ano e importância das variáveis.  
- [x] ~~Monitoramento do funcionamento em tempo de execução: status do broker, do coletor, da API, do Airflow e do MLflow (verde ou vermelho); "última mensagem recebida há X s"; alerta se o sensor parar de enviar; última execução da DAG com sucesso.~~ Aba Sistema. Coletor e sensor aparecem juntos (não há como distinguir um do outro sem um health do coletor).  
- [x] ~~Métricas do Projeto 6 (exigido pela especificação): mapa ou tabela do ponto monitorado e a relação entre o nível do sensor, a imagem e o risco do modelo.~~ Mapa do bairro monitorado e tabela sensor × imagem × modelo × nível final.  
- [x] ~~Mostrar o que acontece quando a API ou o banco estão fora (mensagem em vez de erro de tela).~~ Testado: API, MLflow ou Airflow fora dão aviso e a tela segue; banco fora dá erro e mantém a aba Sistema.  


      Docker

- [x]  ~~Docker Compose com serviços nomeados: mosquitto, postgres, coletor, airflow (+ banco do Airflow), mlflow, api, dashboard. Requisitos:~~  
- [~]  docker compose up (um único comando) sobe tudo e funciona numa máquina limpa. Agora a primeira subida restaura o retrato do MLflow (`data/mlflow_snapshot.tar.gz`), importa o dataset se `csv/dataset_ml_bairro_dia_completo.csv` existir e ativa as DAGs; o healthcheck do Postgres passou a testar via TCP. Cada serviço foi testado (inclusive o import num banco limpo), mas o `up` completo numa máquina limpa ainda não. O CSV (47 MB, fora do Git) continua manual.  
- [x]  ~~Healthchecks e depends\_on, para a API só subir depois do MLflow e do banco.~~  
- [x]  ~~Variáveis em .env (exemplo em .env.example), sem senhas no Git.~~  
- [x]  ~~Volumes persistentes para banco, MLflow e imagens.~~  
- [ ]  Testar do zero numa máquina diferente (clonar e rodar) antes de entregar.  
- [x] ~~Teste ponta a ponta: sensor → MQTT → banco → Airflow → API → dashboard.~~ Verificado com o sensor simulado, cadeia completa até o dashboard. Falta repetir com o ESP32 real e numa máquina limpa.  
- [x]  ~~Simulador do sensor (script que publica leituras e fotos de teste no MQTT): para o plano B da apresentação e para testes quando o hardware não estiver disponível. A especificação aceita embarcado "físico ou simulado".~~  
- [~]  Robustez do coletor e do firmware: reconexão automática ao broker, tratamento de leitura inválida e comportamento com Wi-Fi fora do ar estão implementados e testados em unidade; falta validação física e ponta a ponta.

Fase 4 — Documentação e relatórios (começar a escrever na Fase 4; fechar até 03/12)

- [ ]  README (exigido pelas duas disciplinas):  
- [ ]  Nome e sobrenome de cada integrante com o @ do GitHub (hoje só os nomes).  
- [x] ~~Nome da solução e descrição breve.~~ No README: PLUVIA, com a descrição do sistema.  
- [ ]  Link do Google Sites do projeto (a especificação de AM exige).  
- [x]  ~~Instruções detalhadas de compilar e executar: pré-requisitos, cp .env.example .env, docker compose up, endereços de cada serviço (dashboard, Airflow, MLflow, API /docs), como gravar o firmware e como rodar o simulador.~~  
- [x]  ~~Requisitos de hardware e lista do kit; tabela de tópicos MQTT (já existe, manter atualizada com a câmera).~~  
- [x] ~~Atualizar docs/arquitetura\_pluvia.png e o esquemático para incluir banco, Airflow, MLflow e API, e a câmera, se ainda não constar.~~ Novo `docs/arquitetura_integrada.png` e `.svg` (gerados por `docs/gerar_arquitetura_integrada.py`) com sensor, coleta, banco, as 4 DAGs, MLflow, API e dashboard; o README o mostra. O diagrama só embarcado da Beatriz foi mantido porque o relatório dela o usa. O esquemático das ligações não mudou (sem hardware novo).  
- [x]  ~~Relatório SBC (AM) em reports/, no template sem alterar margens, fonte ou colunas (fora do formato \= nota 0 em Comunicação). Seções: resumo, introdução, trabalhos relacionados, dados e EDA, metodologia (validação e métricas), modelagem e resultados, MLOps e arquitetura, resultados da integração, limitações e conclusão. Incluir limitações, entre elas que o dataset histórico (2014–2021) não tem nível medido, que a classificação de imagem é zero-shot ou treinada com poucas fotos, e como trabalho futuro validar o risco previsto contra o sensor.~~ `reports/Relatorio_AM_Grupo2.pdf` (16 páginas), com os fontes LaTeX em `reports/relatorio_sbc/`. Falta o grupo conferir números e referências.  
- [x]  ~~Relatório CSBC/ABNT2 (Embarcados) em docs/, como Projeto\_Embarcados\_GrupoX.pdf: introdução, metodologia, resultados, códigos em apêndice. Conteúdo: hardware e ligações, firmware, fluxo MQTT, testes de bancada, problemas encontrados (brownout, SD e IO14/15) e dashboard. `docs/Projeto_Embarcados_Grupo2.pdf` (e HTML) entregue pela Sofia e pela Beatriz, com evidências em `docs/evidencias/`. A nota deles em `docs/pendencias_embarcados.md` diz que é uma versão própria e não o template oficial: conferir contra o template.~~ Refeito no template oficial da SBC (fontes em `docs/relatorio_sbc/`), com o diagrama, o dashboard, a altura de montagem e a tabela de testes atualizados.  
- [x]  ~~Referências (artigos, dados da Prefeitura/APAC/Defesa Civil) nos dois relatórios, e a fonte de cada base em csv/fontes\_de\_dados.csv.~~ Os dois relatórios têm referências. `csv/fontes_de_dados.csv` foi restaurado (tinha sido apagado no commit de integração de 16/11), com a F18 (Open-Meteo) e a F16 (sensor) atualizada.  
- [x]  ~~Declaração de uso de IA no relatório do Embarcados, no texto exato do PDF (IA só para revisão de texto). Os dois relatórios são PDFs separados. O relatório tem a declaração, citando ChatGPT e Claude. Conferir se o texto é exatamente o do PDF da disciplina e se o uso declarado bate com a regra (só revisão de texto).~~ Os dois relatórios têm a mesma declaração (ChatGPT e Claude); o grupo confirmou que a disciplina permite o uso.  
- [~]  Conferir a estrutura de pastas final: a estrutura está documentada em `docs/estrutura.md`, mas ainda faltam relatórios e alguns artefatos finais.  
- [x] ~~Conferir se há commits de vários integrantes.~~ Seis autores com commit (Sofia, Gabrielle, Beatriz, Maria Cláudia, Nina e Thiago); o README lista sete integrantes: conferir quem falta.  

Fase 5 — Fechamento (03/12 a 12/12)

- [ ]  03/12, até 23h59: entregar o relatório PDF e o link do repositório no Google Classroom.  
- [ ]  Ensaiar a demonstração ao vivo e ter um plano B (vídeo ou capturas) caso o Wi-Fi do local falhe. Projeto que não funciona na apresentação perde 50% de "Funcionamento".  
- [ ]  Definir quem apresenta e a divisão de falas.  
- [ ]  Roteiro da demonstração de AM, nesta ordem: (1) sensor físico ou simulado publicando; (2) mensagem chegando no MQTT e gravada no banco; (3) DAG do Airflow executando; (4) experimentos e modelo no MLflow; (5) docker compose up rodando; (6) chamada à API em /docs; (7) dashboard mostrando a previsão e o monitoramento.  
- [ ]  Na apresentação, mostrar a arquitetura integrada, as justificativas das decisões técnicas (por que Postgres, Optuna, o modelo escolhido) e as limitações. Preparar respostas para: "por que esse modelo?", "e se o sensor falhar?", "como isso melhora a previsão?".  
- [ ]  12/12: Mostra TechDesign.

Extras necessários

- [ ]  Decidir com o grupo: uma estrutura de pastas para as duas disciplinas e onde fica o código de ML (este repositório ou pluvia-ml). Sugestão: manter applications/, schematics/ e docs/; mover src/main.cpp para esp32-esp8266/ (serve como embedded/ da AM); adicionar dags/, api/, notebooks/, mlruns/, reports/.  
- [x]  Confirmar com o professor de AM: prazo e uso de modelo extra, se houver. O professor aprovou o gradient boosting como modelo adicional.

