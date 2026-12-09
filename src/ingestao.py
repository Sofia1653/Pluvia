"""Ingestao do sensor: classifica as fotos novas e agrega leituras e fotos por dia (tabela sensor_dia).

Usado pela DAG dags/pluvia_ingestao.py. Funciona com qualquer conexao DB-API (psycopg2 no Airflow, psycopg 3 na API).
As duas etapas sao idempotentes: classificar so toca fotos ainda sem classe, e agregar recalcula os ultimos dias com
upsert, entao rodar duas vezes (ou de novo apos uma falha) nao duplica nem perde dados.
"""
from pathlib import Path

import requests

CLASSES = ("lixo", "agua", "normal", "fora")        # devolvidas pelo classificador (/imagem da API)
CLASSE_ARQUIVO_AUSENTE = "arquivo_ausente"           # a linha existe, o JPEG nao (volume trocado, arquivo apagado)
CLASSE_INVALIDA = "invalida"                         # a API recusou a imagem (corrompida)
# marcas que tiram a foto da fila sem entrar nas fracoes de lixo/agua
CLASSES_DESCARTADAS = (CLASSE_ARQUIVO_AUSENTE, CLASSE_INVALIDA)

DIAS_PADRAO = 2                                      # hoje e ontem: cobre leituras que cruzam a meia-noite


class APIIndisponivel(RuntimeError):
    """A API nao respondeu (ou o classificador esta fora): a tarefa deve falhar e ser tentada de novo."""


class ErroNaClassificacao(APIIndisponivel):
    """A API respondeu 500 para esta foto: pode ser a foto ou o classificador. A foto e pulada (fica sem classe e volta
    na proxima execucao) para nao travar a fila; se TODAS as fotos da vez derem erro, a tarefa falha."""


def _caminho_seguro(base, relativo):
    """Resolve o caminho gravado no banco dentro de `base`; devolve None se tentar sair dela."""
    base = Path(base).resolve()
    alvo = (base / relativo).resolve()
    return alvo if base == alvo or base in alvo.parents else None


def classificar_via_api(conteudo, api_url, timeout=60, sessao=requests):
    """POST /imagem. Devolve o dict da API, CLASSE_INVALIDA se a imagem foi recusada, ou levanta APIIndisponivel."""
    try:
        r = sessao.post(f"{api_url.rstrip('/')}/imagem", files={"arquivo": ("foto.jpg", conteudo, "image/jpeg")},
                        timeout=timeout)
    except requests.RequestException as erro:
        raise APIIndisponivel(f"API fora do ar: {erro}") from erro
    if r.status_code == 200:
        return r.json()
    if r.status_code in (400, 413, 415):
        return CLASSE_INVALIDA
    if r.status_code == 500:
        raise ErroNaClassificacao(f"API respondeu 500: {r.text[:200]}")
    raise APIIndisponivel(f"API respondeu {r.status_code}: {r.text[:200]}")


def classificar_fotos(conn, base_dir, api_url, limite=200, classificar=classificar_via_api):
    """Classifica as fotos sem classe, da mais antiga para a mais nova, e grava classe e confianca.

    Cada foto e confirmada (commit) assim que classificada: se a API cair no meio, o que ja foi feito fica salvo e a
    proxima execucao continua dali. Uma foto que da erro 500 ou que nao pode ser lida e pulada (continua sem classe),
    para nao travar as seguintes; se todas as fotos da vez falharem assim, levanta APIIndisponivel.
    Devolve {"classificadas", "ausentes", "invalidas", "com_erro"}.
    """
    with conn.cursor() as cur:
        cur.execute("SELECT foto_id, caminho FROM fotos_sensor WHERE classe IS NULL ORDER BY ts_utc, foto_id LIMIT %s",
                    (limite,))
        pendentes = cur.fetchall()
    resumo = {"classificadas": 0, "ausentes": 0, "invalidas": 0, "com_erro": 0}
    ultimo_erro = None
    for foto_id, caminho in pendentes:
        arquivo = _caminho_seguro(base_dir, caminho)
        if arquivo is None or not arquivo.is_file():
            classe, confianca = CLASSE_ARQUIVO_AUSENTE, None
            resumo["ausentes"] += 1
        else:
            try:
                resultado = classificar(arquivo.read_bytes(), api_url)
            except (ErroNaClassificacao, OSError) as erro:
                resumo["com_erro"] += 1
                ultimo_erro = erro
                continue
            if resultado == CLASSE_INVALIDA:
                classe, confianca = CLASSE_INVALIDA, None
                resumo["invalidas"] += 1
            else:
                classe, confianca = resultado["classe"], resultado["confianca"]
                resumo["classificadas"] += 1
        with conn.cursor() as cur:
            cur.execute("UPDATE fotos_sensor SET classe = %s, confianca = %s WHERE foto_id = %s AND classe IS NULL",
                        (classe, confianca, foto_id))
        conn.commit()
    if pendentes and resumo["com_erro"] == len(pendentes):
        raise APIIndisponivel(f"nenhuma das {len(pendentes)} foto(s) pode ser classificada: {ultimo_erro}")
    return resumo


