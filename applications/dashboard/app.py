"""Dashboard do PLUVIA: monitoramento de sensores, imagens e metricas do modelo."""

import csv
import os
import json
import sys
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from urllib.request import urlopen
from urllib.parse import urlencode
from urllib.error import URLError

import pandas as pd
import psycopg
import streamlit as st

import classificador

RAIZ = Path(__file__).resolve().parents[2]
PASTA_IMAGENS = RAIZ / "data" / "imagens"
ARQ_ANALISES = RAIZ / "data" / "analises_imagens.csv"
PASTA_DADOS = RAIZ / "data"                  # fotos_sensor.caminho e relativo a esta pasta
sys.path.insert(0, str(RAIZ / "src"))        # fusao.py: a mesma regra de fusao que a API usa

import fontes
import fusao
import validacao

COLS_ANALISE = [
    "arquivo",
    "sensor",
    "timestamp",
    "classe",
    "rotulo",
    "confianca",
    "nivel_minimo"
]

FUSO = ZoneInfo("America/Recife")
LIMITE_SEM_LEITURA_S = 600

API_URL = os.environ.get(
    "PLUVIA_API_URL", "http://api:8000"
).rstrip("/")

NIVEIS = {
    0: ("Normal", "🟢"),
    1: ("Atencao", "🟡"),
    2: ("Alerta", "🟠"),
    3: ("Critico", "🔴")
}


def conectar_banco():
    url = os.environ.get("PLUVIA_DB_URL")

    if not url:
        raise ValueError(
            "Configure PLUVIA_DB_URL para consultar as leituras"
        )

    return psycopg.connect(url, connect_timeout=3)


def listar_sensores(conn):
    return [
        linha[0]
        for linha in conn.execute(
            "SELECT DISTINCT sensor_id FROM leituras_sensor ORDER BY sensor_id"
        ).fetchall()
    ]


def carregar_leituras(conn, sensor, inicio, fim):
    inicio_ts = datetime.combine(
        inicio, time.min, tzinfo=FUSO
    )

    fim_ts = datetime.combine(
        fim + timedelta(days=1),
        time.min,
        tzinfo=FUSO
    )

    linhas = conn.execute(
        "SELECT ts_utc, sensor_id, distancia_cm FROM leituras_sensor "
        "WHERE sensor_id = %s AND ts_utc >= %s AND ts_utc < %s "
        "ORDER BY ts_utc, leitura_id",
        (sensor, inicio_ts, fim_ts),
    ).fetchall()

    df = pd.DataFrame(
        linhas,
        columns=["timestamp", "sensor_id", "distancia_cm"]
    )

    df["timestamp"] = pd.to_datetime(
        df["timestamp"], errors="coerce", utc=True
    ).dt.tz_convert(FUSO)

    df["distancia_cm"] = pd.to_numeric(
        df["distancia_cm"], errors="coerce"
    )

    return df.dropna(
        subset=["timestamp", "distancia_cm"]
    ).sort_values("timestamp")


def indicadores_sensor(conn, sensor, agora):
    ultima = conn.execute(
        "SELECT ts_utc, distancia_cm FROM leituras_sensor "
        "WHERE sensor_id = %s "
        "ORDER BY ts_utc DESC, leitura_id DESC LIMIT 1",
        (sensor,),
    ).fetchone()

    inicio_dia = datetime.combine(
        agora.astimezone(FUSO).date(),
        time.min,
        tzinfo=FUSO
    )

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
    return max(
        0.0,
        float(altura_sensor_cm) - float(distancia_cm)
    )


def nivel_risco(
    nivel_cm,
    altura_sensor_cm,
    limites_pct=(25, 50, 75)
):
    pct = (
        100 * nivel_cm / altura_sensor_cm
        if altura_sensor_cm > 0 else 0
    )

    return sum(pct >= l for l in limites_pct)


