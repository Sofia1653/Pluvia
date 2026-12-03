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
