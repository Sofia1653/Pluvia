"""DAG de preparacao: monta os dados de campo por sensor e dia e cruza o que o modelo previu com o que o sensor e a foto mediram.

1. montar_dados_campo: chuva (Open-Meteo), mare, nivel do sensor, fotos e a previsao do dia -> dados_campo_dia (upsert dos ultimos 7 dias).
   A tabela e a "tabela pronta para treino e validacao com dados de campo": notebooks, scripts de treino e o MLflow a leem com
   `campo.carregar_dados_campo(conn)`.
2. cruzar_previsao_sensor: marca "modelo subestimou", "alarme sem confirmacao" e "foto e ultrassom divergem" (src/validacao.py).

Roda de hora em hora, depois da ingestao e da inferencia. Idempotente. Se falhar de vez, avisa por e-mail (src/alertas_dag.py).
A DAG nasce pausada: ative-a na interface do Airflow.
"""
import os
from datetime import datetime, timedelta

import psycopg2
from airflow import DAG
from airflow.operators.python import PythonOperator

import alertas_dag
import campo

DIAS = 7


def _conectar():
    return psycopg2.connect(os.environ["PLUVIA_DB_URL"])


def montar_dados_campo():
    with _conectar() as conn:
        n = campo.atualizar_dados_campo(conn, DIAS)
    print(f"dados_campo_dia: {n} linha(s) (sensor x dia) gravada(s)")
    return n


def cruzar_previsao_sensor():
    with _conectar() as conn:
        resumo = campo.cruzar_previsao_sensor(conn, DIAS)
    print(f"validacao cruzada: {resumo}")
    return resumo


with DAG(
    dag_id="pluvia_preparacao",
    description="Dados de campo por sensor e dia e validacao cruzada previsao x sensor x foto",
    start_date=datetime(2026, 12, 1),
    schedule="20 * * * *",
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 3, "retry_delay": timedelta(minutes=2), "retry_exponential_backoff": True,
                  "on_failure_callback": alertas_dag.notificar_falha},
    tags=["pluvia", "preparacao", "validacao"],
) as dag:
    montar = PythonOperator(task_id="montar_dados_campo", python_callable=montar_dados_campo)
    cruzar = PythonOperator(task_id="cruzar_previsao_sensor", python_callable=cruzar_previsao_sensor)
    montar >> cruzar
