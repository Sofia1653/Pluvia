"""Endpoints do front-end web (frontend/): tudo o que o painel mostra, em JSON.

O navegador nao fala direto com o banco, o MLflow nem o Airflow: esta camada faz isso por ele. As regras de negocio (nivel do sensor,
da foto, fusao, validacao cruzada) vem dos mesmos modulos que o resto do pipeline usa (src/fusao.py, src/validacao.py,
src/fontes.py), entao o painel mostra exatamente o que a API e as DAGs calculam.

Falha de uma fonte externa (MLflow, Airflow) nao derruba o endpoint: o campo vem vazio e o motivo em `avisos`. Banco fora do ar
responde 503 com mensagem (e /painel/sistema continua respondendo, mostrando o banco como fora).
"""
import logging
import math
import os
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Literal, Optional

import psycopg
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, Response

import classificador
import fontes
import fusao
import validacao

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/painel", tags=["painel (front-end)"])

DB_URL = os.environ.get("PLUVIA_DB_URL")
DADOS_DIR = Path(os.environ.get("PLUVIA_DADOS_DIR", "/app/data"))      # volume do coletor: fotos_sensor.caminho e relativo a ele
UTC_RECIFE = timezone(timedelta(hours=-3))                              # Recife nao tem horario de verao
IDADE_MAX_LEITURA_S = fusao.IDADE_MAX_LEITURA_S
BUCKETS_S = (2, 10, 30, 60, 300, 900, 1800, 3600, 7200, 21600, 86400)  # tamanhos de janela da serie, em segundos
MAX_PONTOS = 600
NOMES_NIVEL = {0: "Normal", 1: "Atenção", 2: "Alerta", 3: "Crítico"}
CenarioRisco = Query("real", min_length=1, max_length=40, pattern=r"^[a-z_]+$")


# ------------------------------------------------------------------ apoio
@contextmanager
def banco():
    """Conexao com o banco; qualquer falha vira 503 com mensagem clara."""
    try:
        conn = psycopg.connect(DB_URL, connect_timeout=3)
    except (psycopg.Error, TypeError) as erro:
        logger.warning("banco indisponivel: %s", erro)
        raise HTTPException(status_code=503, detail="Banco de dados indisponivel")
    try:
        with conn:
            yield conn
    except psycopg.Error:
        logger.exception("erro de banco no painel")
        raise HTTPException(status_code=503, detail="Banco de dados indisponivel")


def _limpar(valor):
    """Converte um valor de DataFrame/banco para algo que o JSON aceita (NaN vira null; datas, texto ISO)."""
    if valor is None:
        return None
    if isinstance(valor, float) and math.isnan(valor):
        return None
    if hasattr(valor, "item") and not isinstance(valor, (str, bytes)):       # numpy
        valor = valor.item()
        return None if isinstance(valor, float) and math.isnan(valor) else valor
    if isinstance(valor, (datetime, date)) or hasattr(valor, "isoformat"):
        try:
            texto = valor.isoformat()
        except (ValueError, AttributeError):
            return None
        return None if texto == "NaT" else texto               # pandas.NaT
    return valor


def _registros(df):
    return [{k: _limpar(v) for k, v in linha.items()} for linha in df.to_dict("records")]


def tamanho_balde_s(inicio, fim):
    """Menor janela (s) que mantem a serie do periodo com no maximo MAX_PONTOS pontos."""
    duracao = ((fim - inicio).days + 1) * 86400
    for balde in BUCKETS_S:
        if duracao / balde <= MAX_PONTOS:
            return balde
    return BUCKETS_S[-1]


def _iso(ts):
    return ts.astimezone(timezone.utc).isoformat() if ts is not None else None


def _rotulo_classe(classe):
    return classificador.CLASSES[classe][1] if classe in classificador.CLASSES else classe


def _foto_dict(foto_id, ts, classe, confianca, agora):
    nivel = None
    recente = (agora - ts).total_seconds() <= fusao.IDADE_MAX_FOTO_S
    if classe is not None and recente:
        nivel = fusao.nivel_foto(classe, confianca)
    return {"foto_id": foto_id, "ts_utc": _iso(ts), "classe": classe, "rotulo": _rotulo_classe(classe) if classe else None,
            "confianca": confianca, "url": f"/painel/fotos/{foto_id}", "recente": recente, "nivel": nivel,
            "idade_s": int((agora - ts).total_seconds())}


