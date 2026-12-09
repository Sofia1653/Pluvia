from fastapi.testclient import TestClient
from api.main import app
from io import BytesIO
from PIL import Image

client = TestClient(app)


def test_saude():
    resposta = client.get("/saude")

    assert resposta.status_code == 200

    dados = resposta.json()

    assert dados["status"] == "ok"
    assert dados["banco"] == "ok"
    assert dados["broker"] == "ok"
    assert dados["mlflow"] == "ok"
    assert dados["modelo"] == "ok"


def test_leituras():
    resposta = client.get("/leituras?limite=5")

    assert resposta.status_code == 200
    assert isinstance(resposta.json(), list)
    assert len(resposta.json()) <= 5


def test_leituras_limite_invalido():
    resposta = client.get("/leituras?limite=0")

    assert resposta.status_code == 422


def test_metricas():
    resposta = client.get("/metricas")

    assert resposta.status_code == 200

    dados = resposta.json()

    assert dados["modelo"] == "risco_alagamento"
    assert dados["alias"] == "campeao"
    assert "pr_auc" in dados["metricas"]
    assert "roc_auc" in dados["metricas"]
    assert "recall_top1" in dados["metricas"]


def test_risco():
    resposta = client.post("/risco", json={
        "bairro": "Aflitos",
        "data": "2014-04-22"
    })

    assert resposta.status_code == 200

    dados = resposta.json()

    assert 0 <= dados["probabilidade"] <= 1
    assert 0 <= dados["nivel_risco"] <= 3
    assert "nivel_agua_cm" in dados
    assert "versao" in dados


def test_risco_bairro_inexistente():
    resposta = client.post("/risco", json={
        "bairro": "BairroInexistente",
        "data": "2014-04-22"
    })

    assert resposta.status_code == 404


def test_risco_bairro_vazio():
    resposta = client.post("/risco", json={
        "bairro": "",
        "data": "2014-04-22"
    })

    assert resposta.status_code == 422


def test_risco_data_invalida():
    resposta = client.post("/risco", json={
        "bairro": "Aflitos",
        "data": "data-invalida"
    })

    assert resposta.status_code == 422


def test_imagem():
    imagem = BytesIO()
    Image.new("RGB", (224, 224), "blue").save(imagem, format="PNG")
    imagem.seek(0)

    resposta = client.post("/imagem", files={
        "arquivo": ("teste.png", imagem, "image/png")
    })

    assert resposta.status_code == 200

    dados = resposta.json()

    assert dados["classe"] in ["lixo", "agua", "normal", "fora"]
    assert 0 <= dados["confianca"] <= 1
    assert 0 <= dados["nivel_minimo"] <= 3


def test_imagem_formato_invalido():
    resposta = client.post("/imagem", files={
        "arquivo": ("teste.txt", b"teste", "text/plain")
    })

    assert resposta.status_code == 415

def _linha_valida(cenario="B"):
    from api.main import carregar_modelo, client as mlflow_client, MODELOS_POR_CENARIO, MODEL_ALIAS

    nome = MODELOS_POR_CENARIO[cenario]
    versao = mlflow_client.get_model_version_by_alias(nome, MODEL_ALIAS)
    modelo = carregar_modelo(nome, versao.version)
    return {"bairro": "Afogados", **{c: 1.0 for c in modelo.features}}


def test_lote():
    resposta = client.post("/previsao/lote", json={"cenario_modelo": "B", "linhas": [_linha_valida("B")] * 2})

    assert resposta.status_code == 200

    dados = resposta.json()

    assert dados["cenario_modelo"] == "B"
    assert dados["modelo"] == "risco_alagamento_cenario_B"
    assert len(dados["resultados"]) == 2
    assert all(r["bairro"] == "Afogados" and 0 <= r["probabilidade"] <= 1 and 0 <= r["nivel_risco"] <= 3
               for r in dados["resultados"])


def test_lote_aceita_valor_ausente():
    linha = _linha_valida("B")
    linha["dias_desde_ultimo_alag"] = None

    resposta = client.post("/previsao/lote", json={"cenario_modelo": "B", "linhas": [linha]})

    assert resposta.status_code == 200


def test_lote_coluna_ausente():
    linha = _linha_valida("B")
    del linha["chuva_ult7d_mm"]

    resposta = client.post("/previsao/lote", json={"cenario_modelo": "B", "linhas": [linha]})

    assert resposta.status_code == 422
    assert "chuva_ult7d_mm" in resposta.json()["detail"]


def test_lote_valor_nao_numerico():
    linha = _linha_valida("B")
    linha["chuva_d1_mm"] = "muita"

    assert client.post("/previsao/lote", json={"cenario_modelo": "B", "linhas": [linha]}).status_code == 422


