"""Acesso do dashboard aos dados do pipeline: API, MLflow, Airflow, broker e banco. Sem Streamlit, para ser testavel.

Cada funcao de rede levanta FonteIndisponivel quando o servico nao responde, para a tela mostrar uma mensagem em vez
de quebrar. As respostas ficam em um cache curto (e as falhas tambem, por alguns segundos): o painel se atualiza a
cada 5 s e nao deve martelar um servico que ja esta fora do ar.
"""
import functools
import io
import os
import socket
import time

import pandas as pd
import requests

TIMEOUT_S = 3
TTL_ERRO_S = 10                                       # quanto tempo lembrar que um servico falhou
DAGS = ("pluvia_clima", "pluvia_ingestao", "pluvia_inferencia", "pluvia_preparacao")


class FonteIndisponivel(RuntimeError):
    """Um servico (API, MLflow, Airflow, broker) nao respondeu ou respondeu algo inesperado."""


# ------------------------------------------------------------------ cache com validade
_CACHE = {}


def com_cache(segundos):
    def decorador(funcao):
        @functools.wraps(funcao)
        def interna(*args, **kwargs):
            chave = (funcao.__name__, args, tuple(sorted(kwargs.items())))
            agora = time.monotonic()
            guardado = _CACHE.get(chave)
            if guardado and agora < guardado[0]:
                if isinstance(guardado[1], FonteIndisponivel):
                    raise guardado[1]
                return guardado[1]
            try:
                valor = funcao(*args, **kwargs)
            except FonteIndisponivel as erro:
                _CACHE[chave] = (agora + TTL_ERRO_S, erro)
                raise
            _CACHE[chave] = (agora + segundos, valor)
            return valor
        return interna
    return decorador


def limpar_cache():
    _CACHE.clear()


def _url(variavel, padrao):
    return os.environ.get(variavel, padrao).rstrip("/")


def _requisicao(metodo, url, **kwargs):
    try:
        return requests.request(metodo, url, timeout=TIMEOUT_S, **kwargs)
    except requests.RequestException as erro:
        raise FonteIndisponivel(f"{url}: {erro.__class__.__name__}") from erro


def _json(resposta, url):
    try:
        return resposta.json()
    except ValueError as erro:
        raise FonteIndisponivel(f"{url}: resposta que nao e JSON") from erro


# ------------------------------------------------------------------ API
def _api():
    return _url("PLUVIA_API_URL", "http://localhost:8000")


@com_cache(5)
def risco_do_ponto(bairro, data, cenario="real", cenario_modelo=None):
    """POST /risco: modelo, sensor e foto fundidos para o bairro e a data. None se nao ha previsao (404).
    `cenario_modelo` (A ou B) fixa o modelo; sem ele a API usa a previsao mais recente de qualquer modelo."""
    url = f"{_api()}/risco"
    corpo = {"bairro": bairro, "data": data.isoformat(), "cenario": cenario}
    if cenario_modelo is not None:
        corpo["cenario_modelo"] = cenario_modelo
    r = _requisicao("POST", url, json=corpo)
    if r.status_code == 404:
        return None
    if r.status_code != 200:
        raise FonteIndisponivel(f"API respondeu {r.status_code} em /risco")
    return _json(r, url)


@com_cache(60)
def metricas_modelo(cenario="A"):
    url = f"{_api()}/metricas"
    r = _requisicao("GET", url, params={"cenario": cenario})
    if r.status_code != 200:
        raise FonteIndisponivel(f"API respondeu {r.status_code} em /metricas")
    return _json(r, url)


@com_cache(10)
def saude_api():
    url = f"{_api()}/saude"
    r = _requisicao("GET", url)
    if r.status_code != 200:
        raise FonteIndisponivel(f"API respondeu {r.status_code} em /saude")
    return _json(r, url)


# ------------------------------------------------------------------ MLflow
def _mlflow():
    return _url("PLUVIA_MLFLOW_URL", "http://localhost:5000")


@com_cache(10)
def mlflow_ok():
    r = _requisicao("GET", f"{_mlflow()}/health")
    if r.status_code != 200:
        raise FonteIndisponivel(f"MLflow respondeu {r.status_code}")
    return True


@com_cache(300)
def run_final(cenario):
    """run_id do run `final_logistica_cenario{A|B}` mais recente (guarda a tabela por nivel e as metricas por ano)."""
    base = _mlflow()
    exp = _json(_requisicao("GET", f"{base}/api/2.0/mlflow/experiments/search", params={"max_results": 50}), base)
    ids = [e["experiment_id"] for e in exp.get("experiments", [])]
    if not ids:
        raise FonteIndisponivel("MLflow sem experimentos")
    r = _requisicao("POST", f"{base}/api/2.0/mlflow/runs/search", json={
        "experiment_ids": ids, "max_results": 1, "order_by": ["attributes.start_time DESC"],
        "filter": f"tags.mlflow.runName = 'final_logistica_cenario{cenario}' AND attributes.status = 'FINISHED'"})
    runs = _json(r, base).get("runs", [])
    if not runs:
        raise FonteIndisponivel(f"MLflow sem o run final do cenario {cenario}")
    return runs[0]["info"]["run_id"]


