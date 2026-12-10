"""API do Pluvia: monitoramento, previsao de risco e classificacao de imagens."""

import os
import socket
import urllib.request
import logging
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime, date, timedelta, timezone
from typing import Any, Literal, Optional
from functools import lru_cache
from io import BytesIO

import mlflow
import mlflow.sklearn
import pandas as pd
import psycopg

from psycopg.rows import dict_row
from mlflow.tracking import MlflowClient
from fastapi import FastAPI, HTTPException, Query, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ConfigDict
from PIL import Image, UnidentifiedImageError
from classificador import classificar
import fusao

DB_URL = os.environ.get("PLUVIA_DB_URL")
BROKER = os.environ.get("PLUVIA_BROKER", "mosquitto")
PORTA_BROKER = int(os.environ.get("PLUVIA_BROKER_PORTA", 1883))
MLFLOW_URI = os.environ.get("MLFLOW_TRACKING_URI", "http://mlflow:5000")

MODEL_NAME = os.environ.get("PLUVIA_MODEL_NAME", "risco_alagamento")
MODEL_ALIAS = os.environ.get("PLUVIA_MODEL_ALIAS", "campeao")
# cenario A usa a chuva do proprio dia; cenario B so os acumulados (ver notebooks/02_modelagem_mlflow.ipynb)
MODEL_NAME_B = os.environ.get("PLUVIA_MODEL_NAME_B", "risco_alagamento_cenario_B")
MODELOS_POR_CENARIO = {"A": MODEL_NAME, "B": MODEL_NAME_B}
LIMITE_LOTE = 500
UTC_RECIFE = timezone(timedelta(hours=-3))      # Recife nao tem horario de verao
CLASSES_FOTO = ["lixo", "agua", "normal", "fora"]

LIMITE_IMAGEM = 10 * 1024 * 1024

logger = logging.getLogger(__name__)

mlflow.set_tracking_uri(MLFLOW_URI)
client = MlflowClient()

app = FastAPI(
    title="Pluvia API",
    version="1.0.0",
    description="Monitoramento de sensores, previsao de risco de alagamento e classificacao de imagens."
)

# Front-end servido de outra origem (por exemplo, um servidor estatico em outra porta) precisa estar nesta lista.
# O front-end que a propria API serve em / usa a mesma origem e nao precisa de CORS.
_ORIGENS = [o.strip() for o in os.environ.get("PLUVIA_CORS_ORIGINS", "").split(",") if o.strip()]
if _ORIGENS:
    app.add_middleware(CORSMiddleware, allow_origins=_ORIGENS, allow_methods=["GET", "POST"], allow_headers=["*"])


class Saude(BaseModel):
    status: str
    banco: str
    broker: str
    mlflow: str
    modelo: str


class Leitura(BaseModel):
    sensor_id: str
    ts_utc: datetime
    distancia_cm: Optional[float]
    nivel_agua_cm: Optional[float]


class RiscoRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    bairro: str = Field(min_length=1, max_length=100)
    data: date
    cenario: str = Field(
        "real", min_length=1, max_length=40, pattern=r"^[a-z_]+$",
        description="real, ou o cenario de chuva da demonstracao usado pela DAG (ex.: chuva_forte)"
    )
    cenario_modelo: Optional[Literal["A", "B"]] = Field(
        None,
        description="A ou B: usa so a previsao desse modelo. Vazio: a previsao mais recente de qualquer modelo"
    )


class RiscoResponse(BaseModel):
    bairro: str
    data: date
    cenario: str
    probabilidade: float = Field(ge=0, le=1)
    nivel_risco: int = Field(ge=0, le=3, description="nivel do MODELO (igual a nivel_modelo; mantido por compatibilidade)")
    nivel_modelo: int = Field(ge=0, le=3)
    nivel_sensor: Optional[int] = Field(None, ge=0, le=3, description="pelo nivel da agua medido; nulo sem leitura recente")
    nivel_foto: Optional[int] = Field(None, ge=0, le=3, description="pela classe da foto; nulo sem foto classificada recente")
    nivel_final: int = Field(ge=0, le=3, description="maior dos niveis disponiveis")
    origens_final: list[str] = Field(description="fontes que determinam o nivel final (vazio se nenhuma indica risco)")
    fonte_modelo: Literal["previsoes", "historico"]
    previsao_gerada_em: Optional[datetime]
    nivel_agua_cm: Optional[float]
    altura_cm: Optional[float] = Field(None, description="altura de montagem usada para converter o nivel em percentual")
    nivel_agua_pct: Optional[float] = Field(None, description="nivel da agua como % da altura de montagem")
    sensor_status: Literal["ok", "desatualizado", "sem_leitura"]
    medido_em: Optional[datetime]
    foto_classe: Optional[str]
    foto_confianca: Optional[float]
    foto_em: Optional[datetime]
    modelo: str
    versao: str


