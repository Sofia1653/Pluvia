Fase 1 — Núcleo de dados e infraestrutura (integração, parte 1\)

- [x]  ~~Banco de dados (Postgres) no lugar do CSV, alimentado pelo coletor MQTT. Preservar os testes de test/test\_coletor.py.~~  
- [x]  ~~docker-compose.yml inicial com Mosquitto, Postgres e coletor; depois crescer com os demais serviços. Criar Dockerfile e requirements.txt.~~  
- [~]  Demonstrar a publicação MQTT e a persistência no banco (CC 1 da Ideação).  
- [x] ~~Tabela sensores (sensor, unidade, altura de montagem, alias do tópico) e coletor preenchendo unidade\_id e nivel\_agua\_cm.~~ Feito em `schema.sql` e `migrations/002_sensores.sql`. A tabela `unidades` nasce vazia: `api/importar_dataset.py` a popula e liga o sensor ao bairro de `PLUVIA_BAIRRO_SENSOR` (padrão Afogados). Falta incluir esse script no Compose.  
- [x] ~~Unificar PLUVIA\_01 com sensor01.~~ Feito no banco: a tabela `sensores` casa o id do JSON com o do tópico e o coletor grava sempre o id canônico. O firmware continua publicando os dois nomes; não precisou regravar.  
- [x] ~~Gravar as fotos em fotos\_sensor.~~ Feito (caminho relativo a `data/`). A classificação (`classe`, `confianca`) fica para a DAG de ingestão, na Fase 3.  

Fase 2 — Modelagem em paralelo (pode ser feita por outra parte do grupo durante a Fase 1\)  
Dados e EDA (15%)

- [x]  ~~Bootstrap dataset em data/ (ou documentar onde fica) com instrução de como obtê-lo, já que tem 227 mil linhas.~~  
- [x]  ~~Estatísticas descritivas em tabela (média, desvio, mínimo, máximo, quartis, % de ausentes por coluna) e a proporção de positivos (evento raro: dizer o desbalanceamento em número).~~  
- [x]  ~~Tratamento de dados com justificativa por decisão, uma frase cada: ausentes (por que dias\_desde\_ultimo\_alag fica vazia e como foi imputada), normalização (necessária para KNN e MLP, desnecessária para árvores), encoding de bairro e regional (one-hot ou target encoding, e o risco de vazamento), colunas removidas por vazamento (n\_registros\_alag\*).~~  
- [x]  ~~No mínimo 5 visualizações, cada uma com um parágrafo de interpretação ("o que mostra" e "o que isso significa para o modelo"). Sugestão: taxa de alagamento por faixa de chuva; ocorrências por mês ou ano; alagamentos por bairro; ausentes por coluna; correlação entre variáveis de chuva e maré; distribuição do nível do sensor.~~  
- [~]  Preparação reproduzível: `src/preparacao.py` é usado pelo notebook, mas a DAG de preparação ainda não foi implementada.  
- [x] ~~Métricas e protocolo (definir ANTES de treinar, a especificação pede "métricas previamente definidas")~~  
- [x]  ~~Escolher e justificar as métricas para evento raro: PR-AUC, recall nos top 1% e F1 da~~   
- [ ] classe positiva, não acurácia. Escrever isso numa seção "Protocolo" do notebook.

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
- [x]  ~~Registrar o modelo final no Model Registry (ex.: pluvia-risco, estágio Production) para a API carregar por nome.~~  
- [x]  ~~Prints da interface do MLflow comparando runs, para o relatório.~~

\>\>\>\>\> prints estão no repositório, falta colocar no relatório

Fase 3 — Pipeline e integração (parte 2\)  
Depende das Fases 1 e 2\.

Infraestrutura:

- [x]  ~~Serviço do Airflow no Compose (webserver/scheduler, com o banco de metadados dele, separado do Postgres dos dados) e DAGs montadas em volume.~~

	  
Ingestão:

