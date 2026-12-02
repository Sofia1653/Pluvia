"""Carrega o dataset historico no Postgres e cadastra os bairros (unidades) e o bairro do sensor.

Idempotente: pode rodar de novo sem duplicar nada.
  1. dataset_historico: importado de csv/dataset_ml_bairro_dia_completo.csv, se a tabela ainda nao existir.
  2. unidades: um registro por bairro do dataset (a tabela nasce vazia no schema.sql).
  3. sensores.unidade_id: liga os sensores sem bairro ao bairro de PLUVIA_BAIRRO_SENSOR (padrao: Afogados).
"""
import os
import unicodedata

import pandas as pd
from sqlalchemy import create_engine, inspect, text

BAIRRO_SENSOR_PADRAO = "Afogados"


def chave(nome):
    """Mesma regra do ETL: minusculo e sem acento."""
    sem_acento = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode()
    return sem_acento.strip().lower()


def importar_dataset(engine):
    if inspect(engine).has_table("dataset_historico"):
        print("Dataset historico ja importado.")
        return
    df = pd.read_csv("csv/dataset_ml_bairro_dia_completo.csv")
    df["data"] = pd.to_datetime(df["data"]).dt.date
    with engine.begin() as conexao:
        df.to_sql("dataset_historico", conexao, if_exists="fail", index=False, chunksize=1000)
        conexao.execute(text("""
            CREATE INDEX idx_dataset_bairro_data
            ON dataset_historico (LOWER(bairro), data)
        """))
    print(f"{len(df)} registros importados com sucesso.")


def cadastrar_unidades(engine):
    with engine.begin() as conexao:
        bairros = conexao.execute(text(
            "SELECT bairro, MODE() WITHIN GROUP (ORDER BY regional) FROM dataset_historico GROUP BY bairro"
        )).fetchall()
        for nome, regional in bairros:
            conexao.execute(text("""
                INSERT INTO unidades (nome_key, nome_exibicao, regional, no_modelo)
                VALUES (:k, :n, :r, true)
                ON CONFLICT (nome_key) DO NOTHING
            """), {"k": chave(nome), "n": nome, "r": regional})
    print(f"{len(bairros)} bairros cadastrados em unidades.")


def vincular_sensores(engine, bairro):
    with engine.begin() as conexao:
        unidade = conexao.execute(text("SELECT unidade_id FROM unidades WHERE nome_key = :k"),
                                  {"k": chave(bairro)}).scalar()
        if unidade is None:
            raise SystemExit(f"Bairro '{bairro}' nao existe no dataset; ajuste PLUVIA_BAIRRO_SENSOR.")
        atualizados = conexao.execute(text(
            "UPDATE sensores SET unidade_id = :u WHERE unidade_id IS NULL"), {"u": unidade}).rowcount
    print(f"{atualizados} sensor(es) vinculado(s) ao bairro {bairro}.")


def main():
    url = os.environ["PLUVIA_DB_URL"].replace("postgresql://", "postgresql+psycopg://", 1)
    engine = create_engine(url)
    importar_dataset(engine)
    cadastrar_unidades(engine)
    vincular_sensores(engine, os.environ.get("PLUVIA_BAIRRO_SENSOR", BAIRRO_SENSOR_PADRAO))


if __name__ == "__main__":
    main()
