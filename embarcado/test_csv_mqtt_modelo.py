import json
import tempfile
import unittest
from pathlib import Path

import csv_mqtt_modelo as m

CSV = """bairro,data,chuva_dia_mm,chuva_d1_mm,mare_max_dia_m,alagou,alagou_estrito
Afogados,2019-06-01,10.5,,2.1,0,0
Afogados,2019-06-02,80,10.5,2.3,1,1
Boa Viagem,2019-06-02,70,9,2.3,1,0
afogados,2019-06-03,nan,80,2.0,0,0
"""


class LerCsvTest(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory()
        self.caminho = Path(self.pasta.name) / "d.csv"
        self.caminho.write_text(CSV, encoding="utf-8")

    def tearDown(self):
        self.pasta.cleanup()

    def test_converte_numeros_e_ausentes(self):
        linha = m.ler_csv(self.caminho, quantidade=1)[0]
        self.assertEqual(linha["bairro"], "Afogados")
        self.assertEqual(linha["data"], "2019-06-01")
        self.assertEqual(linha["chuva_dia_mm"], 10.5)
        self.assertIsNone(linha["chuva_d1_mm"])
        self.assertIsNone(m.ler_csv(self.caminho, inicio=3, quantidade=1)[0]["chuva_dia_mm"])

    def test_filtros(self):
        self.assertEqual(len(m.ler_csv(self.caminho, quantidade=0, bairro="AFOGADOS")), 3)
        datas = [l["data"] for l in m.ler_csv(self.caminho, quantidade=0, de="2019-06-02", ate="2019-06-02")]
        self.assertEqual(datas, ["2019-06-02", "2019-06-02"])
        alagou = m.ler_csv(self.caminho, quantidade=0, so_alagou=True)
        self.assertEqual([(l["bairro"], l["data"]) for l in alagou], [("Afogados", "2019-06-02")])
        self.assertEqual(m.ler_csv(self.caminho, inicio=1, quantidade=2, bairro="afogados")[0]["data"], "2019-06-02")

    def test_rotulo_nao_vai_para_o_modelo(self):
        entrada, real = m.separar_rotulos(m.ler_csv(self.caminho, inicio=1, quantidade=1)[0])
        self.assertEqual(real, 1)
        self.assertFalse(any(c.startswith("alagou") for c in entrada))

    def test_lotes(self):
        self.assertEqual(list(m.em_lotes([1, 2, 3, 4, 5], 2)), [[1, 2], [3, 4], [5]])


class ProcessarLoteTest(unittest.TestCase):
    def test_resposta_do_modelo_volta_com_lote_e_data(self):
        chamadas = []

        def prever(linhas, cenario):
            chamadas.append((linhas, cenario))
            return {"modelo": "pluvia_A", "versao": "3",
                    "resultados": [{"bairro": l["bairro"], "probabilidade": 0.2, "nivel_risco": 1} for l in linhas]}

        pedido = {"lote_id": "x1", "cenario_modelo": "A", "linhas": [{"bairro": "Afogados", "data": "2019-06-02"}]}
        resposta = m.processar_lote(json.dumps(pedido).encode(), prever)
        self.assertEqual(chamadas[0][1], "A")
        self.assertEqual(resposta["lote_id"], "x1")
        self.assertEqual(resposta["versao"], "3")
        self.assertEqual(resposta["resultados"][0]["data"], "2019-06-02")

    def test_erros_viram_resposta_sem_derrubar_a_ponte(self):
        def falha(linhas, cenario):
            raise RuntimeError("API respondeu 503")

        casos = [b"nao e json", b"[1]", json.dumps({"lote_id": "a", "linhas": []}).encode(),
                 json.dumps({"lote_id": "b", "cenario_modelo": "C", "linhas": [{}]}).encode(),
                 json.dumps({"lote_id": "c", "linhas": [{}] * (m.LIMITE_LOTE + 1)}).encode()]
        for payload in casos:
            self.assertIn("erro", m.processar_lote(payload, falha))
        resposta = m.processar_lote(json.dumps({"lote_id": "d", "linhas": [{"bairro": "X"}]}).encode(), falha)
        self.assertEqual(resposta["lote_id"], "d")
        self.assertIn("503", resposta["erro"])

    def test_quantidade_de_resultados_diferente_e_erro(self):
        resposta = m.processar_lote(json.dumps({"lote_id": "e", "linhas": [{}, {}]}).encode(),
                                    lambda l, c: {"resultados": [{}]})
        self.assertIn("erro", resposta)


class PonteTest(unittest.TestCase):
    def test_ponte_usa_id_fixo_e_sessao_persistente(self):
        cliente = m.criar_cliente_ponte()
        self.assertEqual(cliente._client_id, m.ID_PONTE.encode())
        self.assertFalse(cliente._clean_session)


class ResumoTest(unittest.TestCase):
    def test_conta_acertos_e_ignora_sem_rotulo(self):
        r = m.resumo([(2, 1), (0, 1), (1, 0), (0, 0), (3, None)])
        self.assertEqual(r, {"comparadas": 4, "vp": 1, "fp": 1, "fn": 1, "vn": 1})


if __name__ == "__main__":
    unittest.main()