@com_cache(300)
def artefato(run_id, caminho):
    """Bytes de um artefato de um run (o servidor MLflow do Compose usa --serve-artifacts)."""
    r = _requisicao("GET", f"{_mlflow()}/get-artifact", params={"run_uuid": run_id, "path": caminho})
    if r.status_code != 200:
        raise FonteIndisponivel(f"artefato {caminho} indisponivel ({r.status_code})")
    return r.content


def artefato_csv(run_id, caminho):
    return pd.read_csv(io.BytesIO(artefato(run_id, caminho)))


def tabela_niveis(cenario):
    """Eventos reais por nivel de risco previsto (previsoes fora da amostra, 2014-2021): matriz de confusao por nivel."""
    return artefato_csv(run_final(cenario), f"relatorios/niveis_de_risco_{cenario}.csv")


def metricas_por_ano(cenario):
    return artefato_csv(run_final(cenario), f"relatorios/metricas_por_ano_final_{cenario}.csv")


@com_cache(300)
def run_do_modelo(nome_modelo, alias="campeao"):
    """run_id do run que gerou a versao do modelo com o alias dado (guarda a importancia das variaveis)."""
    if not nome_modelo:
        raise FonteIndisponivel("modelo desconhecido")
    base = _mlflow()
    r = _requisicao("GET", f"{base}/api/2.0/mlflow/registered-models/alias", params={"name": nome_modelo, "alias": alias})
    if r.status_code != 200:
        raise FonteIndisponivel(f"MLflow sem o alias {alias} de {nome_modelo} ({r.status_code})")
    return _json(r, base)["model_version"]["run_id"]


def painel_validacao(cenario):
    """Figura de validacao do modelo final (curvas e erro por ano), gerada pelo notebook 02."""
    return artefato(run_final(cenario), f"figuras/painel_final_{cenario}.png")


def importancia_variaveis(run_id):
    return artefato(run_id, "figuras/importancia_variaveis.png")


# ------------------------------------------------------------------ Airflow
def _airflow():
    return _url("PLUVIA_AIRFLOW_URL", "http://localhost:8080")


@com_cache(10)
def airflow_saude():
    """Estado do agendador do Airflow ('healthy' ou outro) e o instante do ultimo heartbeat."""
    url = f"{_airflow()}/health"
    r = _requisicao("GET", url)
    if r.status_code != 200:
        raise FonteIndisponivel(f"Airflow respondeu {r.status_code}")
    agendador = _json(r, url).get("scheduler", {})
    return agendador.get("status"), agendador.get("latest_scheduler_heartbeat")


@com_cache(20)
def execucoes_dags(dags=DAGS):
    """Por DAG: se esta pausada, o estado da ultima execucao e quando terminou a ultima com sucesso (API REST do Airflow)."""
    base = _airflow() + "/api/v1/dags"
    auth = (os.environ.get("AIRFLOW_ADMIN_USER", "admin"), os.environ.get("AIRFLOW_ADMIN_PASSWORD", ""))
    saida = []
    for dag in dags:
        d = _requisicao("GET", f"{base}/{dag}", auth=auth)
        if d.status_code == 401:
            raise FonteIndisponivel("Airflow recusou o login (AIRFLOW_ADMIN_USER/AIRFLOW_ADMIN_PASSWORD)")
        if d.status_code == 404:
            saida.append({"dag": dag, "pausada": None, "ultimo_estado": None, "ultimo_sucesso": None})
            continue
        if d.status_code != 200:
            raise FonteIndisponivel(f"Airflow respondeu {d.status_code} para {dag}")
        ultimo = _json(_requisicao("GET", f"{base}/{dag}/dagRuns", params={"order_by": "-start_date", "limit": 1}, auth=auth), base)
        sucesso = _json(_requisicao("GET", f"{base}/{dag}/dagRuns", params={"state": "success", "order_by": "-end_date", "limit": 1}, auth=auth), base)
        u, s = (ultimo.get("dag_runs") or [None])[0], (sucesso.get("dag_runs") or [None])[0]
        saida.append({"dag": dag, "pausada": _json(d, base).get("is_paused"),
                      "ultimo_estado": u and u.get("state"),
                      "ultimo_sucesso": s and pd.to_datetime(s["end_date"], utc=True).to_pydatetime()})
    return saida


# ------------------------------------------------------------------ broker MQTT
def broker_ok(host=None, porta=None, timeout=2):
    host = host or os.environ.get("PLUVIA_BROKER", "localhost")
    porta = int(porta or os.environ.get("PLUVIA_BROKER_PORTA", "1883"))
    try:
        socket.create_connection((host, porta), timeout=timeout).close()
        return True
    except OSError:
        return False