class LoteRequest(BaseModel):
    cenario_modelo: Literal["A", "B"] = "B"
    linhas: list[dict[str, Any]] = Field(min_length=1, max_length=LIMITE_LOTE)


class ResultadoLote(BaseModel):
    bairro: str
    probabilidade: float = Field(ge=0, le=1)
    nivel_risco: int = Field(ge=0, le=3)


class LoteResponse(BaseModel):
    cenario_modelo: str
    modelo: str
    versao: str
    resultados: list[ResultadoLote]


class ImagemResponse(BaseModel):
    classe: str
    rotulo: str
    confianca: float = Field(ge=0, le=1)
    nivel_minimo: int = Field(ge=0, le=3)


def _checar(funcao):
    try:
        funcao()
        return "ok"
    except Exception as erro:
        logger.exception("Falha na verificacao de saude")
        return f"erro: {erro.__class__.__name__}"


def _banco():
    with psycopg.connect(DB_URL, connect_timeout=3) as conexao:
        conexao.execute("SELECT 1")


def _broker():
    socket.create_connection(
        (BROKER, PORTA_BROKER), timeout=3
    ).close()


def _mlflow():
    with urllib.request.urlopen(
        f"{MLFLOW_URI}/health", timeout=3
    ) as resposta:
        resposta.read()


@lru_cache(maxsize=4)          # os cenarios A e B alternam; com 1 vaga um descarregaria o outro
def carregar_modelo(nome, versao):
    return mlflow.sklearn.load_model(
        f"models:/{nome}/{versao}"
    )


def _modelo():
    versao = client.get_model_version_by_alias(
        MODEL_NAME, MODEL_ALIAS
    )

    carregar_modelo(MODEL_NAME, versao.version)


def buscar_dados_bairro(bairro, data):
    sql = """
        SELECT *
        FROM dataset_historico
        WHERE LOWER(bairro) = LOWER(%s)
        AND data = %s
    """

    with psycopg.connect(
        DB_URL, connect_timeout=3, row_factory=dict_row
    ) as conexao:
        linhas = conexao.execute(
            sql, (bairro, data)
        ).fetchall()

    if not linhas:
        raise HTTPException(
            status_code=404,
            detail="Dados nao encontrados para o bairro e data informados"
        )

    return pd.DataFrame(linhas)


def buscar_previsao(bairro, data, cenario, modelo_nome=None):
    """Previsao mais recente gravada pela DAG pluvia_inferencia para o bairro, a data e o cenario.
    Com `modelo_nome`, so a desse modelo: sem ele, um disparo manual do modelo A trocaria o modelo mostrado ate a
    proxima execucao agendada (modelo B)."""
    sql = """
        SELECT p.probabilidade, p.nivel_risco, p.modelo_nome, p.modelo_versao, p.gerada_em
        FROM previsoes p JOIN unidades u ON u.unidade_id = p.unidade_id
        WHERE LOWER(u.nome_exibicao) = LOWER(%s) AND p.data_alvo = %s AND p.cenario = %s
        AND (%s::text IS NULL OR p.modelo_nome = %s)
        ORDER BY p.gerada_em DESC LIMIT 1
    """

    with psycopg.connect(DB_URL, connect_timeout=3) as conexao:
        return conexao.execute(sql, (bairro, data, cenario, modelo_nome, modelo_nome)).fetchone()


def buscar_leitura(bairro, data):
    """Ultima leitura de nivel do dia (dia local) nos sensores do bairro: (nivel_agua_cm, ts_utc, altura_cm) ou None.
    A altura e a do sensor em `sensores` ou, se vazia, PLUVIA_ALTURA_CM."""
    sql = """
        SELECT l.nivel_agua_cm, l.ts_utc, COALESCE(s.altura_montagem_cm, %s::real)
        FROM leituras_sensor l
        JOIN unidades u ON l.unidade_id = u.unidade_id
        LEFT JOIN sensores s ON s.sensor_id = l.sensor_id
        WHERE LOWER(u.nome_exibicao) = LOWER(%s)
        AND (l.ts_utc AT TIME ZONE 'America/Recife')::date = %s
        AND l.nivel_agua_cm IS NOT NULL
        ORDER BY l.ts_utc DESC
        LIMIT 1
    """

    with psycopg.connect(DB_URL, connect_timeout=3) as conexao:
        return conexao.execute(sql, (fusao.ALTURA_PADRAO_CM, bairro, data)).fetchone()


