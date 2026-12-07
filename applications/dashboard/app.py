"""Dashboard do PLUVIA: sensor de nivel, fotos, previsao de risco por bairro, metricas do modelo e saude do sistema.

Rodar a partir da raiz do repositorio (ou pelo Docker Compose, em http://localhost:8501):
    streamlit run applications/dashboard/app.py

De onde vem cada dado (nada vem de arquivo local, exceto os JPEGs das fotos):
    banco (PostgreSQL) ..... leituras, fotos e a classe delas, previsoes gravadas pela DAG pluvia_inferencia
    API ..................... risco do ponto (modelo + sensor + foto), metricas e saude
    MLflow / Airflow ........ tabela por nivel e metricas por ano; ultima execucao de cada DAG
    broker MQTT ............. conexao
"""
import os
import sys
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import psycopg
import streamlit as st

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "src"))        # fusao.py: a mesma regra de fusao que a API usa

import classificador
import fontes
import fusao

PASTA_DADOS = RAIZ / "data"                  # volume do coletor: fotos_sensor.caminho e relativo a esta pasta
FUSO = ZoneInfo("America/Recife")
LIMITE_SEM_LEITURA_S = 600
MSG_BANCO = "Não foi possível consultar o PostgreSQL. Verifique a conexão e PLUVIA_DB_URL."

# mesmos niveis 0-3 do modelo de risco do grupo (ModeloRisco.nivel)
NIVEIS = {0: ("Normal", "🟢"), 1: ("Atencao", "🟡"), 2: ("Alerta", "🟠"), 3: ("Critico", "🔴")}
COR_MAPA = {0: "#2ecc71", 1: "#f1c40f", 2: "#e67e22", 3: "#e74c3c"}
TAMANHO_MAPA = {0: 150, 1: 250, 2: 400, 3: 600}


# ------------------------------------------------------------------ logica (sem Streamlit, testavel)
def conectar_banco():
    url = os.environ.get("PLUVIA_DB_URL")
    if not url:
        raise ValueError("Configure PLUVIA_DB_URL para consultar as leituras")
    return psycopg.connect(url, connect_timeout=3)


def listar_sensores(conn):
    return [linha[0] for linha in conn.execute(
        "SELECT DISTINCT sensor_id FROM leituras_sensor ORDER BY sensor_id"
    ).fetchall()]


