"""Inferencia do risco de hoje: chama a API (que carrega o modelo do MLflow Registry) e grava em previsoes.

Usado pela DAG dags/pluvia_inferencia.py. A previsao em si vive so na API, entao treino, API e DAG nao divergem.
Funciona com qualquer conexao DB-API.
"""
import json

import requests

ROTULO = "estrito"                                   # alvo dos modelos: alagou_estrito


class APIIndisponivel(RuntimeError):
    """A API nao respondeu ou recusou o lote: a tarefa deve falhar e ser tentada de novo."""


def prever_via_api(linhas, cenario_modelo, api_url, timeout=120, sessao=requests):
    """POST /previsao/lote. Devolve {"modelo", "versao", "resultados": [{bairro, probabilidade, nivel_risco}]}."""
    try:
        r = sessao.post(f"{api_url.rstrip('/')}/previsao/lote", json={"cenario_modelo": cenario_modelo, "linhas": linhas},
                        timeout=timeout)
    except requests.RequestException as erro:
        raise APIIndisponivel(f"API fora do ar: {erro}") from erro
    if r.status_code != 200:
        raise APIIndisponivel(f"API respondeu {r.status_code}: {r.text[:300]}")
    resposta = r.json()
    if len(resposta["resultados"]) != len(linhas):
        raise APIIndisponivel(f"API devolveu {len(resposta['resultados'])} resultados para {len(linhas)} linhas")
    return resposta


SQL_PREVISAO = """
    INSERT INTO previsoes (unidade_id, gerada_em, data_alvo, rotulo, probabilidade, nivel_risco, modelo_versao,
                           cenario, modelo_nome, run_id, features)
    SELECT u.unidade_id, now(), %(data_alvo)s, %(rotulo)s, %(probabilidade)s, %(nivel)s, %(versao)s,
           %(cenario)s, %(modelo)s, %(run_id)s, %(features)s::jsonb
    FROM unidades u WHERE u.nome_exibicao = %(bairro)s
    ON CONFLICT (run_id, unidade_id, rotulo, modelo_nome, cenario) DO UPDATE SET
      gerada_em = now(), probabilidade = EXCLUDED.probabilidade, nivel_risco = EXCLUDED.nivel_risco,
      modelo_versao = EXCLUDED.modelo_versao, features = EXCLUDED.features
"""


def gravar_previsoes(conn, run_id, data_alvo, cenario, linhas, resposta):
    """Grava uma previsao por bairro. Rodar de novo com o mesmo run_id (retentativa) atualiza, nao duplica."""
    registros = []
    for linha, res in zip(linhas, resposta["resultados"]):
        if res["bairro"] != linha["bairro"]:
            raise ValueError(f"resultado fora de ordem: {res['bairro']} != {linha['bairro']}")
        features = {k: v for k, v in linha.items() if k not in ("bairro", "data_alvo")}
        registros.append({"data_alvo": data_alvo, "rotulo": ROTULO, "probabilidade": res["probabilidade"],
                          "nivel": res["nivel_risco"], "versao": str(resposta["versao"]), "cenario": cenario,
                          "modelo": resposta["modelo"], "run_id": run_id, "bairro": linha["bairro"],
                          "features": json.dumps(features, allow_nan=False)})
    with conn.cursor() as cur:
        cur.executemany(SQL_PREVISAO, registros)
    conn.commit()
    return len(registros)
