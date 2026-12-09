"""DAG de inferencia: monta as variaveis de hoje por bairro, preve pela API e grava em previsoes.

1. preparar_features: chuva (Open-Meteo, DAG pluvia_clima), mare (harmonica) e caracteristicas do bairro -> uma linha por bairro.
2. inferir: POST /previsao/lote da API, que carrega o modelo do MLflow Registry (alias campeao) e devolve probabilidade e nivel 0-3.
3. gravar_previsoes: uma linha por bairro em previsoes (com cenario, modelo, versao e as variaveis usadas).

Roda de hora em hora, 10 minutos depois da pluvia_clima. Disparo manual aceita parametros:
  cenario: real (padrao) | chuva_moderada | chuva_forte | chuva_extrema  -> para demonstracao; fica gravado em previsoes.cenario
  modelo:  B (padrao, so acumulados de chuva) | A (usa tambem a chuva do dia e o pico horario)
Falha, em vez de prever com valores imputados, se faltar chuva ou mare. A DAG nasce pausada: ative-a na interface.
"""
import os
from datetime import datetime, timedelta

import psycopg2
from airflow import DAG
from airflow.models.param import Param
from airflow.operators.python import PythonOperator

import cenarios
import alertas_dag
import clima
import features_hoje
import inferencia

API_URL = os.environ.get("PLUVIA_API_URL", "http://api:8000")


def _conectar():
    return psycopg2.connect(os.environ["PLUVIA_DB_URL"])


def preparar_features(params):
    dia = clima.hoje_local()
    with _conectar() as conn:
        linhas = features_hoje.montar_features(conn, dia, params["cenario"], params["modelo"])
    print(f"{len(linhas)} bairros, dia {dia}, cenario {params['cenario']}, modelo {params['modelo']}")
    return {"dia": dia.isoformat(), "cenario": params["cenario"], "modelo": params["modelo"], "linhas": linhas}


def inferir(ti):
    entrada = ti.xcom_pull(task_ids="preparar_features")
    resposta = inferencia.prever_via_api(entrada["linhas"], entrada["modelo"], API_URL)
    niveis = [r["nivel_risco"] for r in resposta["resultados"]]
    print(f"{resposta['modelo']} v{resposta['versao']}: niveis {[niveis.count(n) for n in range(4)]} (bairros nos niveis 0-3)")
    return resposta


def gravar_previsoes(ti, run_id):
    entrada = ti.xcom_pull(task_ids="preparar_features")
    resposta = ti.xcom_pull(task_ids="inferir")
    with _conectar() as conn:
        n = inferencia.gravar_previsoes(conn, run_id, entrada["dia"], entrada["cenario"], entrada["linhas"], resposta)
    print(f"previsoes: {n} linha(s) gravada(s)")
    return n


with DAG(
    dag_id="pluvia_inferencia",
    description="Preve o risco de alagamento de hoje por bairro e grava em previsoes",
    start_date=datetime(2026, 12, 1),
    schedule="15 * * * *",
    catchup=False,
    max_active_runs=1,
    params={"cenario": Param("real", enum=cenarios.nomes(), description="real, ou cenario de chuva para a demonstracao"),
            "modelo": Param("B", enum=["A", "B"], description="B: acumulados de chuva; A: inclui a chuva do dia")},
    default_args={"retries": 3, "retry_delay": timedelta(minutes=2), "retry_exponential_backoff": True, "on_failure_callback": alertas_dag.notificar_falha},
    tags=["pluvia", "inferencia"],
) as dag:
    p = PythonOperator(task_id="preparar_features", python_callable=preparar_features)
    i = PythonOperator(task_id="inferir", python_callable=inferir, execution_timeout=timedelta(minutes=5))
    g = PythonOperator(task_id="gravar_previsoes", python_callable=gravar_previsoes)
    p >> i >> g