def carregar_leituras(conn, sensor, inicio, fim):
    inicio_ts = datetime.combine(inicio, time.min, tzinfo=FUSO)
    fim_ts = datetime.combine(fim + timedelta(days=1), time.min, tzinfo=FUSO)
    linhas = conn.execute(
        "SELECT ts_utc, sensor_id, distancia_cm FROM leituras_sensor "
        "WHERE sensor_id = %s AND ts_utc >= %s AND ts_utc < %s "
        "ORDER BY ts_utc, leitura_id", (sensor, inicio_ts, fim_ts),
    ).fetchall()
    df = pd.DataFrame(linhas, columns=["timestamp", "sensor_id", "distancia_cm"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce", utc=True).dt.tz_convert(FUSO)
    df["distancia_cm"] = pd.to_numeric(df["distancia_cm"], errors="coerce")
    return df.dropna(subset=["timestamp", "distancia_cm"]).sort_values("timestamp")


def indicadores_sensor(conn, sensor, agora):
    ultima = conn.execute(
        "SELECT ts_utc, distancia_cm FROM leituras_sensor WHERE sensor_id = %s "
        "ORDER BY ts_utc DESC, leitura_id DESC LIMIT 1", (sensor,),
    ).fetchone()
    inicio_dia = datetime.combine(agora.astimezone(FUSO).date(), time.min, tzinfo=FUSO)
    fim_dia = inicio_dia + timedelta(days=1)
    menor_distancia = conn.execute(
        "SELECT MIN(distancia_cm) FROM leituras_sensor "
        "WHERE sensor_id = %s AND ts_utc >= %s AND ts_utc < %s",
        (sensor, inicio_dia, fim_dia),
    ).fetchone()[0]
    return ultima, menor_distancia


def idade_leitura(timestamp, agora):
    return max(0, (agora - timestamp).total_seconds())


def tempo_decorrido(segundos):
    segundos = int(segundos)
    if segundos < 60:
        return f"{segundos} s"
    if segundos < 3600:
        return f"{segundos // 60} min {segundos % 60} s"
    if segundos < 86400:
        return f"{segundos // 3600} h {(segundos % 3600) // 60} min"
    return f"{segundos // 86400} d {(segundos % 86400) // 3600} h"


def nivel_agua_cm(distancia_cm, altura_sensor_cm):
    """Sensor apontado para baixo: quanto menor a distancia, mais alta a agua."""
    return max(0.0, float(altura_sensor_cm) - float(distancia_cm))


def nivel_risco(nivel_cm, altura_sensor_cm, limites_pct=(25, 50, 75)):
    """0 Normal, 1 Atencao, 2 Alerta, 3 Critico, pela fracao da altura ocupada pela agua."""
    pct = 100 * nivel_cm / altura_sensor_cm if altura_sensor_cm > 0 else 0
    return sum(pct >= l for l in limites_pct)


def rotulo_nivel(nivel):
    if nivel is None:
        return "—"
    nome, icone = NIVEIS[int(nivel)]
    return f"{icone} {nome}"


def semaforo(ok):
    """🟢 ok, 🔴 fora, ⚪ desconhecido."""
    return "⚪" if ok is None else ("🟢" if ok else "🔴")


def cenario_do_modelo(nome_modelo):
    return "B" if (nome_modelo or "").endswith("_cenario_B") else "A"


def nivel_da_foto(foto, agora):
    """Nivel 0-3 da foto mais recente (mesma regra da API); None se nao ha foto classificada e recente."""
    if foto is None or foto["classe"] is None:
        return None
    if (agora - foto["timestamp"]).total_seconds() > fusao.IDADE_MAX_FOTO_S:
        return None
    return fusao.nivel_foto(foto["classe"], foto["confianca"])


def rotulo_classe(classe):
    return classificador.CLASSES[classe][1] if classe in classificador.CLASSES else str(classe)


def tabela_relacao(nivel_cm, nivel_sensor, idade_s, foto, nivel_foto, risco, nivel_final, origens):
    """Sensor x imagem x modelo do ponto monitorado (a relacao pedida pelo Projeto 6)."""
    sensor = ("sem leitura" if nivel_cm is None else
              f"{nivel_cm:.1f} cm de água · há {tempo_decorrido(idade_s)}" + ("" if nivel_sensor is not None else " (desatualizada)"))
    imagem = ("sem foto" if foto is None else
              "aguardando classificação" if foto["classe"] is None else
              f"{rotulo_classe(foto['classe'])} ({100 * (foto['confianca'] or 0):.0f}%)" + ("" if nivel_foto is not None else " (antiga)"))
    modelo = "sem previsão" if risco is None else f"probabilidade {100 * risco['probabilidade']:.2f}%"
    return pd.DataFrame([
        {"Fonte": "Sensor ultrassônico", "O que mostra": sensor, "Nível": rotulo_nivel(nivel_sensor)},
        {"Fonte": "Imagem (ESP32-CAM)", "O que mostra": imagem, "Nível": rotulo_nivel(nivel_foto)},
        {"Fonte": "Modelo de risco (bairro, hoje)", "O que mostra": modelo,
         "Nível": rotulo_nivel(None if risco is None else risco["nivel_modelo"])},
        {"Fonte": "Nível final (maior)", "O que mostra": "determinado por: " + (", ".join(origens) if origens else "nenhuma fonte indica risco"),
         "Nível": rotulo_nivel(nivel_final)},
    ])


# ------------------------------------------------------------------ interface: abas
def _aviso_fonte(nome, erro):
    st.warning(f"{nome} indisponível no momento ({erro}). As demais informações continuam valendo.")


def aba_ponto(conn, agora, hoje, altura, limites, limites_validos):
    sensores = listar_sensores(conn)
    if not sensores:
        st.info("Aguardando a primeira leitura de um sensor.")
        return
    sensor = st.selectbox("Sensor", sensores, key="sensor_selecionado")
    datas = st.columns(2)
    inicio = datas[0].date_input("Data inicial", value=hoje - timedelta(days=6), key="data_inicial")
    fim = datas[1].date_input("Data final", value=hoje, key="data_final")
    if inicio > fim:
        st.warning("A data inicial deve ser anterior ou igual à data final.")
        return
    leituras = carregar_leituras(conn, sensor, inicio, fim)
    ultima, menor_distancia = indicadores_sensor(conn, sensor, agora)
    bairro = fontes.bairro_do_sensor(conn, sensor)
    foto = (fontes.fotos_do_sensor(conn, sensor, 1) or [None])[0]
    nivel_foto = nivel_da_foto(foto, agora)

    cenario_escolhido = (st.session_state.get("execucao_previsao") or ("real", None))[0]
    risco = None
    if bairro:
        try:
            risco = fontes.risco_do_ponto(bairro, hoje, cenario_escolhido)
        except fontes.FonteIndisponivel as erro:
            _aviso_fonte("A API de risco", erro)
    nivel_modelo = None if risco is None else risco["nivel_modelo"]

    nivel = idade = nivel_sensor = None
    c1, c2, c3, c4, c5 = st.columns(5)
    if ultima is not None:
        timestamp, distancia = ultima
        nivel = nivel_agua_cm(distancia, altura)
        nivel_sensor = nivel_risco(nivel, altura, limites)
        idade = idade_leitura(timestamp, agora)
        c1.metric("Nível da água", f"{nivel:.1f} cm")
        c2.metric("Distância medida", f"{distancia:.1f} cm")
        c3.metric("Última leitura", f"há {tempo_decorrido(idade)}")
        if idade > LIMITE_SEM_LEITURA_S:
            st.warning(f"O sensor {sensor} não envia leituras há mais de 10 minutos. Verifique a conexão.")
            nivel_sensor = None
    c4.metric("Máximo de hoje", f"{nivel_agua_cm(menor_distancia, altura):.1f} cm" if menor_distancia is not None else "Sem leituras")
    fundido = None
    if not limites_validos:
        c5.metric("Status do ponto", "Limites inválidos")
    elif nivel_sensor is None:
        c5.metric("Status do ponto", "Sem leitura recente")
    else:
        fundido = fusao.fundir(nivel_modelo, nivel_sensor, nivel_foto)
        c5.metric("Status do ponto", rotulo_nivel(fundido["nivel_final"]),
                  help="Maior nível entre o sensor (limites da barra lateral), a foto e o modelo de risco do bairro.")

    em_alerta = None
    if limites_validos and not leituras.empty:
        em_alerta = int(sum(nivel_risco(nivel_agua_cm(d, altura), altura, limites) >= 2 for d in leituras["distancia_cm"]))
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Leituras em alerta (período)", "—" if em_alerta is None else em_alerta,
              help="Leituras no período com nível Alerta ou Crítico, pelos limites da barra lateral.")
    k2.metric("Bairro monitorado", bairro or "Sem bairro")
    k3.metric("Risco do modelo (hoje)", rotulo_nivel(nivel_modelo) if risco else "Sem previsão",
              help=None if risco is None else f"{risco['modelo']} v{risco['versao']} · cenário {risco['cenario']}")
    k4.metric("Última foto", "Sem foto" if foto is None else ("Aguardando IA" if foto["classe"] is None else rotulo_classe(foto["classe"])))

    esq, dir_ = st.columns([3, 2])
    with esq:
        st.subheader("Nível da água ao longo do tempo")
        if not leituras.empty:
            serie = leituras.copy()
            serie["nível da água (cm)"] = [nivel_agua_cm(d, altura) for d in serie["distancia_cm"]]
            st.line_chart(serie.set_index("timestamp")[["nível da água (cm)"]])
            st.caption(f"Sensor {sensor} · {len(leituras)} leituras no período · "
                       f"nível = altura do sensor ({altura:.0f} cm) − distância medida")
        else:
            st.info("Nenhuma leitura para este sensor no período selecionado.")
    with dir_:
        st.subheader("Última foto")
        if foto is None:
            st.info("Nenhuma foto recebida deste sensor ainda.")
        else:
            arquivo = PASTA_DADOS / foto["caminho"]
            horario = foto["timestamp"].astimezone(FUSO)
            if arquivo.exists():
                st.image(str(arquivo), width=360, caption=f"{sensor} · {horario:%d/%m %H:%M:%S}")
            else:
                st.caption(f"Arquivo da foto não encontrado no volume ({foto['caminho']}).")
            if foto["classe"] is None:
                st.caption("Aguardando a classificação (a DAG pluvia_ingestao classifica a cada 15 min).")
            else:
                st.markdown(f"**Classificação:** {rotulo_classe(foto['classe'])} ({100 * float(foto['confianca'] or 0):.0f}% de confiança)")

    st.subheader("Relação entre sensor, imagem e modelo")
    if limites_validos:
        origens = fundido["origens"] if fundido else []
        st.dataframe(tabela_relacao(nivel, nivel_sensor, idade, foto, nivel_foto, risco,
                                    fundido["nivel_final"] if fundido else None, origens),
                     hide_index=True)
        if risco is not None:
            st.caption(f"A API, com os limiares em cm do servidor, calcula o nível final {rotulo_nivel(risco['nivel_final'])} "
                       f"(sensor: {risco['sensor_status']}). O painel usa os limites da barra lateral.")
    coords = fontes.coordenadas_bairros(conn)
    ponto = coords[coords["bairro"] == bairro] if bairro else coords.iloc[0:0]
    if not ponto.empty:
        st.caption(f"Ponto monitorado: bairro {bairro} ({ponto.iloc[0]['lat']:.4f}, {ponto.iloc[0]['lon']:.4f}) — centro do bairro.")
        st.map(ponto[["lat", "lon"]], size=300, zoom=13)

    recentes = fontes.fotos_do_sensor(conn, sensor, 6)
    if len(recentes) > 1:
        st.subheader("Fotos recentes e classificação")
        cols = st.columns(len(recentes))
        for col, f in zip(cols, recentes):
            arquivo = PASTA_DADOS / f["caminho"]
            if arquivo.exists():
                col.image(str(arquivo), width=180)
            texto = "aguardando IA" if f["classe"] is None else f"{rotulo_classe(f['classe'])} ({100 * float(f['confianca'] or 0):.0f}%)"
            col.caption(f"{f['timestamp'].astimezone(FUSO):%H:%M:%S} · {texto}")


def aba_risco(conn, agora, hoje):
    st.subheader("Previsão de risco por bairro")
    dia = st.date_input("Data da previsão", value=hoje, key="data_previsao")
    execucoes = fontes.execucoes_de_previsao(conn, dia)
    if not execucoes:
        st.info("Ainda não há previsão para esta data. A DAG pluvia_inferencia gera a de hoje de hora em hora.")
        return
    opcoes = [(c, m) for c, m, _ in execucoes]
    cenario, modelo = st.selectbox("Cenário e modelo", opcoes, key="execucao_previsao",
                                   format_func=lambda o: f"{o[0]} · {o[1]}")
    if cenario != "real":
        st.warning(f"Cenário simulado ({cenario}): a chuva foi substituída para a demonstração. Não é uma previsão do tempo real.")
    previsoes = fontes.previsoes_do_dia(conn, dia, cenario, modelo)
    if previsoes.empty:
        st.info("Sem previsões para esta combinação.")
        return
    contagem = previsoes["nivel"].value_counts()
    colunas = st.columns(5)
    for nivel, coluna in zip(range(4), colunas):
        coluna.metric(rotulo_nivel(nivel), int(contagem.get(nivel, 0)))
    gerada = previsoes["gerada_em"].max()
    colunas[4].metric("Gerada há", tempo_decorrido(idade_leitura(gerada, agora)),
                      help=f"{modelo} v{previsoes['versao'].iloc[0]}")
    alertas = int((previsoes["nivel"] >= 2).sum())
    st.metric("Bairros em alerta (nível Alerta ou Crítico)", alertas)

    coords = fontes.coordenadas_bairros(conn)
    mapa = previsoes.merge(coords, on="bairro")
    esq, dir_ = st.columns([3, 2])
    with esq:
        if mapa.empty:
            st.info("Sem coordenadas dos bairros para desenhar o mapa.")
        else:
            mapa = mapa.assign(cor=mapa["nivel"].map(COR_MAPA), tamanho=mapa["nivel"].map(TAMANHO_MAPA))
            st.map(mapa[["lat", "lon", "cor", "tamanho"]], latitude="lat", longitude="lon", color="cor", size="tamanho")
            st.caption("Cor = nível de risco: verde normal, amarelo atenção, laranja alerta, vermelho crítico. "
                       f"{len(previsoes) - len(mapa)} bairro(s) sem coordenada ficam só na tabela.")
    with dir_:
        tabela = previsoes.sort_values("probabilidade", ascending=False)
        st.dataframe(pd.DataFrame({"Bairro": tabela["bairro"], "Nível": [rotulo_nivel(n) for n in tabela["nivel"]],
                                   "Probabilidade (%)": (100 * tabela["probabilidade"]).round(3)}),
                     hide_index=True, height=380)

    st.subheader("Histórico das previsões gravadas pela DAG")
    bairros = sorted(previsoes["bairro"])
    padrao = bairros.index(st.session_state.get("bairro_historico")) if st.session_state.get("bairro_historico") in bairros else 0
    bairro = st.selectbox("Bairro", bairros, index=padrao, key="bairro_historico")
    historico = fontes.historico_previsoes(conn, bairro, cenario, modelo)
    if historico.empty:
        st.info("Sem histórico para este bairro nos últimos 7 dias.")
    else:
        st.line_chart(historico.set_index("gerada_em")[["probabilidade"]])
        st.caption(f"{len(historico)} previsões de {bairro} nos últimos 7 dias · cada ponto é uma execução da DAG.")


def aba_modelo():
    st.subheader("Modelo em produção")
    atual = cenario_do_modelo((st.session_state.get("execucao_previsao") or (None, None))[1])
    cenario = st.selectbox("Cenário do modelo", ["B", "A"], index=["B", "A"].index(atual), key="cenario_modelo",
                           format_func=lambda c: {"A": "A · usa a chuva do dia", "B": "B · só acumulados de chuva (usado pela DAG)"}[c])
    try:
        dados = fontes.metricas_modelo(cenario)
    except fontes.FonteIndisponivel as erro:
        _aviso_fonte("A API de métricas", erro)
        dados = None
    if dados:
        m = dados["metricas"]
        c = st.columns(4)
        c[0].metric("Modelo", dados["modelo"], help=f"alias {dados['alias']}")
        c[1].metric("Versão em produção", dados["versao"])
        c[2].metric("PR-AUC", f"{m['pr_auc']:.3f}", help=f"taxa base (acaso): {m['taxa_base']:.4f}")
        c[3].metric("ROC-AUC", f"{m['roc_auc']:.3f}")
        c = st.columns(3)
        c[0].metric("Recall no top 1%", f"{100 * m['recall_top1']:.1f}%")
        c[1].metric("Precisão no top 1%", f"{100 * m['precisao_top1']:.1f}%")
        c[2].metric("F1 no top 1%", f"{m['f1_top1']:.3f}")
        st.caption("Evento raro (cerca de 0,07% dos dias-bairro): por isso PR-AUC e recall nos 1% de maior risco, não acurácia. "
                   "Métricas da validação leave-one-year-out, 2014–2021.")

    st.subheader("Matriz de confusão por nível de risco")
    try:
        niveis = fontes.tabela_niveis(cenario)
        niveis["nivel"] = [rotulo_nivel(n) for n in niveis["nivel"]]
        st.dataframe(niveis.rename(columns={"nivel": "Nível previsto", "linhas": "Dias-bairro", "eventos": "Alagamentos reais",
                                            "taxa_%": "Taxa de alagamento (%)", "% dos eventos": "% dos alagamentos"}),
                     hide_index=True)
        st.caption("Previsões fora da amostra (cada ano previsto por um modelo que não o viu): quanto mais alto o nível, mais alagamentos reais.")
    except fontes.FonteIndisponivel:
        st.info(f"A tabela por nível só foi gerada pelo notebook para o cenário A; não há versão do cenário {cenario} no MLflow.")

    try:
        por_ano = fontes.metricas_por_ano(cenario)
        st.subheader("Estabilidade: PR-AUC por ano")
        st.bar_chart(por_ano.set_index("ano")[["pr_auc"]])
        st.caption("Anos com poucos alagamentos (coluna positivos) têm métrica instável.")
        st.dataframe(por_ano[["ano", "pr_auc", "roc_auc", "recall_top1", "positivos"]], hide_index=True)
    except fontes.FonteIndisponivel as erro:
        _aviso_fonte("O MLflow", erro)

    with st.expander("Importância das variáveis e painel de validação"):
        try:
            if dados:
                st.image(fontes.importancia_variaveis(dados["run_id_metricas"]), caption="Importância das variáveis (permutação)")
            st.image(fontes.painel_validacao(cenario), caption=f"Painel de validação do cenário {cenario}")
        except (fontes.FonteIndisponivel, OSError):       # OSError: bytes que nao sao uma imagem valida
            st.info("Figuras indisponíveis no MLflow.")


def aba_sistema(conn, agora):
    st.subheader("Monitoramento do sistema")
    ultima = None
    if conn is not None:
        try:
            ultima = fontes.ultima_leitura_geral(conn)
        except psycopg.Error:
            conn = None
    sensor_vivo = None if ultima is None else idade_leitura(ultima[1], agora) <= LIMITE_SEM_LEITURA_S
    if conn is not None and ultima is None:
        st.info("Nenhuma leitura de sensor no banco ainda.")
    elif ultima is not None and not sensor_vivo:
        st.error(f"🔴 Nenhuma mensagem do sensor {ultima[0]} há {tempo_decorrido(idade_leitura(ultima[1], agora))} "
                 "(mais de 10 min). Verifique o sensor, o Wi-Fi, o broker e o coletor.")

    try:
        saude = fontes.saude_api()
        api_ok = saude["status"] == "ok"
    except fontes.FonteIndisponivel:
        saude, api_ok = None, False
    try:
        mlflow_ok = fontes.mlflow_ok()
    except fontes.FonteIndisponivel:
        mlflow_ok = False
    try:
        airflow_status, _ = fontes.airflow_saude()
        airflow_ok = airflow_status == "healthy"
    except fontes.FonteIndisponivel:
        airflow_ok = False

    servicos = [
        ("PostgreSQL", conn is not None, "banco de leituras e previsões"),
        ("Broker MQTT", fontes.broker_ok(), "Mosquitto"),
        ("Coletor e sensor", sensor_vivo, "última mensagem" + ("" if ultima is None else f" há {tempo_decorrido(idade_leitura(ultima[1], agora))}")),
        ("API", api_ok, "FastAPI" if saude is None else f"banco {saude['banco']} · broker {saude['broker']} · mlflow {saude['mlflow']} · modelo {saude['modelo']}"),
        ("MLflow", mlflow_ok, "experimentos e registro do modelo"),
        ("Airflow", airflow_ok, "agendador das DAGs"),
    ]
    colunas = st.columns(len(servicos))
    for coluna, (nome, ok, detalhe) in zip(colunas, servicos):
        coluna.metric(nome, f"{semaforo(ok)} {'ok' if ok else 'sem dados' if ok is None else 'fora'}", help=detalhe)
    if ultima is not None:
        st.metric("Última mensagem recebida", f"há {tempo_decorrido(idade_leitura(ultima[1], agora))}", help=f"sensor {ultima[0]}")

    st.subheader("DAGs do Airflow")
    try:
        linhas = []
        for d in fontes.execucoes_dags():
            sucesso = d["ultimo_sucesso"]
            idade = None if sucesso is None else (agora - sucesso).total_seconds()
            linhas.append({"DAG": d["dag"], "Ativa": "—" if d["pausada"] is None else ("⏸️ pausada" if d["pausada"] else "▶️ ativa"),
                           "Última execução": d["ultimo_estado"] or "nunca rodou",
                           "Último sucesso": "—" if idade is None else f"há {tempo_decorrido(idade)}"})
        st.dataframe(pd.DataFrame(linhas), hide_index=True)
    except fontes.FonteIndisponivel as erro:
        _aviso_fonte("O Airflow", erro)


# ------------------------------------------------------------------ interface
def main():
    st.set_page_config(page_title="PLUVIA", page_icon="🌧️", layout="wide")
    st.title("🌧️ PLUVIA — monitoramento do ponto crítico")

    with st.sidebar:
        st.header("Configuração do ponto")
        altura = st.number_input("Altura do sensor até o fundo seco (cm)", 5.0, 400.0, 30.0, 1.0,
                                 help="Distância medida pelo sensor quando não há água.")
        atencao = st.slider("Atenção a partir de (% da altura)", 0, 100, 25)
        alerta = st.slider("Alerta a partir de (% da altura)", 0, 100, 50)
        critico = st.slider("Crítico a partir de (% da altura)", 0, 100, 75)
        limites = (atencao, alerta, critico)
        limites_validos = atencao < alerta < critico
        if not limites_validos:
            st.error("Configure os limites em ordem crescente: atenção, alerta e crítico.")
        st.caption("Os limites valem para o status do ponto neste painel. A API usa os seus próprios limiares em cm.")

    @st.fragment(run_every=5)
    def painel():
        agora = datetime.now(timezone.utc)
        hoje = agora.astimezone(FUSO).date()
        try:
            conn = conectar_banco()
        except (psycopg.Error, ValueError):
            conn = None
        try:
            abas = st.tabs(["📍 Ponto monitorado", "🗺️ Risco por bairro", "📊 Modelo", "🩺 Sistema"])
            for aba, funcao, args in ((abas[0], aba_ponto, (agora, hoje, altura, limites, limites_validos)),
                                      (abas[1], aba_risco, (agora, hoje))):
                with aba:
                    if conn is None:
                        st.error(MSG_BANCO)
                        continue
                    try:
                        funcao(conn, *args)
                    except psycopg.Error:
                        st.error(MSG_BANCO)
            with abas[2]:
                aba_modelo()
            with abas[3]:
                aba_sistema(conn, agora)
        finally:
            if conn is not None:
                conn.close()

    painel()


if __name__ == "__main__":
    main()