# O dia e o dia local (America/Recife). `desde` e a meia-noite local de (hoje - (dias - 1)).
SQL_AGREGAR = """
WITH janela AS (
  SELECT (((now() AT TIME ZONE 'America/Recife')::date - (%(dias)s::int - 1))::timestamp AT TIME ZONE 'America/Recife') AS desde
), l AS (
  SELECT sensor_id, (ts_utc AT TIME ZONE 'America/Recife')::date AS dia, max(unidade_id) AS unidade_id,
         count(*) AS n_leituras, max(nivel_agua_cm) AS nivel_max, avg(nivel_agua_cm) AS nivel_medio,
         percentile_cont(0.5) WITHIN GROUP (ORDER BY nivel_agua_cm) AS nivel_mediano
  FROM leituras_sensor, janela WHERE ts_utc >= janela.desde
  GROUP BY 1, 2
), f AS (
  SELECT sensor_id, (ts_utc AT TIME ZONE 'America/Recife')::date AS dia, count(*) AS n_fotos,
         count(*) FILTER (WHERE classe = ANY(%(validas)s)) AS n_classif,
         count(*) FILTER (WHERE classe = 'lixo') AS n_lixo,
         count(*) FILTER (WHERE classe = 'agua') AS n_agua
  FROM fotos_sensor, janela WHERE ts_utc >= janela.desde
  GROUP BY 1, 2
)
INSERT INTO sensor_dia (sensor_id, dia, unidade_id, n_leituras, nivel_max_cm, nivel_medio_cm, nivel_mediano_cm,
                        n_fotos, n_fotos_classif, n_fotos_lixo, n_fotos_agua, atualizado_em)
SELECT COALESCE(l.sensor_id, f.sensor_id), COALESCE(l.dia, f.dia), COALESCE(l.unidade_id, s.unidade_id),
       COALESCE(l.n_leituras, 0), l.nivel_max, l.nivel_medio, l.nivel_mediano,
       COALESCE(f.n_fotos, 0), COALESCE(f.n_classif, 0), COALESCE(f.n_lixo, 0), COALESCE(f.n_agua, 0), now()
FROM l FULL JOIN f ON f.sensor_id = l.sensor_id AND f.dia = l.dia
LEFT JOIN sensores s ON s.sensor_id = COALESCE(l.sensor_id, f.sensor_id)
ON CONFLICT (sensor_id, dia) DO UPDATE SET
  unidade_id = EXCLUDED.unidade_id, n_leituras = EXCLUDED.n_leituras, nivel_max_cm = EXCLUDED.nivel_max_cm,
  nivel_medio_cm = EXCLUDED.nivel_medio_cm, nivel_mediano_cm = EXCLUDED.nivel_mediano_cm,
  n_fotos = EXCLUDED.n_fotos, n_fotos_classif = EXCLUDED.n_fotos_classif, n_fotos_lixo = EXCLUDED.n_fotos_lixo,
  n_fotos_agua = EXCLUDED.n_fotos_agua, atualizado_em = EXCLUDED.atualizado_em
"""


def agregar_sensor_dia(conn, dias=DIAS_PADRAO):
    """Recalcula sensor_dia para os ultimos `dias` dias locais. Devolve o numero de linhas gravadas."""
    if dias < 1:
        raise ValueError("dias deve ser >= 1")
    with conn.cursor() as cur:
        cur.execute(SQL_AGREGAR, {"dias": dias, "validas": list(CLASSES)})
        gravadas = cur.rowcount
    conn.commit()
    return gravadas