def listar_fotos(pasta=PASTA_IMAGENS):
    fotos = []

    for arq in Path(pasta).glob("*/*.jpg"):
        try:
            ts = datetime.strptime(
                arq.stem, "%Y%m%d_%H%M%S_%f"
            )

        except ValueError:
            ts = datetime.fromtimestamp(
                arq.stat().st_mtime
            )

        fotos.append({
            "arquivo": str(arq.relative_to(RAIZ)),
            "sensor": arq.parent.name,
            "timestamp": ts,
            "caminho": arq
        })

    return sorted(
        fotos, key=lambda f: f["timestamp"]
    )


def carregar_analises(caminho=ARQ_ANALISES):
    if not Path(caminho).exists():
        return pd.DataFrame(columns=COLS_ANALISE)

    return pd.read_csv(caminho)


def analisar_novas(fotos, caminho=ARQ_ANALISES, limite=5):
    feitas = set(carregar_analises(caminho)["arquivo"])

    novas = [
        f for f in fotos
        if f["arquivo"] not in feitas
    ][-limite:]

    if not novas:
        return 0

    Path(caminho).parent.mkdir(
        parents=True, exist_ok=True
    )

    novo_arquivo = not Path(caminho).exists()
    n = 0

    with open(
        caminho, "a", newline="", encoding="utf-8"
    ) as f:
        w = csv.writer(f)

        if novo_arquivo:
            w.writerow(COLS_ANALISE)

        for foto in novas:
            r = classificador.classificar(foto["caminho"])

            if r is None:
                break

            w.writerow([
                foto["arquivo"],
                foto["sensor"],
                foto["timestamp"].isoformat(timespec="seconds"),
                r["classe"],
                r["rotulo"],
                r["confianca"],
                r["nivel_minimo"]
            ])

            n += 1

    return n


def status_geral(nivel_sensor, nivel_imagem):
    return max(nivel_sensor, nivel_imagem or 0)


def nivel_imagem_recente(fotos, analises, camera, agora):
    fotos_camera = [
        foto for foto in fotos
        if foto["sensor"] == camera
    ]

    if not fotos_camera or analises.empty:
        return 0, None

    foto = fotos_camera[-1]

    correspondentes = analises[
        analises["arquivo"] == foto["arquivo"]
    ]

    if correspondentes.empty:
        return 0, None

    analise = correspondentes.iloc[-1]
    idade = (agora - foto["timestamp"]).total_seconds()

    nivel = (
        int(analise["nivel_minimo"])
        if 0 <= idade <= LIMITE_SEM_LEITURA_S else 0
    )

    return nivel, analise


@st.cache_data(ttl=60, show_spinner=False)
def consultar_metricas():
    with urlopen(
        f"{API_URL}/metricas", timeout=10
    ) as resposta:
        return json.load(resposta)


@st.cache_data(ttl=60, show_spinner=False)
def consultar_painel(versao, run_id):
    params = urlencode({
        "versao": versao,
        "run_id": run_id
    })

    with urlopen(
        f"{API_URL}/metricas/painel?{params}",
        timeout=15
    ) as resposta:
        return resposta.read()


def exibir_metricas():
    st.subheader("Desempenho do modelo de risco")

    try:
        dados = consultar_metricas()
        metricas = dados["metricas"]

        if not dados.get("metricas_vinculadas_ao_modelo"):
            st.warning(
                "As métricas ainda não estão vinculadas ao modelo ativo."
            )
            return

        st.caption(
            f"Modelo: {dados['modelo']} | "
            f"Versão: {dados['versao']} | "
            f"Alias: {dados['alias']}"
        )

        colunas = st.columns(4)

        for col, chave, titulo, formato in zip(
            colunas,
            (
                "pr_auc",
                "roc_auc",
                "recall_top1",
                "recall_top5"
            ),
            (
                "PR-AUC",
                "ROC-AUC",
                "Recall top 1%",
                "Recall top 5%"
            ),
            (
                ".3f",
                ".3f",
                ".2%",
                ".2%"
            )
        ):
            valor = metricas.get(chave)

            col.metric(
                titulo,
                format(valor, formato)
                if valor is not None else "Indisponível"
            )

        st.caption(
            "Métricas de validação histórica, "
            "não de desempenho em tempo real."
        )

    except (URLError, OSError, ValueError, KeyError, TypeError):
        st.warning(
            "Não foi possível consultar as métricas do modelo na API."
        )
        return

    try:
        imagem = consultar_painel(
            dados["versao"],
            dados["run_id_metricas"]
        )

        st.image(
            imagem,
            caption=(
                "Painel de validação: matriz de confusão, "
                "curvas ROC e PR e risco por decil."
            ),
            use_container_width=True
        )

    except (URLError, OSError, ValueError, KeyError):
        st.warning(
            "Painel de avaliação indisponível. "
            "Atualize a página para tentar novamente."
        )