def test_lote_vazio_ou_cenario_invalido():
    assert client.post("/previsao/lote", json={"cenario_modelo": "B", "linhas": []}).status_code == 422
    assert client.post("/previsao/lote", json={"cenario_modelo": "Z", "linhas": [{"bairro": "x"}]}).status_code == 422


# ----------------------------------------------------------------------------------------------- /risco: hoje e fusao
import pytest
import psycopg
from datetime import datetime, timedelta, timezone

from api import main as api_main

BAIRRO_TESTE = "Aflitos"            # sem sensor ligado: nao se mistura com o simulador nem com o ESP32
SENSOR_TESTE = "teste_fusao"
CENARIO_TESTE = "teste_api"


def _hoje():
    return datetime.now(api_main.UTC_RECIFE).date()


@pytest.fixture
def cenario_de_teste():
    """Previsao (nivel 1), leitura (20 cm) e foto classificada (agua, 0,9) de hoje para o bairro de teste."""
    with psycopg.connect(api_main.DB_URL) as con:
        unidade = con.execute("SELECT unidade_id FROM unidades WHERE nome_exibicao = %s", (BAIRRO_TESTE,)).fetchone()[0]
        con.execute("INSERT INTO sensores (sensor_id, alias_topico, unidade_id) VALUES (%s, %s, %s)", (SENSOR_TESTE, SENSOR_TESTE, unidade))
        con.execute("""INSERT INTO previsoes (unidade_id, gerada_em, data_alvo, rotulo, probabilidade, nivel_risco, modelo_versao,
                                              cenario, modelo_nome, run_id)
                       VALUES (%s, now(), %s, 'estrito', 0.01, 1, '7', %s, 'risco_alagamento_cenario_B', 'teste_api')""",
                    (unidade, _hoje(), CENARIO_TESTE))
        con.execute("INSERT INTO leituras_sensor (sensor_id, unidade_id, distancia_cm, nivel_agua_cm) VALUES (%s, %s, 10, 20)", (SENSOR_TESTE, unidade))
        con.execute("INSERT INTO fotos_sensor (sensor_id, caminho, bytes, classe, confianca) VALUES (%s, 'x.jpg', 1, 'agua', 0.9)", (SENSOR_TESTE,))
    yield
    with psycopg.connect(api_main.DB_URL) as con:
        con.execute("DELETE FROM fotos_sensor WHERE sensor_id = %s", (SENSOR_TESTE,))
        con.execute("DELETE FROM leituras_sensor WHERE sensor_id = %s", (SENSOR_TESTE,))
        con.execute("DELETE FROM previsoes WHERE run_id = 'teste_api'")
        con.execute("DELETE FROM sensores WHERE sensor_id = %s", (SENSOR_TESTE,))


def _risco_hoje(**extra):
    return client.post("/risco", json={"bairro": BAIRRO_TESTE, "data": _hoje().isoformat(), "cenario": CENARIO_TESTE, **extra})


def test_risco_hoje_funde_modelo_sensor_e_foto(cenario_de_teste):
    resposta = _risco_hoje()

    assert resposta.status_code == 200

    d = resposta.json()

    assert d["fonte_modelo"] == "previsoes" and d["cenario"] == CENARIO_TESTE
    assert (d["modelo"], d["versao"]) == ("risco_alagamento_cenario_B", "7")
    assert (d["nivel_modelo"], d["nivel_risco"]) == (1, 1)
    assert d["nivel_agua_cm"] == 20 and d["sensor_status"] == "ok" and d["nivel_sensor"] == 2      # 20 cm >= 15
    assert d["foto_classe"] == "agua" and d["nivel_foto"] == 2
    assert d["nivel_final"] == 2 and d["origens_final"] == ["sensor", "foto"]


def test_altura_cadastrada_do_sensor_muda_o_nivel(cenario_de_teste):
    d = _risco_hoje().json()

    assert d["altura_cm"] == 30 and d["nivel_agua_pct"] == 66.7 and d["nivel_sensor"] == 2      # 20 cm de 30 cm

    with psycopg.connect(api_main.DB_URL) as con:
        con.execute("UPDATE sensores SET altura_montagem_cm = 100 WHERE sensor_id = %s", (SENSOR_TESTE,))

    d = _risco_hoje().json()

    assert d["altura_cm"] == 100 and d["nivel_agua_pct"] == 20.0 and d["nivel_sensor"] == 0     # 20 cm de 100 cm
    assert d["nivel_final"] == 2 and d["origens_final"] == ["foto"]