def buscar_foto(bairro, data):
    """Ultima foto ja classificada do dia nos sensores do bairro: (classe, confianca, ts_utc) ou None."""
    sql = """
        SELECT f.classe, f.confianca, f.ts_utc
        FROM fotos_sensor f
        JOIN sensores s ON s.sensor_id = f.sensor_id
        JOIN unidades u ON u.unidade_id = s.unidade_id
        WHERE LOWER(u.nome_exibicao) = LOWER(%s)
        AND (f.ts_utc AT TIME ZONE 'America/Recife')::date = %s
        AND f.classe = ANY(%s)
        ORDER BY f.ts_utc DESC
        LIMIT 1
    """

    with psycopg.connect(DB_URL, connect_timeout=3) as conexao:
        return conexao.execute(sql, (bairro, data, CLASSES_FOTO)).fetchone()


def _recente(medido_em, agora, hoje, data, idade_max_s):
    """Para o dia de hoje a medida precisa ser recente (sensor offline nao vale); para outros dias vale a do dia."""
    return data != hoje or (agora - medido_em).total_seconds() <= idade_max_s


@app.get(
    "/saude",
    response_model=Saude,
    summary="Status dos servicos e do modelo"
)
def saude():
    partes = {
        "banco": _checar(_banco),
        "broker": _checar(_broker),
        "mlflow": _checar(_mlflow),
        "modelo": _checar(_modelo)
    }

    return Saude(
        status="ok" if all(v == "ok" for v in partes.values())
        else "degradado",
        **partes
    )


@app.get(
    "/leituras",
    response_model=list[Leitura],
    summary="Ultimas leituras do sensor"
)
def leituras(
    sensor_id: Optional[str] = None,
    limite: int = Query(50, ge=1, le=1000)
):
    sql = """
        SELECT sensor_id, ts_utc, distancia_cm, nivel_agua_cm
        FROM leituras_sensor
    """

    params = []

    if sensor_id:
        sql += " WHERE sensor_id = %s"
        params.append(sensor_id)

    sql += " ORDER BY ts_utc DESC LIMIT %s"
    params.append(limite)

    try:
        with psycopg.connect(DB_URL, connect_timeout=3) as conexao:
            linhas = conexao.execute(sql, params).fetchall()

    except psycopg.Error:
        logger.exception("Erro ao consultar leituras")

        raise HTTPException(
            status_code=503,
            detail="Banco de dados indisponivel"
        )

    return [
        Leitura(
            sensor_id=s,
            ts_utc=t,
            distancia_cm=d,
            nivel_agua_cm=n
        )
        for s, t, d, n in linhas
    ]


def _avaliacao_modelo(cenario_pedido=None):
    # sem cenario pedido, vale o modelo configurado em PLUVIA_MODEL_NAME (comportamento original)
    nome_modelo = MODEL_NAME if cenario_pedido is None else MODELOS_POR_CENARIO[cenario_pedido]

    versao = client.get_model_version_by_alias(
        nome_modelo, MODEL_ALIAS
    )

    cenarios = {
        "risco_alagamento": "A",
        "risco_alagamento_cenario_B": "B"
    }

    cenario = cenarios.get(nome_modelo)

    if cenario is None:
        raise HTTPException(
            status_code=404,
            detail="Cenario de avaliacao desconhecido"
        )

    caminho = f"relatorios/ficha_{nome_modelo}.json"

    with TemporaryDirectory() as pasta:
        arquivo = client.download_artifacts(
            versao.run_id, caminho, pasta
        )

        ficha = json.loads(
            Path(arquivo).read_text(encoding="utf-8")
        )

    if ficha.get("nome") != nome_modelo or ficha.get("cenario") != cenario:
        raise HTTPException(
            status_code=503,
            detail="Ficha do modelo inconsistente"
        )

    run_id = ficha.get("avaliacao_run_id")

    if not run_id:
        raise HTTPException(
            status_code=404,
            detail="Modelo sem vinculo com a avaliacao"
        )

    run = client.get_run(run_id)

    if not run.data.metrics:
        raise HTTPException(
            status_code=404,
            detail="Metricas nao encontradas"
        )

    return versao, run, cenario


@app.get("/metricas", summary="Metricas do modelo ativo (opcional: cenario A ou B)")
def metricas(cenario: Optional[Literal["A", "B"]] = None):
    try:
        versao, run, cenario = _avaliacao_modelo(cenario)

        return {
            "modelo": versao.name,
            "versao": versao.version,
            "alias": MODEL_ALIAS,
            "cenario": cenario,
            "run_id_metricas": run.info.run_id,
            "metricas_vinculadas_ao_modelo": True,
            "metricas": run.data.metrics
        }

    except HTTPException:
        raise

    except Exception:
        logger.exception("Erro ao consultar metricas")

        raise HTTPException(
            status_code=503,
            detail="Avaliacao do modelo indisponivel"
        )


