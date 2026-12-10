"""Testes dos endpoints /painel/... (front-end web). Rodam contra o banco, o MLflow e o Airflow do Compose, como test_api.py.

Cada teste cria o proprio sensor (teste_painel, no bairro Aflitos, sem ligacao com o simulador) e apaga tudo no final.
"""
from datetime import date, datetime, timedelta, timezone

import psycopg
import pytest
from fastapi.testclient import TestClient

from api import main as api_main
from api import painel
from api.main import app

client = TestClient(app)

SENSOR = "teste_painel"
BAIRRO = "Aflitos"
CENARIO = "teste_painel"
MODELO = "risco_alagamento_cenario_B"
ALTURA = 40.0


def _hoje():
    return datetime.now(painel.UTC_RECIFE).date()


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    """Sensor de 40 cm com tres leituras (5 cm, 20 cm e 30 cm de agua), uma foto 'agua', uma previsao nivel 1 e uma linha de dados de campo."""
    monkeypatch.setattr(painel, "DADOS_DIR", tmp_path)
    pasta = tmp_path / "imagens" / SENSOR
    pasta.mkdir(parents=True)
    (pasta / "a.jpg").write_bytes(b"\xff\xd8teste\xff\xd9")
    with psycopg.connect(api_main.DB_URL) as con:
        unidade = con.execute("SELECT unidade_id FROM unidades WHERE nome_exibicao = %s", (BAIRRO,)).fetchone()[0]
        con.execute("INSERT INTO sensores (sensor_id, alias_topico, unidade_id, altura_montagem_cm) VALUES (%s, %s, %s, %s)", (SENSOR, SENSOR, unidade, ALTURA))
        for segundos, distancia in ((120, 35.0), (60, 20.0), (5, 10.0)):
            con.execute("INSERT INTO leituras_sensor (sensor_id, unidade_id, ts_utc, distancia_cm, nivel_agua_cm) VALUES (%s, %s, now() - %s * interval '1 second', %s, %s)",
                        (SENSOR, unidade, segundos, distancia, ALTURA - distancia))
        foto_id = con.execute("INSERT INTO fotos_sensor (sensor_id, caminho, bytes, classe, confianca) VALUES (%s, %s, 9, 'agua', 0.9) RETURNING foto_id",
                              (SENSOR, f"imagens/{SENSOR}/a.jpg")).fetchone()[0]
        con.execute("""INSERT INTO previsoes (unidade_id, gerada_em, data_alvo, rotulo, probabilidade, nivel_risco, modelo_versao, cenario, modelo_nome, run_id)
                       VALUES (%s, now(), %s, 'estrito', 0.01, 1, '7', %s, %s, 'teste_painel')""", (unidade, _hoje(), CENARIO, MODELO))
        con.execute("""INSERT INTO dados_campo_dia (sensor_id, dia, unidade_id, n_leituras, nivel_sensor_max, nivel_foto_max, nivel_modelo_max,
                       modelo_subestimou, alarme_sem_confirmacao, foto_sensor_divergem) VALUES (%s, %s, %s, 3, 3, 0, 0, true, false, true)""", (SENSOR, _hoje(), unidade))
    yield {"foto_id": foto_id, "unidade": unidade}
    with psycopg.connect(api_main.DB_URL) as con:
        for sql in ("DELETE FROM dados_campo_dia WHERE sensor_id = %s", "DELETE FROM fotos_sensor WHERE sensor_id = %s",
                    "DELETE FROM leituras_sensor WHERE sensor_id = %s", "DELETE FROM sensores WHERE sensor_id = %s"):
            con.execute(sql, (SENSOR,))
        con.execute("DELETE FROM previsoes WHERE run_id = 'teste_painel'")


def _painel(**params):
    return client.get(f"/painel/sensores/{SENSOR}", params={"cenario": CENARIO, **params})


# ------------------------------------------------------------------ funcoes puras
def test_tamanho_do_balde_mantem_a_serie_curta():
    assert painel.tamanho_balde_s(date(2026, 12, 7), date(2026, 12, 7)) == 300        # 1 dia: 288 pontos
    assert painel.tamanho_balde_s(date(2026, 12, 1), date(2026, 12, 7)) == 1800       # 7 dias: 336 pontos
    assert painel.tamanho_balde_s(date(2026, 1, 1), date(2026, 12, 31)) == 86400      # ano inteiro: no maximo diario


