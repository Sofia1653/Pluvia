"""Monta as variaveis do modelo de risco para o dia de hoje, um registro por bairro.

Mesmas colunas do dataset de treino (nomes e definicoes do schema.sql). De onde vem cada grupo:
  chuva e mare ...... observacoes_chuva (Open-Meteo, DAG pluvia_clima) e src/mare.py
  bairro (fixas) .... ultima linha do bairro em dataset_historico (altitude, faixa marginal, area...)
  historico ......... NEUTRO: nao ha atendimentos da Defesa Civil depois de 2021, entao "nenhum alagamento nos ultimos
                      365 dias, nunca antes, nenhum bairro alagado ontem". E uma suposicao a declarar, nao um dado.
Funciona com qualquer conexao DB-API e nao depende de pandas (roda no Airflow).
"""
from datetime import datetime, timedelta, timezone

import chuva
import cenarios
import mare

FIXAS = ["area_km2", "alt_media_m", "alt_mediana_m", "alt_min_m", "alt_max_m", "alt_desvio_m", "alt_p10_m",
         "pct_pontos_abaixo_5m", "pct_area_faixa_marginal", "dist_faixa_media_m", "dist_faixa_min_m"]
HISTORICO_NEUTRO = {"n_alag_bairro_365d": 0, "n_alag_estrito_bairro_365d": 0, "n_bairros_alag_dia_anterior": 0,
                    "dias_desde_ultimo_alag": None, "dias_desde_ultimo_alag_estrito": None}
# o que o cenario B (sem a chuva do dia) exige; sem isso o modelo imputaria a mediana em silencio
OBRIGATORIAS_B = ["chuva_d1_mm", "chuva_ult3d_mm", "chuva_ult7d_mm", "chuva_ult15d_mm", "chuva_ult30d_mm",
                  "mare_max_dia_m", "mare_min_dia_m", "mare_amp_dia_m"]
OBRIGATORIAS_A = OBRIGATORIAS_B + ["chuva_dia_mm", "chuva_max_1h_mm"]

SQL_BAIRROS = f"""
    SELECT DISTINCT ON (bairro) bairro, {', '.join(FIXAS)}
    FROM dataset_historico ORDER BY bairro, data DESC
"""
SQL_CHUVA = """
    SELECT o.ts_utc, o.precip_mm FROM observacoes_chuva o JOIN estacoes e USING (estacao_id)
    WHERE e.codigo = %(codigo)s AND o.precip_mm IS NOT NULL AND o.ts_utc >= %(desde)s
"""


class DadosIncompletos(RuntimeError):
    """Faltam chuva ou mare para o dia: melhor falhar do que prever com valores imputados em silencio."""


def carregar_bairros(conn):
    with conn.cursor() as cur:
        cur.execute(SQL_BAIRROS)
        return [dict(zip(["bairro"] + FIXAS, linha)) for linha in cur.fetchall()]


def carregar_chuva_horaria(conn, dia):
    """Chuva horaria gravada (dict {instante_utc: mm}) dos 31 dias ate o fim de `dia`."""
    desde = datetime(dia.year, dia.month, dia.day, tzinfo=timezone.utc) - timedelta(days=32)
    with conn.cursor() as cur:
        cur.execute(SQL_CHUVA, {"codigo": chuva.CODIGO_ESTACAO, "desde": desde})
        return {t: float(mm) for t, mm in cur.fetchall()}


def variaveis_do_dia(horas, dia, cenario="real", modelo="B"):
    """Variaveis de chuva e mare (iguais para todos os bairros) do dia, ja com o cenario aplicado."""
    f = chuva.features_chuva(cenarios.aplicar_cenario(horas, dia, cenario), dia)
    f.update(mare.features_mare_dia(dia, f.pop("hora_pico_utc")))
    f["mes"] = dia.month
    faltando = [c for c in (OBRIGATORIAS_A if modelo == "A" else OBRIGATORIAS_B) if f.get(c) is None]
    if faltando:
        raise DadosIncompletos(f"faltam variaveis para {dia}: {', '.join(faltando)} "
                               "(a DAG pluvia_clima rodou? o Open-Meteo respondeu?)")
    return f


def montar_features(conn, dia, cenario="real", modelo="B"):
    """Uma linha por bairro: {'bairro', 'data_alvo', ...todas as variaveis}. `modelo` escolhe o que e obrigatorio."""
    horas = carregar_chuva_horaria(conn, dia)
    comuns = variaveis_do_dia(horas, dia, cenario, modelo)
    bairros = carregar_bairros(conn)
    if not bairros:
        raise DadosIncompletos("dataset_historico vazio: rode applications/api/importar_dataset.py")
    return [{**b, "data_alvo": dia.isoformat(), **HISTORICO_NEUTRO, **comuns} for b in bairros]
