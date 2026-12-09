"""Grava no banco a chuva (Open-Meteo) e a mare (harmonica) recentes e futuras proximas, para o pipeline de inferencia.

Usado pela DAG dags/pluvia_clima.py. Funciona com qualquer conexao DB-API (psycopg2 no Airflow). Idempotente:
rodar de novo atualiza as mesmas horas (a previsao do Open-Meteo e revisada conforme a hora chega), sem duplicar.
"""
from datetime import datetime, timedelta, timezone

import chuva
import mare

FONTE_ID = "F18"                                      # Open-Meteo; acrescentar em csv/fontes_de_dados.csv

SQL_FONTE = """
    INSERT INTO fontes (fonte_id, nome, orgao, url, licenca, qualidade, coletado_em)
    VALUES (%(f)s, 'Chuva horaria Open-Meteo (reanalise e previsao) no ponto da estacao A301', 'Open-Meteo',
            'https://open-meteo.com/en/docs', 'CC-BY 4.0',
            'Subestima o INMET A301 (total diario cerca de 22 por cento menor; pico horario cerca de 64 por cento menor); usar com cautela', now())
    ON CONFLICT (fonte_id) DO NOTHING
"""
SQL_ESTACAO = "INSERT INTO estacoes (fonte_id, codigo, tipo) VALUES (%(f)s, %(c)s, 'chuva') ON CONFLICT (fonte_id, codigo) DO NOTHING"
SQL_ID_ESTACAO = "SELECT estacao_id FROM estacoes WHERE fonte_id = %(f)s AND codigo = %(c)s"
SQL_CHUVA = """
    INSERT INTO observacoes_chuva (estacao_id, ts_utc, precip_mm) VALUES (%s, %s, %s)
    ON CONFLICT (estacao_id, ts_utc) DO UPDATE SET precip_mm = EXCLUDED.precip_mm
"""
SQL_MARE = """
    INSERT INTO mare_prevista (ts_utc, altura_m) VALUES (%s, %s)
    ON CONFLICT (ts_utc) DO UPDATE SET altura_m = EXCLUDED.altura_m
"""


def hoje_local():
    return datetime.now(mare.UTC_RECIFE).date()


def id_estacao_chuva(conn):
    """Cadastra (se preciso) a fonte e a estacao do Open-Meteo e devolve o estacao_id."""
    p = {"f": FONTE_ID, "c": chuva.CODIGO_ESTACAO}
    with conn.cursor() as cur:
        cur.execute(SQL_FONTE, p)
        cur.execute(SQL_ESTACAO, p)
        cur.execute(SQL_ID_ESTACAO, p)
        estacao_id = cur.fetchone()[0]
    conn.commit()
    return estacao_id


def atualizar_chuva(conn, sessao=chuva.requests):
    """Busca 31 dias de chuva horaria (+ previsao) e grava em observacoes_chuva. Devolve um resumo."""
    horas = chuva.buscar_chuva_horaria(sessao=sessao)
    if not horas:
        raise chuva.OpenMeteoIndisponivel("Open-Meteo nao devolveu nenhuma hora")
    estacao_id = id_estacao_chuva(conn)
    linhas = [(estacao_id, t, mm) for t, mm in sorted(horas.items())]
    with conn.cursor() as cur:
        cur.executemany(SQL_CHUVA, linhas)
    conn.commit()
    return {"horas": len(linhas), "primeira": linhas[0][1].isoformat(), "ultima": linhas[-1][1].isoformat()}


def atualizar_mare(conn, hoje=None, dias_antes=1, dias_depois=7):
    """Calcula a mare horaria de (hoje - dias_antes) ate (hoje + dias_depois) e grava em mare_prevista."""
    hoje = hoje or hoje_local()
    inicio = hoje - timedelta(days=dias_antes)
    linhas = mare.mare_horaria(inicio, dias_antes + dias_depois + 1)
    with conn.cursor() as cur:
        cur.executemany(SQL_MARE, linhas)
    conn.commit()
    return len(linhas)