def test_limpar_converte_para_json():
    import numpy as np
    import pandas as pd
    assert painel._limpar(float("nan")) is None
    assert painel._limpar(pd.NaT) is None
    assert painel._limpar(np.int64(3)) == 3 and isinstance(painel._limpar(np.int64(3)), int)
    assert painel._limpar(date(2026, 12, 7)) == "2026-12-07"
    assert painel._limpar("texto") == "texto"


# ------------------------------------------------------------------ ponto monitorado
def test_lista_de_sensores_traz_bairro_e_altura(ambiente):
    resposta = client.get("/painel/sensores")
    assert resposta.status_code == 200
    s = next(x for x in resposta.json() if x["sensor_id"] == SENSOR)
    assert (s["bairro"], s["altura_cm"]) == (BAIRRO, ALTURA)
    assert s["idade_s"] < 600


def test_painel_do_sensor_junta_leitura_serie_foto_modelo_e_status(ambiente):
    d = _painel().json()
    assert d["bairro"] == BAIRRO and d["altura_cm"] == ALTURA
    assert d["ultima"]["nivel_cm"] == 30 and d["ultima"]["nivel"] == 3 and d["ultima"]["desatualizada"] is False   # 30 cm de 40 = 75%
    assert d["periodo"]["n_leituras"] == 3 and d["periodo"]["leituras_em_alerta"] == 2                              # 20 e 10 cm de distancia
    assert d["nivel_maximo_hoje_cm"] == 30
    assert d["serie"] and d["serie"][-1]["nivel_max_cm"] == 30
    assert d["foto"]["classe"] == "agua" and d["foto"]["nivel"] == 2 and d["foto"]["url"].startswith("/painel/fotos/")
    assert d["modelo"]["nivel"] == 1 and d["modelo"]["versao"] == "7" and d["modelo"]["cenario"] == CENARIO
    assert d["status"] == {"nivel": 3, "origens": ["sensor"]}
    assert d["ponto"]["lat"] is not None


def test_limites_e_altura_ajustados_pelo_usuario_mudam_o_resultado(ambiente):
    d = _painel(atencao_pct=30, alerta_pct=60, critico_pct=90).json()
    assert d["ultima"]["nivel"] == 2 and d["periodo"]["leituras_em_alerta"] == 1                 # 75% fica abaixo de 90%; so 10 cm passa de 60%
    assert d["status"]["nivel"] == 2
    d = _painel(altura_cm=10).json()
    assert d["altura_cm"] == 10 and d["ultima"]["nivel_cm"] == 0 and d["ultima"]["nivel"] == 0   # fundo seco a 10 cm: nao ha agua


def test_leitura_antiga_nao_conta_para_o_status(ambiente):
    with psycopg.connect(api_main.DB_URL) as con:
        con.execute("UPDATE leituras_sensor SET ts_utc = ts_utc - interval '2 hours' WHERE sensor_id = %s", (SENSOR,))
    d = _painel(inicio=(_hoje() - timedelta(days=1)).isoformat()).json()
    assert d["ultima"]["desatualizada"] is True and d["ultima"]["nivel"] is None and d["status"] is None


def test_entradas_invalidas_e_sensor_desconhecido(ambiente):
    assert _painel(atencao_pct=60, alerta_pct=50, critico_pct=75).status_code == 422
    assert _painel(inicio="2026-12-10", fim="2026-12-01").status_code == 422
    assert _painel(altura_cm=1).status_code == 422
    assert client.get("/painel/sensores/nao_existe_mesmo").status_code == 404


def test_fotos_do_sensor_e_o_arquivo(ambiente):
    fotos = client.get(f"/painel/sensores/{SENSOR}/fotos").json()
    assert len(fotos) == 1 and fotos[0]["rotulo"] == "Agua acumulada"
    arquivo = client.get(fotos[0]["url"])
    assert arquivo.status_code == 200 and arquivo.headers["content-type"] == "image/jpeg" and arquivo.content == b"\xff\xd8teste\xff\xd9"


def test_foto_nunca_sai_da_pasta_de_dados(ambiente):
    with psycopg.connect(api_main.DB_URL) as con:
        fid = con.execute("INSERT INTO fotos_sensor (sensor_id, caminho, bytes) VALUES (%s, '../../../etc/passwd', 1) RETURNING foto_id", (SENSOR,)).fetchone()[0]
    assert client.get(f"/painel/fotos/{fid}").status_code == 404
    assert client.get("/painel/fotos/999999999").status_code == 404