# ------------------------------------------------------------------ integracao com o pipeline de ML (acrescimo)
# Tudo daqui ate main() e novo e le o banco, a API, o MLflow, o Airflow e o broker. O painel original, acima, segue igual.
MSG_BANCO = "Não foi possível consultar o PostgreSQL. Verifique a conexão e PLUVIA_DB_URL."
COR_MAPA = {0: "#2ecc71", 1: "#f1c40f", 2: "#e67e22", 3: "#e74c3c"}
TAMANHO_MAPA = {0: 150, 1: 250, 2: 400, 3: 600}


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
    """Nivel 0-3 da foto mais recente do banco (mesma regra da API); None se nao ha foto classificada e recente."""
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


def _aviso_fonte(nome, erro):
    st.warning(f"{nome} indisponível no momento ({erro}). As demais informações continuam valendo.")


def executar_com_banco(funcao, *args, exigir_banco=True):
    """Abre uma conexao, chama funcao(conn, *args) e mostra mensagem (em vez de erro de tela) se o banco falhar."""
    try:
        conn = conectar_banco()
    except (psycopg.Error, ValueError):
        conn = None
    try:
        if conn is None and exigir_banco:
            st.error(MSG_BANCO)
            return
        try:
            funcao(conn, *args)
        except psycopg.Error:
            st.error(MSG_BANCO)
    finally:
        if conn is not None:
            conn.close()