@app.get(
    "/metricas/painel",
    summary="Painel de avaliacao do modelo ativo",
    responses={200: {"content": {"image/png": {}}}},
    response_class=Response
)
def painel_metricas(
    versao: str = Query(...),
    run_id: str = Query(...),
    cenario: Optional[Literal["A", "B"]] = None
):
    try:
        ativa, run, cenario = _avaliacao_modelo(cenario)

        if versao != ativa.version or run_id != run.info.run_id:
            raise HTTPException(
                status_code=409,
                detail="Modelo alterado; consulte as metricas novamente"
            )

        caminho = f"figuras/painel_final_{cenario}.png"

        with TemporaryDirectory() as pasta:
            arquivo = client.download_artifacts(
                run.info.run_id, caminho, pasta
            )

            conteudo = Path(arquivo).read_bytes()

        return Response(
            content=conteudo,
            media_type="image/png"
        )

    except HTTPException:
        raise

    except Exception:
        logger.exception("Erro ao obter painel de avaliacao")

        raise HTTPException(
            status_code=503,
            detail="Painel de avaliacao indisponivel"
        )


@app.post(
    "/risco",
    response_model=RiscoResponse,
    summary="Risco de alagamento de um bairro e dia: modelo, sensor e foto"
)
def risco(requisicao: RiscoRequest):
    try:
        agora = datetime.now(timezone.utc)
        hoje = agora.astimezone(UTC_RECIFE).date()

        # sem cenario_modelo vale o modelo padrao (PLUVIA_MODEL_NAME) no historico e qualquer modelo em previsoes
        modelo_pedido = None if requisicao.cenario_modelo is None else MODELOS_POR_CENARIO[requisicao.cenario_modelo]
        previsao = buscar_previsao(requisicao.bairro, requisicao.data, requisicao.cenario, modelo_pedido)

        if previsao:
            probabilidade, nivel_modelo, modelo_nome, versao, gerada_em = previsao
            fonte = "previsoes"
        elif requisicao.cenario != "real":
            raise HTTPException(
                status_code=404,
                detail=f"Nao ha previsao do cenario {requisicao.cenario} para o bairro e data informados"
            )
        elif requisicao.data >= hoje:
            raise HTTPException(
                status_code=404,
                detail="Ainda nao ha previsao para o bairro e data (a DAG pluvia_inferencia gera a de hoje)"
            )
        else:
            df = buscar_dados_bairro(requisicao.bairro, requisicao.data)
            nome_historico = modelo_pedido or MODEL_NAME

            versao_modelo = client.get_model_version_by_alias(
                nome_historico, MODEL_ALIAS
            )

            modelo = carregar_modelo(
                nome_historico, versao_modelo.version
            )

            probabilidade = float(modelo.prever(df)[0])
            nivel_modelo = int(modelo.nivel(df)[0])
            modelo_nome, versao, gerada_em = nome_historico, versao_modelo.version, None
            fonte = "historico"

        leitura = buscar_leitura(requisicao.bairro, requisicao.data)
        foto = buscar_foto(requisicao.bairro, requisicao.data)

        nivel_agua, medido_em, altura = leitura if leitura else (None, None, None)
        sensor_status = "sem_leitura"
        nivel_sensor = None

        if leitura:
            if _recente(medido_em, agora, hoje, requisicao.data, fusao.IDADE_MAX_LEITURA_S):
                sensor_status, nivel_sensor = "ok", fusao.nivel_agua(nivel_agua, altura)
            else:
                sensor_status = "desatualizado"

        classe, confianca, foto_em = foto if foto else (None, None, None)
        nivel_da_foto = None

        if foto and _recente(foto_em, agora, hoje, requisicao.data, fusao.IDADE_MAX_FOTO_S):
            nivel_da_foto = fusao.nivel_foto(classe, confianca)

        fundido = fusao.fundir(int(nivel_modelo), nivel_sensor, nivel_da_foto)

        return RiscoResponse(
            bairro=requisicao.bairro,
            data=requisicao.data,
            cenario=requisicao.cenario,
            probabilidade=float(probabilidade),
            nivel_risco=int(nivel_modelo),
            nivel_modelo=int(nivel_modelo),
            nivel_sensor=nivel_sensor,
            nivel_foto=nivel_da_foto,
            nivel_final=fundido["nivel_final"],
            origens_final=fundido["origens"],
            fonte_modelo=fonte,
            previsao_gerada_em=gerada_em,
            nivel_agua_cm=nivel_agua,
            altura_cm=altura,
            nivel_agua_pct=None if nivel_agua is None or not altura else round(100 * nivel_agua / altura, 1),
            sensor_status=sensor_status,
            medido_em=medido_em,
            foto_classe=classe,
            foto_confianca=confianca,
            foto_em=foto_em,
            modelo=modelo_nome,
            versao=str(versao)
        )

    except HTTPException:
        raise

    except Exception:
        logger.exception("Erro na previsao de risco")

        raise HTTPException(
            status_code=503,
            detail="Nao foi possivel realizar a previsao"
        )