# ------------------------------------------------------------------ risco por bairro e validacao
def test_previsoes_do_dia_com_o_mapa(ambiente):
    ex = client.get("/painel/previsoes/execucoes").json()
    assert {"cenario": CENARIO, "modelo": MODELO} == {k: v for k, v in next(e for e in ex if e["cenario"] == CENARIO).items() if k != "gerada_em"}
    d = client.get("/painel/previsoes", params={"cenario": CENARIO, "modelo": MODELO}).json()
    assert d["versao"] == "7" and d["contagem"]["1"] == 1 and d["em_alerta"] == 0
    b = d["bairros"][0]
    assert (b["bairro"], b["nivel"]) == (BAIRRO, 1) and b["lat"] is not None
    vazio = client.get("/painel/previsoes", params={"cenario": "inexistente", "modelo": MODELO}).json()
    assert vazio["bairros"] == [] and vazio["contagem"] == {"0": 0, "1": 0, "2": 0, "3": 0}


def test_historico_das_previsoes(ambiente):
    h = client.get("/painel/previsoes/historico", params={"bairro": BAIRRO, "cenario": CENARIO, "modelo": MODELO}).json()
    assert len(h) == 1 and h[0]["nivel"] == 1


def test_validacao_cruzada_explica_cada_divergencia(ambiente):
    d = client.get("/painel/validacao").json()
    linha = next(l for l in d["linhas"] if l["sensor_id"] == SENSOR)
    assert linha["marcas"] == {"modelo_subestimou": True, "alarme_sem_confirmacao": False, "foto_sensor_divergem": True}
    assert len(linha["explicacoes"]) == 2 and "Modelo subestimou" in linha["explicacoes"][0]
    assert d["resumo"]["modelo_subestimou"] >= 1 and d["resumo"]["dias_avaliados"] >= 1


# ------------------------------------------------------------------ modelo e sistema
def test_modelo_a_tem_tabela_de_eventos_por_nivel_e_o_b_avisa_que_nao_tem():
    a = client.get("/painel/modelo", params={"cenario": "A"}).json()
    assert a["cenario"] == "A" and "pr_auc" in a["metricas"] and len(a["niveis"]) == 4 and len(a["por_ano"]) >= 5
    b = client.get("/painel/modelo", params={"cenario": "B"}).json()
    assert b["modelo"] == MODELO and b["niveis"] is None and any("cenario A" in x for x in b["avisos"]) and b["por_ano"]


def test_figuras_do_modelo():
    for rota in ("painel.png", "importancia.png"):
        r = client.get(f"/painel/modelo/{rota}", params={"cenario": "B"})
        assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.content[:4] == b"\x89PNG"


def test_sistema_lista_os_servicos_e_as_dags():
    d = client.get("/painel/sistema").json()
    assert [s["id"] for s in d["servicos"]] == ["postgres", "broker", "coletor", "api", "mlflow", "airflow"]
    por_id = {s["id"]: s for s in d["servicos"]}
    assert por_id["postgres"]["ok"] is True and por_id["api"]["ok"] is True and por_id["mlflow"]["ok"] is True
    assert {x["dag"] for x in d["dags"]} >= {"pluvia_inferencia", "pluvia_ingestao"}


def test_banco_fora_do_ar_da_mensagem_e_o_sistema_continua_respondendo(monkeypatch):
    monkeypatch.setattr(painel, "DB_URL", "postgresql://x:x@127.0.0.1:1/x")
    r = client.get("/painel/sensores")
    assert r.status_code == 503 and "indisponivel" in r.json()["detail"]
    d = client.get("/painel/sistema").json()
    assert {s["id"]: s["ok"] for s in d["servicos"]}["postgres"] is False


# ------------------------------------------------------------------ o site estatico
def test_a_api_serve_o_front_end_na_raiz_sem_esconder_as_rotas_da_api():
    assert client.get("/docs").status_code == 200
    assert client.get("/saude").status_code == 200
    raiz = client.get("/")
    if painel_front_existe():
        assert raiz.status_code == 200 and "text/html" in raiz.headers["content-type"] and "PLUVIA" in raiz.text


def painel_front_existe():
    return api_main.FRONTEND_DIR.is_dir()