def secao_integracao(conn, agora, hoje, altura, limites, limites_validos):
    """Sensor + foto classificada pela DAG + modelo do bairro, juntos. Usa o sensor e as datas dos seletores do painel."""
    st.subheader("Integração com o pipeline de ML: sensor, foto e modelo")
    sensor = st.session_state.get("sensor_selecionado")
    if not sensor:
        st.info("Aguardando a primeira leitura de um sensor.")
        return
    inicio = st.session_state.get("data_inicial", hoje - timedelta(days=6))
    fim = st.session_state.get("data_final", hoje)
    leituras = carregar_leituras(conn, sensor, inicio, fim) if inicio <= fim else pd.DataFrame(columns=["distancia_cm"])
    ultima, _ = indicadores_sensor(conn, sensor, agora)
    bairro = fontes.bairro_do_sensor(conn, sensor)
    foto = (fontes.fotos_do_sensor(conn, sensor, 1) or [None])[0]
    nivel_foto = nivel_da_foto(foto, agora)

    cenario_escolhido, modelo_escolhido = st.session_state.get("execucao_previsao") or ("real", None)
    risco = None
    if bairro:
        try:
            # o mesmo modelo da aba de risco: sem isso, um disparo manual do modelo A trocaria o card ate a proxima execucao
            risco = fontes.risco_do_ponto(bairro, hoje, cenario_escolhido,
                                          None if modelo_escolhido is None else cenario_do_modelo(modelo_escolhido))
        except fontes.FonteIndisponivel as erro:
            _aviso_fonte("A API de risco", erro)
    nivel_modelo = None if risco is None else risco["nivel_modelo"]

    nivel = idade = nivel_sensor = None
    if ultima is not None:
        timestamp, distancia = ultima
        nivel = nivel_agua_cm(distancia, altura)
        nivel_sensor = nivel_risco(nivel, altura, limites)
        idade = idade_leitura(timestamp, agora)
        if idade > LIMITE_SEM_LEITURA_S:
            nivel_sensor = None

    fundido = None
    if limites_validos and nivel_sensor is not None:
        fundido = fusao.fundir(nivel_modelo, nivel_sensor, nivel_foto)
    em_alerta = None
    if limites_validos and not leituras.empty:
        em_alerta = int(sum(nivel_risco(nivel_agua_cm(d, altura), altura, limites) >= 2 for d in leituras["distancia_cm"]))

    k = st.columns(5)
    k[0].metric("Status integrado",
                "Limites inválidos" if not limites_validos else "Sem leitura recente" if nivel_sensor is None else rotulo_nivel(fundido["nivel_final"]),
                help="Maior nível entre o sensor (limites da barra lateral), a foto classificada pela DAG e o modelo de risco do bairro.")
    k[1].metric("Leituras em alerta (período)", "—" if em_alerta is None else em_alerta,
                help="Leituras no período com nível Alerta ou Crítico, pelos limites da barra lateral.")
    k[2].metric("Bairro monitorado", bairro or "Sem bairro")
    k[3].metric("Risco do modelo (hoje)", rotulo_nivel(nivel_modelo) if risco else "Sem previsão",
                help=None if risco is None else f"{risco['modelo']} v{risco['versao']} · cenário {risco['cenario']}")
    k[4].metric("Foto classificada pela DAG", "Sem foto" if foto is None else ("Aguardando IA" if foto["classe"] is None else rotulo_classe(foto["classe"])))

    esq, dir_ = st.columns([2, 3])
    with esq:
        st.markdown("**Última foto (classificação da DAG de ingestão)**")
        if foto is None:
            st.info("Nenhuma foto recebida deste sensor ainda.")
        else:
            arquivo = PASTA_DADOS / foto["caminho"]
            if arquivo.exists():
                st.image(str(arquivo), width=300, caption=f"{sensor} · {foto['timestamp'].astimezone(FUSO):%d/%m %H:%M:%S}")
            else:
                st.caption(f"Arquivo da foto não encontrado no volume ({foto['caminho']}).")
            if foto["classe"] is None:
                st.caption("Aguardando a classificação (a DAG pluvia_ingestao classifica a cada 15 min).")
            else:
                st.markdown(f"**Classificação:** {rotulo_classe(foto['classe'])} ({100 * float(foto['confianca'] or 0):.0f}% de confiança)")
    with dir_:
        st.markdown("**Relação entre sensor, imagem e modelo**")
        if limites_validos:
            st.dataframe(tabela_relacao(nivel, nivel_sensor, idade, foto, nivel_foto, risco,
                                        fundido["nivel_final"] if fundido else None, fundido["origens"] if fundido else []),
                         hide_index=True)
            if risco is not None:
                st.caption(f"A API, com os limites padrão (25/50/75% da altura do sensor), calcula o nível final {rotulo_nivel(risco['nivel_final'])} "
                           f"(sensor: {risco['sensor_status']}). Este painel usa os limites da barra lateral.")
    coords = fontes.coordenadas_bairros(conn)
    ponto = coords[coords["bairro"] == bairro] if bairro else coords.iloc[0:0]
    if not ponto.empty:
        st.caption(f"Ponto monitorado: bairro {bairro} ({ponto.iloc[0]['lat']:.4f}, {ponto.iloc[0]['lon']:.4f}), centro do bairro.")
        st.map(ponto[["lat", "lon"]], size=300, zoom=13)


def secao_risco(conn, agora, hoje):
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
    colunas[4].metric("Gerada há", tempo_decorrido(idade_leitura(gerada, agora)), help=f"{modelo} v{previsoes['versao'].iloc[0]}")
    st.metric("Bairros em alerta (nível Alerta ou Crítico)", int((previsoes["nivel"] >= 2).sum()))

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


