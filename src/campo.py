"""Dados de campo por sensor e dia (tabela dados_campo_dia): o que o pipeline observou e o que o modelo previu, lado a lado.

Alimenta tres usos: (1) a tabela pronta para treino e validacao com dados de campo (chuva, mare, nivel do sensor, fotos e a previsao
do dia), que o notebook, o script de treino e o MLflow leem com `carregar_dados_campo`; (2) a validacao cruzada previsao x sensor
x foto (src/validacao.py); (3) o historico no dashboard. Usado pela DAG dags/pluvia_preparacao.py com qualquer conexao DB-API.

As duas etapas sao idempotentes: recalculam os ultimos `dias` dias com upsert.
"""
from datetime import timedelta

import chuva
import clima
import features_hoje
import fusao
import mare
import validacao

CLASSES_FOTO = ["lixo", "agua", "normal", "fora"]

SQL_BASE = """
WITH s AS (
  SELECT sd.sensor_id, sd.dia, sd.unidade_id, sd.n_leituras, sd.nivel_max_cm, sd.nivel_mediano_cm,
         sd.n_fotos_classif, sd.n_fotos_lixo, sd.n_fotos_agua,
         COALESCE(se.altura_montagem_cm, %(altura)s::real) AS altura_cm
  FROM sensor_dia sd LEFT JOIN sensores se ON se.sensor_id = sd.sensor_id
  WHERE sd.dia BETWEEN %(inicio)s AND %(fim)s
), f AS (
  SELECT sensor_id, (ts_utc AT TIME ZONE 'America/Recife')::date AS dia,
         max(CASE WHEN classe = 'agua' AND confianca >= %(conf)s THEN 2
                  WHEN classe = 'lixo' AND confianca >= %(conf)s THEN 1 ELSE 0 END) AS nivel_foto_max
  FROM fotos_sensor
  WHERE classe = ANY(%(classes)s) AND (ts_utc AT TIME ZONE 'America/Recife')::date BETWEEN %(inicio)s AND %(fim)s
  GROUP BY 1, 2
), p AS (
  SELECT unidade_id, data_alvo AS dia, max(probabilidade) AS prob_max, max(nivel_risco) AS nivel_max,
         (array_agg(modelo_nome ORDER BY gerada_em DESC))[1] AS modelo
  FROM previsoes WHERE cenario = 'real' AND data_alvo BETWEEN %(inicio)s AND %(fim)s
  GROUP BY 1, 2
)
SELECT s.sensor_id, s.dia, s.unidade_id, s.n_leituras, s.altura_cm, s.nivel_max_cm, s.nivel_mediano_cm,
       s.n_fotos_classif, s.n_fotos_lixo, s.n_fotos_agua, f.nivel_foto_max, p.prob_max, p.nivel_max, p.modelo
FROM s LEFT JOIN f ON f.sensor_id = s.sensor_id AND f.dia = s.dia
       LEFT JOIN p ON p.unidade_id = s.unidade_id AND p.dia = s.dia
"""
COLUNAS_BASE = ["sensor_id", "dia", "unidade_id", "n_leituras", "altura_cm", "nivel_max_cm", "nivel_mediano_cm",
                "n_fotos_classif", "n_fotos_lixo", "n_fotos_agua", "nivel_foto_max", "prob_modelo_max", "nivel_modelo_max",
                "modelo_nome"]

SQL_UPSERT = """
INSERT INTO dados_campo_dia (sensor_id, dia, unidade_id, chuva_dia_mm, chuva_max_1h_mm, chuva_d1_mm, chuva_ult3d_mm,
    chuva_ult7d_mm, chuva_ult15d_mm, chuva_ult30d_mm, mare_max_dia_m, mare_min_dia_m, mare_amp_dia_m, n_leituras, altura_cm,
    nivel_max_cm, nivel_mediano_cm, nivel_sensor_max, n_fotos_classif, n_fotos_lixo, n_fotos_agua, nivel_foto_max,
    prob_modelo_max, nivel_modelo_max, modelo_nome, atualizado_em)
VALUES (%(sensor_id)s, %(dia)s, %(unidade_id)s, %(chuva_dia_mm)s, %(chuva_max_1h_mm)s, %(chuva_d1_mm)s, %(chuva_ult3d_mm)s,
    %(chuva_ult7d_mm)s, %(chuva_ult15d_mm)s, %(chuva_ult30d_mm)s, %(mare_max_dia_m)s, %(mare_min_dia_m)s, %(mare_amp_dia_m)s,
    %(n_leituras)s, %(altura_cm)s, %(nivel_max_cm)s, %(nivel_mediano_cm)s, %(nivel_sensor_max)s, %(n_fotos_classif)s,
    %(n_fotos_lixo)s, %(n_fotos_agua)s, %(nivel_foto_max)s, %(prob_modelo_max)s, %(nivel_modelo_max)s, %(modelo_nome)s, now())
ON CONFLICT (sensor_id, dia) DO UPDATE SET
    unidade_id = EXCLUDED.unidade_id, chuva_dia_mm = EXCLUDED.chuva_dia_mm, chuva_max_1h_mm = EXCLUDED.chuva_max_1h_mm,
    chuva_d1_mm = EXCLUDED.chuva_d1_mm, chuva_ult3d_mm = EXCLUDED.chuva_ult3d_mm, chuva_ult7d_mm = EXCLUDED.chuva_ult7d_mm,
    chuva_ult15d_mm = EXCLUDED.chuva_ult15d_mm, chuva_ult30d_mm = EXCLUDED.chuva_ult30d_mm,
    mare_max_dia_m = EXCLUDED.mare_max_dia_m, mare_min_dia_m = EXCLUDED.mare_min_dia_m, mare_amp_dia_m = EXCLUDED.mare_amp_dia_m,
    n_leituras = EXCLUDED.n_leituras, altura_cm = EXCLUDED.altura_cm, nivel_max_cm = EXCLUDED.nivel_max_cm,
    nivel_mediano_cm = EXCLUDED.nivel_mediano_cm, nivel_sensor_max = EXCLUDED.nivel_sensor_max,
    n_fotos_classif = EXCLUDED.n_fotos_classif, n_fotos_lixo = EXCLUDED.n_fotos_lixo, n_fotos_agua = EXCLUDED.n_fotos_agua,
    nivel_foto_max = EXCLUDED.nivel_foto_max, prob_modelo_max = EXCLUDED.prob_modelo_max,
    nivel_modelo_max = EXCLUDED.nivel_modelo_max, modelo_nome = EXCLUDED.modelo_nome, atualizado_em = now()
"""
SQL_LER_NIVEIS = """
SELECT sensor_id, dia, nivel_sensor_max, nivel_modelo_max, nivel_foto_max FROM dados_campo_dia
WHERE dia BETWEEN %(inicio)s AND %(fim)s
"""
SQL_MARCAS = """
UPDATE dados_campo_dia SET modelo_subestimou = %(modelo_subestimou)s, alarme_sem_confirmacao = %(alarme_sem_confirmacao)s,
       foto_sensor_divergem = %(foto_sensor_divergem)s WHERE sensor_id = %(sensor_id)s AND dia = %(dia)s
"""