# ------------------------------------------------------------------ banco (conn = conexao psycopg)
def bairro_do_sensor(conn, sensor):
    linha = conn.execute(
        "SELECT u.nome_exibicao FROM sensores s JOIN unidades u ON u.unidade_id = s.unidade_id WHERE s.sensor_id = %s",
        (sensor,)).fetchone()
    return linha[0] if linha else None


def listar_bairros(conn):
    return [l[0] for l in conn.execute("SELECT nome_exibicao FROM unidades WHERE no_modelo ORDER BY nome_exibicao").fetchall()]


def coordenadas_bairros(conn):
    linhas = conn.execute(
        "SELECT DISTINCT ON (bairro) bairro, lat_centro, lon_centro FROM dataset_historico "
        "WHERE lat_centro IS NOT NULL AND lon_centro IS NOT NULL ORDER BY bairro, data DESC").fetchall()
    return pd.DataFrame(linhas, columns=["bairro", "lat", "lon"])


def execucoes_de_previsao(conn, dia):
    """(cenario, modelo, gerada_em) de cada combinacao com previsao para o dia, da mais recente para a mais antiga."""
    return conn.execute(
        "SELECT cenario, modelo_nome, max(gerada_em) AS ultima FROM previsoes WHERE data_alvo = %s "
        "GROUP BY cenario, modelo_nome ORDER BY ultima DESC", (dia,)).fetchall()


def previsoes_do_dia(conn, dia, cenario, modelo):
    """A previsao mais recente de cada bairro para o dia, no cenario e modelo dados."""
    linhas = conn.execute(
        "SELECT DISTINCT ON (p.unidade_id) u.nome_exibicao, p.probabilidade, p.nivel_risco, p.gerada_em, p.modelo_versao "
        "FROM previsoes p JOIN unidades u ON u.unidade_id = p.unidade_id "
        "WHERE p.data_alvo = %s AND p.cenario = %s AND p.modelo_nome = %s "
        "ORDER BY p.unidade_id, p.gerada_em DESC", (dia, cenario, modelo)).fetchall()
    return pd.DataFrame(linhas, columns=["bairro", "probabilidade", "nivel", "gerada_em", "versao"])


def historico_previsoes(conn, bairro, cenario, modelo, dias=7):
    """Todas as previsoes gravadas pela DAG para o bairro nos ultimos `dias` dias."""
    linhas = conn.execute(
        "SELECT p.gerada_em, p.data_alvo, p.probabilidade, p.nivel_risco FROM previsoes p "
        "JOIN unidades u ON u.unidade_id = p.unidade_id "
        "WHERE u.nome_exibicao = %s AND p.cenario = %s AND p.modelo_nome = %s "
        "AND p.gerada_em >= now() - make_interval(days => %s) ORDER BY p.gerada_em", (bairro, cenario, modelo, dias)).fetchall()
    df = pd.DataFrame(linhas, columns=["gerada_em", "data_alvo", "probabilidade", "nivel"])
    df["gerada_em"] = pd.to_datetime(df["gerada_em"], utc=True)
    return df


def fotos_do_sensor(conn, sensor, limite=1):
    """Fotos mais recentes do sensor (com a classe da DAG de ingestao): lista de dicts, da mais nova para a mais velha."""
    linhas = conn.execute(
        "SELECT ts_utc, caminho, classe, confianca FROM fotos_sensor WHERE sensor_id = %s "
        "ORDER BY ts_utc DESC, foto_id DESC LIMIT %s", (sensor, limite)).fetchall()
    return [{"timestamp": t, "caminho": c, "classe": cl, "confianca": cf} for t, c, cl, cf in linhas]


def dados_campo(conn, dias=14):
    """Dados de campo por sensor e dia (tabela dados_campo_dia, DAG pluvia_preparacao) dos ultimos `dias` dias, do mais recente ao mais antigo."""
    linhas = conn.execute(
        "SELECT d.dia, d.sensor_id, u.nome_exibicao, d.nivel_sensor_max, d.nivel_modelo_max, d.nivel_foto_max, d.nivel_max_cm, "
        "d.prob_modelo_max, d.chuva_dia_mm, d.modelo_subestimou, d.alarme_sem_confirmacao, d.foto_sensor_divergem "
        "FROM dados_campo_dia d LEFT JOIN unidades u ON u.unidade_id = d.unidade_id "
        "WHERE d.dia >= (now() AT TIME ZONE 'America/Recife')::date - make_interval(days => %s) "
        "ORDER BY d.dia DESC, d.sensor_id", (dias,)).fetchall()
    return pd.DataFrame(linhas, columns=["dia", "sensor_id", "bairro", "nivel_sensor", "nivel_modelo", "nivel_foto", "nivel_max_cm",
                                         "prob_modelo", "chuva_dia_mm", "modelo_subestimou", "alarme_sem_confirmacao", "foto_sensor_divergem"])


def ultima_leitura_geral(conn):
    """(sensor_id, ts_utc) da leitura mais recente de qualquer sensor, ou None."""
    return conn.execute("SELECT sensor_id, ts_utc FROM leituras_sensor ORDER BY ts_utc DESC, leitura_id DESC LIMIT 1").fetchone()