def secao_validacao(conn, agora):
    """Validacao cruzada: o que o modelo previu contra o que o sensor e a foto mediram (dados_campo_dia, DAG pluvia_preparacao)."""
    st.subheader("Validação cruzada: previsão × sensor × foto")
    st.caption("O sensor não treina o modelo (não há histórico), mas pode desmenti-lo. Cada marca é uma pista, não um veredito: "
               "o sensor cobre um ponto e o modelo, o bairro inteiro.")
    df = fontes.dados_campo(conn, 14)
    if df.empty:
        st.info("Ainda não há dados de campo. A DAG pluvia_preparacao os gera de hora em hora a partir do sensor, das fotos e das previsões.")
        return
    marcas = ["modelo_subestimou", "alarme_sem_confirmacao", "foto_sensor_divergem"]
    k = st.columns(4)
    k[0].metric("Dias de campo avaliados", len(df), help="Sensor x dia com leitura ou foto nos últimos 14 dias.")
    k[1].metric("Modelo subestimou", int((df["modelo_subestimou"] == True).sum()), help="O sensor ficou 2 níveis ou mais acima do que o modelo previu.")
    k[2].metric("Alarme sem confirmação", int((df["alarme_sem_confirmacao"] == True).sum()), help="O modelo previu Alerta ou Crítico e o sensor ficou em Normal.")
    k[3].metric("Foto e ultrassom divergem", int((df["foto_sensor_divergem"] == True).sum()), help="Foto e sensor a 2 níveis ou mais de distância: um deles pode estar errado.")

    def texto_marcas(linha):
        m = {c: (None if pd.isna(linha[c]) else bool(linha[c])) for c in marcas}
        return " · ".join(f"⚠️ {t}" for c, t in zip(marcas, ("modelo subestimou", "alarme sem confirmação", "foto × ultrassom divergem")) if m[c]) or "—"

    def nivel(valor):
        return rotulo_nivel(None if pd.isna(valor) else valor)

    st.dataframe(pd.DataFrame({
        "Dia": [d.strftime("%d/%m") for d in df["dia"]], "Sensor": df["sensor_id"], "Bairro": df["bairro"].fillna("—"),
        "Nível do sensor": [nivel(v) for v in df["nivel_sensor"]], "Nível do modelo": [nivel(v) for v in df["nivel_modelo"]],
        "Nível da foto": [nivel(v) for v in df["nivel_foto"]], "Divergências": [texto_marcas(l) for _, l in df.iterrows()]}),
        hide_index=True)
    por_dia = df.groupby("dia")[["nivel_sensor", "nivel_modelo"]].max().astype(float).sort_index()
    st.line_chart(por_dia.rename(columns={"nivel_sensor": "sensor", "nivel_modelo": "modelo"}))
    st.caption("Maior nível do dia (0 a 3) medido pelo sensor e previsto pelo modelo.")

    detalhes = []
    for _, l in df.iterrows():
        m = {c: (None if pd.isna(l[c]) else bool(l[c])) for c in marcas}
        n = {c: None if pd.isna(l[c]) else int(l[c]) for c in ("nivel_sensor", "nivel_modelo", "nivel_foto")}
        detalhes += [f"**{l['dia']:%d/%m} · {l['sensor_id']}:** {f}" for f in validacao.explicar(m, n["nivel_sensor"], n["nivel_modelo"], n["nivel_foto"])]
    if detalhes:
        with st.expander(f"O que cada divergência quer dizer ({len(detalhes)})"):
            for d in detalhes:
                st.markdown(d)


