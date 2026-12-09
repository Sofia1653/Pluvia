"""DAG de ingestao: classifica as fotos novas do sensor e agrega leituras e fotos por dia em sensor_dia.

1. classificar_fotos: fotos_sensor sem classe -> POST /imagem da API -> grava classe e confianca.
2. agregar_sensor_dia: nivel maximo/medio/mediano e contagem de fotos (lixo, agua) por sensor e dia local.

Idempotente: so toca fotos sem classe e recalcula os ultimos dias com upsert. A logica esta em src/ingestao.py.
A DAG nasce pausada (AIRFLOW__CORE__DAGS_ARE_PAUSED_AT_CREATION): ative-a na interface do Airflow.
"""
import os
from datetime import datetime, timedelta

import psycopg2
from airflow import DAG
from airflow.operators.python import PythonOperator

import alertas_dag
import ingestao

API_URL = os.environ.get("PLUVIA_API_URL", "http://api:8000")
DADOS_DIR = os.environ.get("PLUVIA_DADOS_DIR", "/opt/airflow/data")


def _conectar():
    return psycopg2.connect(os.environ["PLUVIA_DB_URL"])


def classificar_fotos():
    with _conectar() as conn:
        resumo = ingestao.classificar_fotos(conn, DADOS_DIR, API_URL)
    print(f"fotos: {resumo}")
    return resumo


def agregar_sensor_dia():
    with _conectar() as conn:
        n = ingestao.agregar_sensor_dia(conn)
    print(f"sensor_dia: {n} linha(s) gravada(s)")
    return n


with DAG(
    dag_id="pluvia_ingestao",
    description="Classifica fotos novas e agrega o sensor por dia",
    start_date=datetime(2026, 12, 1),
    schedule=timedelta(minutes=15),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 3, "retry_delay": timedelta(minutes=1), "retry_exponential_backoff": True, "on_failure_callback": alertas_dag.notificar_falha},
    tags=["pluvia", "ingestao"],
) as dag:
    fotos = PythonOperator(task_id="classificar_fotos", python_callable=classificar_fotos,
                           execution_timeout=timedelta(minutes=10))
    agregar = PythonOperator(task_id="agregar_sensor_dia", python_callable=agregar_sensor_dia)
    fotos >> agregar