def _janela(dias, hoje):
    hoje = hoje or clima.hoje_local()
    return hoje - timedelta(days=dias - 1), hoje


def _clima_do_dia(horas, dia):
    c = chuva.features_chuva(horas, dia)
    m = mare.features_mare_dia(dia, c.pop("hora_pico_utc"))
    return {**{k: c[k] for k in ("chuva_dia_mm", "chuva_max_1h_mm", "chuva_d1_mm", "chuva_ult3d_mm", "chuva_ult7d_mm",
                                 "chuva_ult15d_mm", "chuva_ult30d_mm")},
            **{k: m[k] for k in ("mare_max_dia_m", "mare_min_dia_m", "mare_amp_dia_m")}}


def atualizar_dados_campo(conn, dias=7, hoje=None):
    """Recalcula os ultimos `dias` dias de dados de campo (um registro por sensor com leitura ou foto no dia). Devolve a quantidade."""
    inicio, fim = _janela(dias, hoje)
    with conn.cursor() as cur:
        cur.execute(SQL_BASE, {"inicio": inicio, "fim": fim, "altura": fusao.ALTURA_PADRAO_CM,
                               "conf": fusao.CONFIANCA_MIN_FOTO, "classes": CLASSES_FOTO})
        linhas = [dict(zip(COLUNAS_BASE, l)) for l in cur.fetchall()]
    if not linhas:
        return 0
    # a partir do dia mais antigo da janela: o acumulado de 30 dias dele vai ate 30 dias antes de `inicio`, nao de `fim`
    horas = features_hoje.carregar_chuva_horaria(conn, inicio)
    registros = []
    for l in linhas:
        l["nivel_sensor_max"] = fusao.nivel_agua(l["nivel_max_cm"], l["altura_cm"])
        if not l["n_fotos_classif"]:
            l["nivel_foto_max"] = None
        registros.append({**l, **_clima_do_dia(horas, l["dia"])})
    with conn.cursor() as cur:
        cur.executemany(SQL_UPSERT, registros)
    conn.commit()
    return len(registros)


def cruzar_previsao_sensor(conn, dias=7, hoje=None):
    """Marca, nos ultimos `dias` dias, onde modelo, sensor e foto divergem. Devolve a contagem de cada marca."""
    inicio, fim = _janela(dias, hoje)
    with conn.cursor() as cur:
        cur.execute(SQL_LER_NIVEIS, {"inicio": inicio, "fim": fim})
        dias_lidos = cur.fetchall()
    resumo = {"dias_avaliados": len(dias_lidos), "modelo_subestimou": 0, "alarme_sem_confirmacao": 0, "foto_sensor_divergem": 0}
    registros = []
    for sensor_id, dia, nivel_sensor, nivel_modelo, nivel_foto in dias_lidos:
        marcas = validacao.avaliar_dia(nivel_sensor, nivel_modelo, nivel_foto)
        for chave in ("modelo_subestimou", "alarme_sem_confirmacao", "foto_sensor_divergem"):
            resumo[chave] += bool(marcas[chave])
        registros.append({**marcas, "sensor_id": sensor_id, "dia": dia})
    if registros:
        with conn.cursor() as cur:
            cur.executemany(SQL_MARCAS, registros)
        conn.commit()
    return resumo


def carregar_dados_campo(conn):
    """Toda a tabela dados_campo_dia como DataFrame (para notebooks, scripts de treino e para registrar no MLflow)."""
    import pandas as pd
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM dados_campo_dia ORDER BY dia, sensor_id")
        colunas = [c[0] for c in cur.description]
        return pd.DataFrame(cur.fetchall(), columns=colunas)