def test_leitura_antiga_de_hoje_nao_conta_mas_aparece(cenario_de_teste):
    with psycopg.connect(api_main.DB_URL) as con:
        con.execute("UPDATE leituras_sensor SET ts_utc = now() - interval '2 hours' WHERE sensor_id = %s", (SENSOR_TESTE,))

    d = _risco_hoje().json()

    assert d["sensor_status"] == "desatualizado" and d["nivel_sensor"] is None and d["nivel_agua_cm"] == 20
    assert d["nivel_final"] == 2 and d["origens_final"] == ["foto"]


def test_foto_pouco_confiante_ou_antiga_nao_conta(cenario_de_teste):
    with psycopg.connect(api_main.DB_URL) as con:
        con.execute("UPDATE fotos_sensor SET confianca = 0.4 WHERE sensor_id = %s", (SENSOR_TESTE,))

    d = _risco_hoje().json()

    assert d["nivel_foto"] == 0 and d["nivel_final"] == 2 and d["origens_final"] == ["sensor"]

    with psycopg.connect(api_main.DB_URL) as con:
        con.execute("UPDATE fotos_sensor SET confianca = 0.9, ts_utc = now() - interval '2 hours' WHERE sensor_id = %s", (SENSOR_TESTE,))

    assert _risco_hoje().json()["nivel_foto"] is None


def test_risco_usa_o_modelo_pedido(cenario_de_teste):
    """Um disparo manual do modelo A (mais recente) nao troca o modelo de quem pede o B."""
    with psycopg.connect(api_main.DB_URL) as con:
        unidade = con.execute("SELECT unidade_id FROM unidades WHERE nome_exibicao = %s", (BAIRRO_TESTE,)).fetchone()[0]
        con.execute("""INSERT INTO previsoes (unidade_id, gerada_em, data_alvo, rotulo, probabilidade, nivel_risco, modelo_versao,
                                              cenario, modelo_nome, run_id)
                       VALUES (%s, now() + interval '1 second', %s, 'estrito', 0.5, 3, '1', %s, 'risco_alagamento', 'teste_api')""",
                    (unidade, _hoje(), CENARIO_TESTE))

    assert _risco_hoje().json()["modelo"] == "risco_alagamento"                       # sem pedido: a mais recente
    b = _risco_hoje(cenario_modelo="B").json()
    assert (b["modelo"], b["nivel_modelo"]) == ("risco_alagamento_cenario_B", 1)
    assert _risco_hoje(cenario_modelo="A").json()["nivel_modelo"] == 3
    assert _risco_hoje(cenario_modelo="Z").status_code == 422


def test_risco_historico_com_o_modelo_pedido():
    d = client.post("/risco", json={"bairro": "Aflitos", "data": "2014-04-22", "cenario_modelo": "B"}).json()

    assert d["fonte_modelo"] == "historico" and d["modelo"] == "risco_alagamento_cenario_B"

def test_risco_sem_previsao_do_cenario_ou_de_hoje():
    sem_cenario = client.post("/risco", json={"bairro": BAIRRO_TESTE, "data": _hoje().isoformat(), "cenario": "inexistente"})
    futuro = client.post("/risco", json={"bairro": BAIRRO_TESTE, "data": "2035-01-01"})

    assert sem_cenario.status_code == 404 and "cenario inexistente" in sem_cenario.json()["detail"]
    assert futuro.status_code == 404 and "pluvia_inferencia" in futuro.json()["detail"]


def test_risco_cenario_invalido():
    assert client.post("/risco", json={"bairro": BAIRRO_TESTE, "data": "2014-04-22", "cenario": "Maiusculas!"}).status_code == 422


def test_risco_historico_tem_os_tres_niveis():
    d = client.post("/risco", json={"bairro": "Aflitos", "data": "2014-04-22"}).json()

    assert d["fonte_modelo"] == "historico" and d["cenario"] == "real" and d["previsao_gerada_em"] is None
    assert d["nivel_final"] >= d["nivel_modelo"] and d["sensor_status"] == "sem_leitura" and d["nivel_sensor"] is None


def test_metricas_sem_prefixo_de_cenario():
    d = client.get("/metricas").json()

    assert d["cenario"] == "A" and "pr_auc" in d["metricas"] and not any(k.startswith("A_") for k in d["metricas"])


def test_metricas_do_cenario_b():
    d = client.get("/metricas?cenario=B").json()

    assert d["cenario"] == "B" and d["modelo"] == "risco_alagamento_cenario_B"
    assert "pr_auc" in d["metricas"] and not any(k.startswith("B_") for k in d["metricas"])


def test_metricas_cenario_invalido():
    assert client.get("/metricas?cenario=Z").status_code == 422