# ------------------------------------------------------------------ ponto monitorado
@router.get("/sensores", summary="Sensores que ja enviaram leituras")
def listar_sensores():
    with banco() as conn:
        # Inclui pontos cadastrados mesmo antes da primeira leitura. Assim o painel consegue
        # distinguir "sensor sem dados" de "sensor inexistente" e a demonstração não depende
        # de uma mensagem MQTT já ter chegado ao banco.
        ultimas = conn.execute(
            "SELECT s.sensor_id, u.nome_exibicao, s.altura_montagem_cm, max(l.ts_utc) "
            "FROM sensores s "
            "LEFT JOIN unidades u ON u.unidade_id = s.unidade_id "
            "LEFT JOIN leituras_sensor l ON l.sensor_id = s.sensor_id "
            "GROUP BY s.sensor_id, u.nome_exibicao, s.altura_montagem_cm "
            "ORDER BY s.sensor_id"
        ).fetchall()
    agora = datetime.now(timezone.utc)
    return [{"sensor_id": sensor_id, "bairro": bairro, "altura_cm": altura,
             "ultima_leitura": _iso(ts), "idade_s": None if ts is None else max(0, int((agora - ts).total_seconds()))}
            for sensor_id, bairro, altura, ts in ultimas]


@router.get("/sensores/{sensor_id}", summary="Painel de um sensor: nivel, serie, foto, modelo e status integrado")
def painel_sensor(
    sensor_id: str,
    inicio: Optional[date] = None,
    fim: Optional[date] = None,
    altura_cm: Optional[float] = Query(None, ge=5, le=400, description="altura do sensor ate o fundo seco; padrao: a cadastrada em `sensores`"),
    atencao_pct: float = Query(25, ge=0, le=100),
    alerta_pct: float = Query(50, ge=0, le=100),
    critico_pct: float = Query(75, ge=0, le=100),
    cenario: str = CenarioRisco,
):
    if not (atencao_pct < alerta_pct < critico_pct):
        raise HTTPException(status_code=422, detail="Os limites devem estar em ordem crescente: atencao, alerta e critico")
    agora = datetime.now(timezone.utc)
    hoje = agora.astimezone(UTC_RECIFE).date()
    fim = fim or hoje
    inicio = inicio or fim - timedelta(days=6)
    if inicio > fim:
        raise HTTPException(status_code=422, detail="A data inicial deve ser anterior ou igual a data final")
    limites = (atencao_pct, alerta_pct, critico_pct)
    ini_ts = datetime.combine(inicio, time.min, tzinfo=UTC_RECIFE)
    fim_ts = datetime.combine(fim + timedelta(days=1), time.min, tzinfo=UTC_RECIFE)
    dia_ini = datetime.combine(hoje, time.min, tzinfo=UTC_RECIFE)
    balde = tamanho_balde_s(inicio, fim)

    with banco() as conn:
        meta = conn.execute("SELECT u.nome_exibicao, s.altura_montagem_cm FROM sensores s LEFT JOIN unidades u ON u.unidade_id = s.unidade_id "
                            "WHERE s.sensor_id = %s", (sensor_id,)).fetchone()
        tem_leitura = conn.execute("SELECT 1 FROM leituras_sensor WHERE sensor_id = %s LIMIT 1", (sensor_id,)).fetchone()
        if meta is None and tem_leitura is None:
            raise HTTPException(status_code=404, detail="Sensor desconhecido")
        bairro, altura_cadastrada = meta if meta else (None, None)
        altura = altura_cm or altura_cadastrada or fusao.ALTURA_PADRAO_CM

        ultima = conn.execute("SELECT ts_utc, distancia_cm FROM leituras_sensor WHERE sensor_id = %s ORDER BY ts_utc DESC, leitura_id DESC LIMIT 1",
                              (sensor_id,)).fetchone()
        menor_hoje = conn.execute("SELECT MIN(distancia_cm) FROM leituras_sensor WHERE sensor_id = %s AND ts_utc >= %s AND ts_utc < %s",
                                  (sensor_id, dia_ini, dia_ini + timedelta(days=1))).fetchone()[0]
        serie = conn.execute(
            "SELECT to_timestamp(floor(extract(epoch FROM ts_utc) / %s) * %s) AS t, count(*), min(distancia_cm), avg(distancia_cm), max(distancia_cm) "
            "FROM leituras_sensor WHERE sensor_id = %s AND ts_utc >= %s AND ts_utc < %s GROUP BY 1 ORDER BY 1",
            (balde, balde, sensor_id, ini_ts, fim_ts)).fetchall()
        limite_dist = altura * (1 - alerta_pct / 100)            # nivel >= alerta  <=>  distancia <= altura * (1 - alerta%)
        n_periodo, n_alerta = conn.execute(
            "SELECT count(*), count(*) FILTER (WHERE distancia_cm <= %s) FROM leituras_sensor WHERE sensor_id = %s AND ts_utc >= %s AND ts_utc < %s",
            (limite_dist, sensor_id, ini_ts, fim_ts)).fetchone()
        foto_linha = conn.execute("SELECT foto_id, ts_utc, classe, confianca FROM fotos_sensor WHERE sensor_id = %s "
                                  "ORDER BY ts_utc DESC, foto_id DESC LIMIT 1", (sensor_id,)).fetchone()
        previsao = None
        coords = None
        if bairro:
            previsao = conn.execute(
                "SELECT p.probabilidade, p.nivel_risco, p.modelo_nome, p.modelo_versao, p.gerada_em FROM previsoes p "
                "JOIN unidades u ON u.unidade_id = p.unidade_id WHERE u.nome_exibicao = %s AND p.data_alvo = %s AND p.cenario = %s "
                "ORDER BY p.gerada_em DESC LIMIT 1", (bairro, hoje, cenario)).fetchone()
            coords = conn.execute("SELECT lat_centro, lon_centro FROM dataset_historico WHERE bairro = %s AND lat_centro IS NOT NULL "
                                  "ORDER BY data DESC LIMIT 1", (bairro,)).fetchone()

    ultima_dict, nivel_sensor, nivel_cm_ultimo = None, None, None
    if ultima:
        ts, distancia = ultima
        nivel_cm_ultimo = max(0.0, altura - distancia)
        idade = max(0, int((agora - ts).total_seconds()))
        desatualizada = idade > IDADE_MAX_LEITURA_S
        if not desatualizada:
            nivel_sensor = fusao.nivel_agua(nivel_cm_ultimo, altura, limites)
        ultima_dict = {"ts_utc": _iso(ts), "distancia_cm": distancia, "nivel_cm": nivel_cm_ultimo, "idade_s": idade,
                       "desatualizada": desatualizada, "nivel": nivel_sensor}

    foto = _foto_dict(*foto_linha, agora) if foto_linha else None
    modelo = None
    if previsao:
        modelo = {"probabilidade": previsao[0], "nivel": previsao[1], "modelo": previsao[2], "versao": previsao[3],
                  "gerada_em": _iso(previsao[4]), "cenario": cenario}
    status = None
    if nivel_sensor is not None:
        fundido = fusao.fundir(modelo["nivel"] if modelo else None, nivel_sensor, foto["nivel"] if foto else None)
        status = {"nivel": fundido["nivel_final"], "origens": fundido["origens"]}

    return {
        "sensor_id": sensor_id, "bairro": bairro, "altura_cm": altura, "altura_cadastrada_cm": altura_cadastrada,
        "limites_pct": list(limites), "periodo": {"inicio": inicio.isoformat(), "fim": fim.isoformat(), "balde_s": balde,
                                                   "n_leituras": n_periodo, "leituras_em_alerta": n_alerta},
        "ultima": ultima_dict, "nivel_maximo_hoje_cm": None if menor_hoje is None else max(0.0, altura - menor_hoje),
        "serie": [{"t": _iso(t), "n": n, "nivel_max_cm": max(0.0, altura - dmin), "nivel_medio_cm": max(0.0, altura - dmed),
                   "nivel_min_cm": max(0.0, altura - dmax)} for t, n, dmin, dmed, dmax in serie],
        "foto": foto, "modelo": modelo, "status": status, "ponto": None if not coords else {"lat": coords[0], "lon": coords[1]},
        "gerado_em": _iso(agora),
    }