@app.post(
    "/previsao/lote",
    response_model=LoteResponse,
    summary="Previsao de risco para varias linhas ja montadas (usado pela DAG de inferencia)"
)
def previsao_lote(requisicao: LoteRequest):
    nome = MODELOS_POR_CENARIO[requisicao.cenario_modelo]

    try:
        versao = client.get_model_version_by_alias(nome, MODEL_ALIAS)
        modelo = carregar_modelo(nome, versao.version)
    except Exception:
        logger.exception("Erro ao carregar o modelo %s", nome)

        raise HTTPException(
            status_code=503,
            detail=f"Modelo {nome} indisponivel"
        )

    obrigatorias = ["bairro"] + list(modelo.features)
    faltando = sorted({c for linha in requisicao.linhas for c in obrigatorias if c not in linha})

    if faltando:
        raise HTTPException(
            status_code=422,
            detail=f"Colunas ausentes para o modelo {nome}: {', '.join(faltando)}"
        )

    df = pd.DataFrame(requisicao.linhas)

    try:
        # None vira NaN (o preparador do modelo trata ausentes); texto nas variaveis numericas e erro do chamador
        for coluna in modelo.features:
            df[coluna] = pd.to_numeric(df[coluna])
    except (ValueError, TypeError) as erro:
        raise HTTPException(
            status_code=422,
            detail=f"Valor nao numerico em uma variavel do modelo: {erro}"
        )

    try:
        probabilidades = modelo.prever(df)
        niveis = modelo.nivel(df)
    except Exception:
        logger.exception("Erro na previsao em lote")

        raise HTTPException(
            status_code=503,
            detail="Nao foi possivel realizar a previsao"
        )

    return LoteResponse(
        cenario_modelo=requisicao.cenario_modelo,
        modelo=nome,
        versao=versao.version,
        resultados=[
            ResultadoLote(bairro=str(b), probabilidade=float(p), nivel_risco=int(n))
            for b, p, n in zip(df["bairro"], probabilidades, niveis)
        ]
    )


@app.post(
    "/imagem",
    response_model=ImagemResponse,
    summary="Classificacao de imagem do sensor"
)
def imagem(arquivo: UploadFile = File(...)):
    if arquivo.content_type not in ["image/jpeg", "image/png"]:
        raise HTTPException(
            status_code=415,
            detail="Envie uma imagem JPEG ou PNG"
        )

    try:
        conteudo = arquivo.file.read(LIMITE_IMAGEM + 1)

        if len(conteudo) > LIMITE_IMAGEM:
            raise HTTPException(
                status_code=413,
                detail="A imagem deve possuir ate 10 MB"
            )

        with Image.open(BytesIO(conteudo)) as img:
            if img.format not in ["JPEG", "PNG"]:
                raise HTTPException(
                    status_code=415,
                    detail="Formato de imagem invalido"
                )

            img.verify()

        resultado = classificar(BytesIO(conteudo))

        if resultado is None:
            raise HTTPException(
                status_code=503,
                detail="Classificador indisponivel"
            )

        return resultado

    except HTTPException:
        raise

    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise HTTPException(
            status_code=400,
            detail="Imagem invalida ou corrompida"
        )

    except Exception:
        logger.exception("Erro na classificacao de imagem")

        raise HTTPException(
            status_code=500,
            detail="Erro na classificacao da imagem"
        )


# --------------------------------------------------------------------------- front-end web
# Os endpoints do painel (/painel/...) e, por ultimo, a pasta frontend/ na raiz: as rotas acima (/docs, /saude, /risco...) vem antes,
# entao o site estatico so responde ao que nenhuma rota da API reconhece.
from api import painel  # noqa: E402  (depois das rotas: painel importa api.main de forma tardia)

app.include_router(painel.router)

FRONTEND_DIR = Path(os.environ.get("PLUVIA_FRONTEND_DIR", "/app/frontend"))

if FRONTEND_DIR.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
