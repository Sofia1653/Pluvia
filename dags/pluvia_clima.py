"""DAG de clima: atualiza a chuva (Open-Meteo) e a mare (harmonica) que alimentam a previsao de risco de hoje.

1. atualizar_chuva: 31 dias de chuva horaria + previsao -> observacoes_chuva (estacao OPENMETEO_RECIFE).
2. atualizar_mare: mare horaria de ontem a 7 dias a frente -> mare_prevista.

As duas sao idempotentes (upsert) e independentes. A logica esta em src/clima.py, src/chuva.py e src/mare.py.
A DAG nasce pausada: ative-a na interface do Airflow.
"""
import os
from datetime import datetime, timedelta

import psycopg2
from airflow import DAG
from airflow.operators.python import PythonOperator

import alertas_dag
import clima


def _conectar():
    return psycopg2.connect(os.environ["PLUVIA_DB_URL"])


def atualizar_chuva():
    with _conectar() as conn:
        resumo = clima.atualizar_chuva(conn)
    print(f"chuva: {resumo}")
    return resumo


def atualizar_mare():
    with _conectar() as conn:
        n = clima.atualizar_mare(conn)
    print(f"mare: {n} hora(s) gravada(s)")
    return n


with DAG(
    dag_id="pluvia_clima",
    description="Atualiza chuva (Open-Meteo) e mare (harmonica) para a previsao de hoje",
    start_date=datetime(2026, 12, 1),
    schedule="5 * * * *",
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 3, "retry_delay": timedelta(minutes=2), "retry_exponential_backoff": True, "on_failure_callback": alertas_dag.notificar_falha},
    tags=["pluvia", "clima"],
) as dag:
    PythonOperator(task_id="atualizar_chuva", python_callable=atualizar_chuva, execution_timeout=timedelta(minutes=5))
    PythonOperator(task_id="atualizar_mare", python_callable=atualizar_mare)