- [ ] \[Obrigatório\] DAG de ingestão: lê as leituras e fotos novas do banco desde a última execução. Deve ser idempotente: rodar duas vezes não duplica dados.  
- [ ] \[Obrigatório\] Classificação das fotos novas dentro da DAG (CLIP, ou chamada a POST /imagem), gravando \`classe\` e \`confianca\` em \`fotos\_sensor\`.  
- [ ] \[Obrigatório\] Fonte de chuva em tempo real (INMET A301 ou Open-Meteo) e maré harmônica para a data atual, gravadas no banco. Sem isso não existe "previsão de hoje". 

	  
	Preparação:

- [ ] \[Obrigatório\] Agregação diária do sensor em \`sensor\_dia\` (nível máximo, mediana em janela para filtrar ruído do ultrassom, fração de fotos com lixo ou água), com \`ON CONFLICT\` na chave (sensor, dia).  
- [ ] \[Obrigatório\] DAG de preparação: limpeza, tratamento de ausentes e montagem das features do dia atual com o mesmo \`src/preparacao.py\` do notebook de EDA (normalização, encoding). Grava uma tabela pronta para treino.  
- [ ] \[Obrigatório\] Disponibilização para treino: a saída da preparação fica num local que o notebook, o script de treino e o MLflow leiam (tabela ou arquivo versionado).  
    
  Inferência:  
- [ ] \[Obrigatório\] Passo de inferência: depois da preparação, chama a API ou carrega o modelo do Registry e grava as previsões em \`previsoes\` (com \`modelo\_versao\`), para o dashboard mostrar. Dispara por agendamento (ex.: a cada 15 min ou a cada hora) ou por sensor (\`SqlSensor\` em leitura nova).  
- [ ] \[Obrigatório\] Parâmetro de cenário na DAG (ex.: "chuva forte hoje") para a demonstração, já que não vai chover na apresentação. Dizer abertamente que é cenário simulado.  
- [ ] \[Obrigatório\] Fusão por regra gravada junto da previsão: \`nivel\_modelo\`, \`nivel\_sensor\`, \`nivel\_foto\` e \`nivel\_final\` (máximo dos três). Substitui o \`alerta.py\`, que ainda lê CSV.  
    
  Validação cruzada:  
- [ ] Tarefa que cruza \`previsoes\` com \`sensor\_dia\` e registra "modelo subestimou" (modelo nível baixo, sensor nível alto).  
- [ ] Tarefa que registra "leitura inconsistente" quando foto e ultrassom divergem. Responde "e se o sensor falhar?".  
    
  Retreino:  
- [ ] \[Se der tempo; tratar como trabalho futuro no relatório\] DAG que treina, registra no MLflow e promove o modelo se a métrica melhorar. O sensor só vira feature quando houver meses de leituras.

  Operação e demonstração  
- [ ] \[Obrigatório\] Agendamento, retentativas e alertas de falha configurados.  
- [ ] \[Obrigatório\] Testar a DAG com dados novos chegando do ESP32 (ou do simulador com \`--variar\`) durante a demonstração: leitura nova gera previsão nova sem ninguém rodar nada à mão.  
- [ ] \[Obrigatório\] Prints da interface do Airflow com as DAGs executadas, para o relatório e a apresentação.

      API 

- [ ]  API de inferência (FastAPI) em api/:  
- [x]  ~~Carrega o modelo do Model Registry do MLflow pelo nome, sem caminho de arquivo fixo.~~  
- [ ]  POST /risco (bairro, data): busca a leitura do sensor no banco e devolve probabilidade, nível 0–3, nível medido e versão do modelo usada.  
- [x]  ~~POST /imagem (ou dentro de /risco): classificação da foto (lixo, água, normal), movida do dashboard para a API.~~  
- [x]  ~~GET /saude (status do modelo, do banco e do broker), GET /metricas (métricas do modelo ativo) e GET /leituras (últimas leituras).~~  
- [x]  ~~Validação de entrada (Pydantic), erros claros e documentação automática em /docs, que serve de demonstração.~~  
- [x]  ~~Teste automatizado dos endpoints.~~  
- [ ]  Integração do modelo ao pipeline com consumo automático de novos dados (CC 7): demonstrar que uma leitura nova gera uma previsão nova sem ninguém rodar nada à mão.


      Dashboard (Streamlit)

- [x]  ~~Dashboard (Streamlit, bloco "Funcionalidade do dashboard" e 15 pts do Embarcados). Hoje ele lê arquivos do coletor; precisa passar a consumir a API e o banco. Deve ter, cada um verificável na demonstração:~~  
- [~]  Interatividade: há seletor de sensor, intervalo de datas, atualização automática e ajuste dos limiares; ainda falta seletor de bairro separado.  
- [~]  Dados da infraestrutura em tempo real: nível atual e série temporal vêm do banco; a foto/classificação ainda vêm de arquivos locais.  
- [~]  Indicadores (KPIs): há nível atual, status do ponto, máximo do dia e tempo desde a última leitura; ainda falta contagem de alertas.  
- [ ]  Previsões/inferências do modelo: risco por bairro e dia, com o nível de risco em cores e histórico das previsões gravadas pela DAG.  
- [ ]  Métricas do modelo: PR-AUC, recall, matriz de confusão e versão do modelo em produção, lidas da API ou do MLflow.  
- [ ]  Monitoramento do funcionamento em tempo de execução: status do broker, do coletor, da API, do Airflow e do MLflow (verde ou vermelho); "última mensagem recebida há X s"; alerta se o sensor parar de enviar; última execução da DAG com sucesso.  
- [ ]  Métricas do Projeto 6 (exigido pela especificação): mapa ou tabela do ponto monitorado e a relação entre o nível do sensor, a imagem e o risco do modelo.  
- [x]  ~~Mostrar o que acontece quando a API ou o banco estão fora (mensagem em vez de erro de tela).~~ O dashboard trata a indisponibilidade do banco com mensagem; a API ainda não é consumida pelo dashboard.


      Docker

- [x]  ~~Docker Compose com serviços nomeados: mosquitto, postgres, coletor, airflow (+ banco do Airflow), mlflow, api, dashboard. Requisitos:~~  
- [ ]  docker compose up (um único comando) sobe tudo e funciona numa máquina limpa.  
- [x]  ~~Healthchecks e depends\_on, para a API só subir depois do MLflow e do banco.~~  
- [x]  ~~Variáveis em .env (exemplo em .env.example), sem senhas no Git.~~  
- [x]  ~~Volumes persistentes para banco, MLflow e imagens.~~  
- [ ]  Testar do zero numa máquina diferente (clonar e rodar) antes de entregar.  
- [ ]  Teste ponta a ponta: sensor → MQTT → banco → Airflow → API → dashboard.  
- [x]  ~~Simulador do sensor (script que publica leituras e fotos de teste no MQTT): para o plano B da apresentação e para testes quando o hardware não estiver disponível. A especificação aceita embarcado "físico ou simulado".~~  
- [~]  Robustez do coletor e do firmware: reconexão automática ao broker, tratamento de leitura inválida e comportamento com Wi-Fi fora do ar estão implementados e testados em unidade; falta validação física e ponta a ponta.

Fase 4 — Documentação e relatórios (começar a escrever na Fase 4; fechar até 03/12)

- [ ]  README (exigido pelas duas disciplinas):  
- [ ]  Nome e sobrenome de cada integrante com o @ do GitHub (hoje só os nomes).  
- [ ]  Nome da solução e descrição breve.  
- [ ]  Link do Google Sites do projeto (a especificação de AM exige).  
- [x]  ~~Instruções detalhadas de compilar e executar: pré-requisitos, cp .env.example .env, docker compose up, endereços de cada serviço (dashboard, Airflow, MLflow, API /docs), como gravar o firmware e como rodar o simulador.~~  
- [x]  ~~Requisitos de hardware e lista do kit; tabela de tópicos MQTT (já existe, manter atualizada com a câmera).~~  
- [ ]  Atualizar docs/arquitetura\_pluvia.png e o esquemático para incluir banco, Airflow, MLflow e API, e a câmera, se ainda não constar.  
- [ ]  Relatório SBC (AM) em reports/, no template sem alterar margens, fonte ou colunas (fora do formato \= nota 0 em Comunicação). Seções: resumo, introdução, trabalhos relacionados, dados e EDA, metodologia (validação e métricas), modelagem e resultados, MLOps e arquitetura, resultados da integração, limitações e conclusão. Incluir limitações, entre elas que o dataset histórico (2014–2021) não tem nível medido, que a classificação de imagem é zero-shot ou treinada com poucas fotos, e como trabalho futuro validar o risco previsto contra o sensor.  
- [ ]  Relatório CSBC/ABNT2 (Embarcados) em docs/, como Projeto\_Embarcados\_GrupoX.pdf: introdução, metodologia, resultados, códigos em apêndice. Conteúdo: hardware e ligações, firmware, fluxo MQTT, testes de bancada, problemas encontrados (brownout, SD e IO14/15) e dashboard.  
- [ ]  Referências (artigos, dados da Prefeitura/APAC/Defesa Civil) nos dois relatórios, e a fonte de cada base em csv/fontes\_de\_dados.csv.  
- [ ]  Declaração de uso de IA no relatório do Embarcados, no texto exato do PDF (IA só para revisão de texto). Os dois relatórios são PDFs separados.  
- [~]  Conferir a estrutura de pastas final: a estrutura está documentada em `docs/estrutura.md`, mas ainda faltam relatórios e alguns artefatos finais.  
- [ ]  Conferir se há commits de vários integrantes.

Fase 5 — Fechamento (03/12 a 12/12)

- [ ]  03/12, até 23h59: entregar o relatório PDF e o link do repositório no Google Classroom.  
- [ ]  Ensaiar a demonstração ao vivo e ter um plano B (vídeo ou capturas) caso o Wi-Fi do local falhe. Projeto que não funciona na apresentação perde 50% de "Funcionamento".  
- [ ]  Definir quem apresenta e a divisão de falas.  
- [ ]  Roteiro da demonstração de AM, nesta ordem: (1) sensor físico ou simulado publicando; (2) mensagem chegando no MQTT e gravada no banco; (3) DAG do Airflow executando; (4) experimentos e modelo no MLflow; (5) docker compose up rodando; (6) chamada à API em /docs; (7) dashboard mostrando a previsão e o monitoramento.  
- [ ]  Na apresentação, mostrar a arquitetura integrada, as justificativas das decisões técnicas (por que Postgres, Optuna, o modelo escolhido) e as limitações. Preparar respostas para: "por que esse modelo?", "e se o sensor falhar?", "como isso melhora a previsão?".  
- [ ]  12/12: Mostra TechDesign.

Extras necessários

- [ ]  Decidir com o grupo: uma estrutura de pastas para as duas disciplinas e onde fica o código de ML (este repositório ou pluvia-ml). Sugestão: manter applications/, schematics/ e docs/; mover src/main.cpp para esp32-esp8266/ (serve como embedded/ da AM); adicionar dags/, api/, notebooks/, mlruns/, reports/.  
- [ ]  Confirmar com o professor de AM: prazo e uso de modelo extra, se houver.