@router.get("/sensores/{sensor_id}/fotos", summary="Fotos recentes do sensor, com a classe dada pela DAG de ingestao")
def fotos_do_sensor(sensor_id: str, limite: int = Query(6, ge=1, le=50)):
    with banco() as conn:
        linhas = conn.execute("SELECT foto_id, ts_utc, classe, confianca FROM fotos_sensor WHERE sensor_id = %s "
                              "ORDER BY ts_utc DESC, foto_id DESC LIMIT %s", (sensor_id, limite)).fetchall()
    agora = datetime.now(timezone.utc)
    return [_foto_dict(*l, agora) for l in linhas]


@router.get("/fotos/{foto_id}", summary="O arquivo JPEG de uma foto", response_class=FileResponse,
            responses={200: {"content": {"image/jpeg": {}}}})
def arquivo_da_foto(foto_id: int):
    with banco() as conn:
        linha = conn.execute("SELECT caminho FROM fotos_sensor WHERE foto_id = %s", (foto_id,)).fetchone()
    if linha is None:
        raise HTTPException(status_code=404, detail="Foto desconhecida")
    base = DADOS_DIR.resolve()
    arquivo = (base / linha[0]).resolve()
    if base not in arquivo.parents or not arquivo.is_file():           # nunca sair da pasta de dados
        raise HTTPException(status_code=404, detail="Arquivo da foto nao encontrado no volume")
    return FileResponse(arquivo, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=3600"})


# ------------------------------------------------------------------ risco por bairro
@router.get("/previsoes/execucoes", summary="Cenarios e modelos que tem previsao para o dia")
def execucoes(data: Optional[date] = None):
    dia = data or datetime.now(UTC_RECIFE).date()
    with banco() as conn:
        linhas = fontes.execucoes_de_previsao(conn, dia)
    return [{"cenario": c, "modelo": m, "gerada_em": _iso(g)} for c, m, g in linhas]


@router.get("/previsoes", summary="Risco de cada bairro no dia, com a posicao no mapa")
def previsoes(data: Optional[date] = None, cenario: str = CenarioRisco, modelo: str = Query(..., min_length=1, max_length=80)):
    dia = data or datetime.now(UTC_RECIFE).date()
    with banco() as conn:
        df = fontes.previsoes_do_dia(conn, dia, cenario, modelo)
        coords = fontes.coordenadas_bairros(conn)
    if df.empty:
        return {"data": dia.isoformat(), "cenario": cenario, "modelo": modelo, "versao": None, "gerada_em": None,
                "contagem": {str(n): 0 for n in range(4)}, "em_alerta": 0, "bairros": []}
    juntos = df.merge(coords, on="bairro", how="left")
    bairros = [{"bairro": r["bairro"], "probabilidade": _limpar(r["probabilidade"]), "nivel": int(r["nivel"]),
                "lat": _limpar(r["lat"]), "lon": _limpar(r["lon"])} for r in juntos.to_dict("records")]
    contagem = df["nivel"].value_counts()
    return {"data": dia.isoformat(), "cenario": cenario, "modelo": modelo, "versao": str(df["versao"].iloc[0]),
            "gerada_em": _iso(df["gerada_em"].max().to_pydatetime()), "contagem": {str(n): int(contagem.get(n, 0)) for n in range(4)},
            "em_alerta": int((df["nivel"] >= 2).sum()), "bairros": sorted(bairros, key=lambda b: -(b["probabilidade"] or 0))}


@router.get("/previsoes/historico", summary="Previsoes gravadas pela DAG para um bairro nos ultimos dias")
def historico(bairro: str = Query(..., min_length=1, max_length=100), cenario: str = CenarioRisco,
              modelo: str = Query(..., min_length=1, max_length=80), dias: int = Query(7, ge=1, le=60)):
    with banco() as conn:
        df = fontes.historico_previsoes(conn, bairro, cenario, modelo, dias)
    return [{"gerada_em": _limpar(r["gerada_em"]), "data_alvo": _limpar(r["data_alvo"]), "probabilidade": _limpar(r["probabilidade"]),
             "nivel": _limpar(r["nivel"])} for r in df.to_dict("records")]


@router.get("/validacao", summary="Validacao cruzada: previsao x sensor x foto, por sensor e dia")
def validacao_cruzada(dias: int = Query(14, ge=1, le=90)):
    with banco() as conn:
        df = fontes.dados_campo(conn, dias)
    marcas = ("modelo_subestimou", "alarme_sem_confirmacao", "foto_sensor_divergem")
    linhas = []
    for r in df.to_dict("records"):
        r = {k: _limpar(v) for k, v in r.items()}
        niveis = {k: r[k] for k in ("nivel_sensor", "nivel_modelo", "nivel_foto")}
        m = {c: r[c] for c in marcas}
        linhas.append({"dia": r["dia"], "sensor_id": r["sensor_id"], "bairro": r["bairro"], **niveis, "marcas": m,
                       "explicacoes": validacao.explicar(m, niveis["nivel_sensor"], niveis["nivel_modelo"], niveis["nivel_foto"])})
    return {"dias": dias, "linhas": linhas,
            "resumo": {"dias_avaliados": len(linhas), **{c: sum(1 for l in linhas if l["marcas"][c]) for c in marcas}}}


# ------------------------------------------------------------------ modelo
def _api_main():
    from api import main as api_main              # import tardio: main importa este modulo
    return api_main


@router.get("/modelo", summary="Metricas do modelo, tabela de eventos por nivel e PR-AUC por ano")
def modelo(cenario: Literal["A", "B"] = "B"):
    api_main = _api_main()
    try:
        versao, run, cen = api_main._avaliacao_modelo(cenario)
    except HTTPException:
        raise
    except Exception:
        logger.exception("modelo indisponivel")
        raise HTTPException(status_code=503, detail="Metricas do modelo indisponiveis")
    saida = {"cenario": cen, "modelo": versao.name, "versao": versao.version, "alias": api_main.MODEL_ALIAS,
             "metricas": dict(run.data.metrics), "niveis": None, "por_ano": None, "avisos": []}
    for chave, obter in (("niveis", fontes.tabela_niveis), ("por_ano", fontes.metricas_por_ano)):
        try:
            saida[chave] = _registros(obter(cen))
        except fontes.FonteIndisponivel:
            saida["avisos"].append("A tabela de eventos por nivel so existe no MLflow para o cenario A." if chave == "niveis"
                                   else "PR-AUC por ano indisponivel no MLflow.")
    return saida


def _png(obter):
    try:
        return Response(content=obter(), media_type="image/png", headers={"Cache-Control": "public, max-age=300"})
    except fontes.FonteIndisponivel:
        raise HTTPException(status_code=404, detail="Figura indisponivel no MLflow")


@router.get("/modelo/painel.png", summary="Painel de validacao do modelo (matriz de confusao, curvas ROC e PR, erro por ano)",
            response_class=Response, responses={200: {"content": {"image/png": {}}}})
def painel_de_validacao(cenario: Literal["A", "B"] = "B"):
    return _png(lambda: fontes.painel_validacao(cenario))


@router.get("/modelo/importancia.png", summary="Importancia das variaveis do modelo",
            response_class=Response, responses={200: {"content": {"image/png": {}}}})
def importancia_das_variaveis(cenario: Literal["A", "B"] = "B"):
    nome = _api_main().MODELOS_POR_CENARIO[cenario]
    return _png(lambda: fontes.importancia_variaveis(fontes.run_do_modelo(nome)))


# ------------------------------------------------------------------ sistema
@router.get("/sistema", summary="Estado de cada servico, ultima mensagem do sensor e ultima execucao das DAGs")
def sistema():
    agora = datetime.now(timezone.utc)
    api_main = _api_main()
    saude = api_main.saude()
    ok = lambda v: v == "ok"
    ultima, banco_ok = None, True
    try:
        with banco() as conn:
            ultima = fontes.ultima_leitura_geral(conn)
    except HTTPException:
        banco_ok = False
    sensor_vivo = None if ultima is None else (agora - ultima[1]).total_seconds() <= IDADE_MAX_LEITURA_S
    avisos = []
    try:
        airflow_status, _ = fontes.airflow_saude()
        airflow_ok = airflow_status == "healthy"
    except fontes.FonteIndisponivel as erro:
        airflow_ok = False
        avisos.append(f"Airflow: {erro}")
    dags = []
    try:
        for d in fontes.execucoes_dags():
            suc = d["ultimo_sucesso"]
            dags.append({"dag": d["dag"], "pausada": d["pausada"], "ultimo_estado": d["ultimo_estado"], "ultimo_sucesso": _iso(suc),
                         "idade_sucesso_s": None if suc is None else int((agora - suc).total_seconds())})
    except fontes.FonteIndisponivel as erro:
        avisos.append(f"DAGs: {erro}")
    servicos = [
        {"id": "postgres", "nome": "PostgreSQL", "ok": banco_ok and ok(saude.banco), "detalhe": "banco de leituras e previsões"},
        {"id": "broker", "nome": "Broker MQTT", "ok": ok(saude.broker), "detalhe": "Mosquitto"},
        {"id": "coletor", "nome": "Coletor e sensor", "ok": sensor_vivo,
         "detalhe": "sem leituras ainda" if ultima is None else f"última mensagem de {ultima[0]}"},
        {"id": "api", "nome": "API", "ok": True, "detalhe": f"modelo {saude.modelo}"},
        {"id": "mlflow", "nome": "MLflow", "ok": ok(saude.mlflow), "detalhe": "experimentos e registro do modelo"},
        {"id": "airflow", "nome": "Airflow", "ok": airflow_ok, "detalhe": "agendador das DAGs"},
    ]
    return {"gerado_em": _iso(agora), "servicos": servicos, "sensor_vivo": sensor_vivo,
            "ultima_mensagem": None if ultima is None else {"sensor_id": ultima[0], "ts_utc": _iso(ultima[1]),
                                                           "idade_s": int((agora - ultima[1]).total_seconds())},
            "dags": dags, "avisos": avisos}