def secao_modelo_extra():
    """Complementa as metricas do painel original com o modelo usado na previsao de hoje (cenario B) e o MLflow."""
    st.subheader("Modelo usado nas previsões de hoje")
    selecao = st.session_state.get("execucao_previsao")
    atual = cenario_do_modelo(selecao[1]) if selecao else "B"      # sem escolha, o modelo que a DAG usa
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
        c[0].metric(f"Modelo (cenário {cenario})", dados["modelo"], help=f"alias {dados['alias']}")
        c[1].metric("Versão em produção", dados["versao"])
        c[2].metric(f"PR-AUC (cenário {cenario})", f"{m['pr_auc']:.3f}", help=f"taxa base (acaso): {m['taxa_base']:.4f}")
        c[3].metric(f"ROC-AUC (cenário {cenario})", f"{m['roc_auc']:.3f}")
        c = st.columns(3)
        c[0].metric(f"Recall no top 1% (cenário {cenario})", f"{100 * m['recall_top1']:.1f}%")
        c[1].metric("Precisão no top 1%", f"{100 * m['precisao_top1']:.1f}%")
        c[2].metric("F1 no top 1%", f"{m['f1_top1']:.3f}")
        st.caption("Evento raro (cerca de 0,07% dos dias-bairro): por isso PR-AUC e recall nos 1% de maior risco, não acurácia. "
                   "Validação leave-one-year-out, 2014–2021.")

    try:
        niveis = fontes.tabela_niveis(cenario)
        niveis = niveis.assign(nivel=[rotulo_nivel(n) for n in niveis["nivel"]])      # copia: nao altera o objeto recebido
        st.markdown("**Eventos por nível de risco**")
        st.dataframe(niveis.rename(columns={"nivel": "Nível previsto", "linhas": "Dias-bairro", "eventos": "Alagamentos reais",
                                            "taxa_%": "Taxa de alagamento (%)", "% dos eventos": "% dos alagamentos"}), hide_index=True)
        st.caption("Previsões fora da amostra (cada ano previsto por um modelo que não o viu): quanto mais alto o nível, mais alagamentos reais.")
    except fontes.FonteIndisponivel:
        st.info(f"A tabela numérica por nível só existe no MLflow para o cenário A. Para o cenário {cenario}, veja a matriz de confusão no painel de validação acima.")

    try:
        por_ano = fontes.metricas_por_ano(cenario)
        st.markdown("**Estabilidade: PR-AUC por ano**")
        st.bar_chart(por_ano.set_index("ano")[["pr_auc"]])
        st.caption("Anos com poucos alagamentos (coluna positivos) têm métrica instável.")
        st.dataframe(por_ano[["ano", "pr_auc", "roc_auc", "recall_top1", "positivos"]], hide_index=True)
    except fontes.FonteIndisponivel as erro:
        _aviso_fonte("O MLflow", erro)

    with st.expander("Importância das variáveis e painel de validação do cenário"):
        for legenda, obter in (("Importância das variáveis (permutação)",
                                lambda: fontes.importancia_variaveis(fontes.run_do_modelo(dados["modelo"] if dados else None))),
                               (f"Painel de validação do cenário {cenario}: matriz de confusão, curvas e erro por ano",
                                lambda: fontes.painel_validacao(cenario))):
            try:
                st.image(obter(), caption=legenda)
            except (fontes.FonteIndisponivel, OSError, TypeError):       # OSError: bytes que nao sao uma imagem valida
                st.info(f"Figura indisponível no MLflow: {legenda.split(':')[0].lower()}.")


def secao_sistema(conn, agora):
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
    for coluna, (nome, ok, detalhe) in zip(st.columns(len(servicos)), servicos):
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


def main():
    st.set_page_config(
        page_title="PLUVIA",
        page_icon="🌧️",
        layout="wide"
    )

    st.title("🌧️ PLUVIA — monitoramento do ponto crítico")

    with st.sidebar:
        st.header("Configuração do ponto")

        altura = st.number_input(
            "Altura do sensor até o fundo seco (cm)",
            5.0, 400.0, 30.0, 1.0,
            help="Distância medida pelo sensor quando não há água."
        )

        atencao = st.slider(
            "Atenção a partir de (% da altura)",
            0, 100, 25
        )

        alerta = st.slider(
            "Alerta a partir de (% da altura)",
            0, 100, 50
        )

        critico = st.slider(
            "Crítico a partir de (% da altura)",
            0, 100, 75
        )

        limites = (atencao, alerta, critico)
        limites_validos = atencao < alerta < critico

        if not limites_validos:
            st.error(
                "Configure os limites em ordem crescente: "
                "atenção, alerta e crítico."
            )

        usar_ia = st.toggle(
            "Analisar fotos com IA (CLIP)",
            value=classificador.disponivel(),
            disabled=not classificador.disponivel()
        )

        if not classificador.disponivel():
            st.caption(
                "IA de imagem não instalada: "
                "veja applications/dashboard/README.md."
            )

    @st.fragment(run_every=5)
    def painel():
        agora = datetime.now(timezone.utc)
        hoje = agora.astimezone(FUSO).date()

        try:
            with conectar_banco() as conn:
                sensores = listar_sensores(conn)

                if not sensores:
                    st.info(
                        "Aguardando a primeira leitura de um sensor."
                    )
                    return

                sensor = st.selectbox(
                    "Sensor",
                    sensores,
                    key="sensor_selecionado"
                )

                datas = st.columns(2)

                inicio = datas[0].date_input(
                    "Data inicial",
                    value=hoje - timedelta(days=6),
                    key="data_inicial"
                )

                fim = datas[1].date_input(
                    "Data final",
                    value=hoje,
                    key="data_final"
                )

                if inicio > fim:
                    st.warning(
                        "A data inicial deve ser anterior "
                        "ou igual à data final."
                    )
                    return

                leituras = carregar_leituras(
                    conn, sensor, inicio, fim
                )

                ultima, menor_distancia = indicadores_sensor(
                    conn, sensor, agora
                )

        except (psycopg.Error, ValueError):
            st.error(
                "Não foi possível consultar o PostgreSQL. "
                "Verifique a conexão e PLUVIA_DB_URL."
            )
            return

        fotos = listar_fotos()
        analises = carregar_analises()

        cameras = sorted({
            foto["sensor"] for foto in fotos
        })

        opcoes_cameras = ["Nenhuma"] + cameras

        padrao = (
            opcoes_cameras.index(sensor)
            if sensor in cameras else 0
        )

        camera = st.selectbox(
            "Câmera associada ao sensor",
            opcoes_cameras,
            index=padrao,
            key=f"camera_{sensor}",
            help=(
                "Escolha explicitamente a câmera deste ponto "
                "quando os identificadores forem diferentes."
            )
        )

        fotos_camera = [
            foto for foto in fotos
            if foto["sensor"] == camera
        ]

        nivel_img, ultima_analise = nivel_imagem_recente(
            fotos, analises, camera, datetime.now()
        )

        c1, c2, c3, c4, c5 = st.columns(5)

        if ultima is None:
            nivel_sensor = None

        else:
            timestamp, distancia = ultima

            nivel = nivel_agua_cm(
                distancia, altura
            )

            nivel_sensor = nivel_risco(
                nivel, altura, limites
            )

            idade = idade_leitura(timestamp, agora)

            c1.metric(
                "Nível da água",
                f"{nivel:.1f} cm"
            )

            c2.metric(
                "Distância medida",
                f"{distancia:.1f} cm"
            )

            c3.metric(
                "Última leitura",
                f"há {tempo_decorrido(idade)}"
            )

            if idade > LIMITE_SEM_LEITURA_S:
                st.warning(
                    f"O sensor {sensor} não envia leituras "
                    "há mais de 10 minutos. Verifique a conexão."
                )

                nivel_sensor = None

        c4.metric(
            "Máximo de hoje",
            f"{nivel_agua_cm(menor_distancia, altura):.1f} cm"
            if menor_distancia is not None
            else "Sem leituras"
        )

        if not limites_validos:
            c5.metric(
                "Status do ponto",
                "Limites inválidos"
            )

        elif nivel_sensor is None:
            c5.metric(
                "Status do ponto",
                "Sem leitura recente"
            )

        else:
            geral = status_geral(
                nivel_sensor, nivel_img
            )

            nome, icone = NIVEIS[geral]

            c5.metric(
                "Status do ponto",
                f"{icone} {nome}",
                help=(
                    "Maior nível entre o sensor e a análise "
                    "da imagem associada ao mesmo identificador."
                )
            )

        esq, dir_ = st.columns([3, 2])

        with esq:
            st.subheader(
                "Nível da água ao longo do tempo"
            )

            if not leituras.empty:
                serie = leituras.copy()

                serie["nível da água (cm)"] = [
                    nivel_agua_cm(d, altura)
                    for d in serie["distancia_cm"]
                ]

                st.line_chart(
                    serie.set_index("timestamp")[
                        ["nível da água (cm)"]
                    ]
                )

                st.caption(
                    f"Sensor {sensor} · "
                    f"{len(leituras)} leituras no período · "
                    f"nível = altura do sensor ({altura:.0f} cm) "
                    "− distância medida"
                )

            else:
                st.info(
                    "Nenhuma leitura para este sensor "
                    "no período selecionado."
                )

        with dir_:
            st.subheader("Última foto")

            if fotos_camera:
                ult_foto = fotos_camera[-1]

                st.image(
                    str(ult_foto["caminho"]),
                    width=360,
                    caption=(
                        f"{ult_foto['sensor']} · "
                        f"{ult_foto['timestamp']:%d/%m %H:%M:%S}"
                    )
                )

                if (
                    ultima_analise is not None
                    and ultima_analise["arquivo"] == ult_foto["arquivo"]
                ):
                    st.markdown(
                        f"**Análise da IA:** "
                        f"{ultima_analise['rotulo']} "
                        f"({100 * float(ultima_analise['confianca']):.0f}% "
                        "de confiança)"
                    )

                elif usar_ia:
                    st.caption("Analisando a foto…")

            else:
                st.info(
                    "Selecione a câmera associada para ver suas fotos."
                    if cameras else "Nenhuma foto recebida ainda."
                )

        if not analises.empty:
            recentes = analises[
                analises["sensor"] == camera
            ].tail(6).iloc[::-1]

            if not recentes.empty:
                st.subheader("Fotos recentes e análise")

                cols = st.columns(len(recentes))

                for col, (_, a) in zip(
                    cols, recentes.iterrows()
                ):
                    caminho = RAIZ / a["arquivo"]

                    if caminho.exists():
                        col.image(str(caminho), width=180)

                    col.caption(
                        f"{a['timestamp'][11:19]} · "
                        f"{a['rotulo']} "
                        f"({100 * float(a['confianca']):.0f}%)"
                    )

        if usar_ia and fotos:
            with st.spinner(
                "Analisando fotos novas com a IA..."
            ):
                analisar_novas(fotos)

    @st.fragment(run_every=5)
    def painel_integracao():
        agora = datetime.now(timezone.utc)
        executar_com_banco(secao_integracao, agora, agora.astimezone(FUSO).date(), altura, limites, limites_validos)

    @st.fragment(run_every=5)
    def painel_risco():
        agora = datetime.now(timezone.utc)
        executar_com_banco(secao_risco, agora, agora.astimezone(FUSO).date())

    @st.fragment(run_every=30)
    def painel_validacao():
        executar_com_banco(secao_validacao, datetime.now(timezone.utc))

    @st.fragment(run_every=60)
    def painel_modelo_extra():
        secao_modelo_extra()

    @st.fragment(run_every=10)
    def painel_sistema():
        executar_com_banco(secao_sistema, datetime.now(timezone.utc), exigir_banco=False)

    abas = st.tabs(["📍 Ponto monitorado", "🗺️ Risco por bairro", "📊 Modelo", "🩺 Sistema"])

    with abas[0]:
        painel()

        st.divider()

        painel_integracao()

    with abas[1]:
        painel_risco()

        st.divider()

        painel_validacao()

    with abas[2]:
        @st.fragment(run_every=60)
        def painel_modelo():
            exibir_metricas()

        painel_modelo()

        st.divider()

        painel_modelo_extra()

    with abas[3]:
        painel_sistema()


if __name__ == "__main__":
    main()