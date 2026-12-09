import json
import re
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import cenarios
import chuva
import features_hoje
import inferencia

DIA = date(2026, 12, 3)


def chuva_zero(dias=32, valor=0.0):
    h = {}
    for k in range(dias):
        h.update({t: valor for t in chuva._horas_do_dia(DIA - timedelta(days=k))})
    return h


class Conexao:
    """Responde cada SELECT conforme o texto da consulta e registra o resto."""

    def __init__(self, bairros=(), horas=None):
        self.bairros = list(bairros)
        self.horas = horas if horas is not None else {}
        self.execucoes, self.lotes, self.commits, self._ultimo = [], [], 0, ""

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self._ultimo = " ".join(sql.split())
        self.execucoes.append((self._ultimo, params))

    def executemany(self, sql, linhas):
        self.lotes.append((" ".join(sql.split()), list(linhas)))

    def fetchall(self):
        if "FROM dataset_historico" in self._ultimo:
            return self.bairros
        return list(self.horas.items())

    def commit(self):
        self.commits += 1


def bairro(nome):
    return (nome,) + tuple(float(i) for i in range(len(features_hoje.FIXAS)))


class CenariosTest(unittest.TestCase):
    def test_real_nao_altera_nada(self):
        h = chuva_zero()
        self.assertEqual(cenarios.aplicar_cenario(h, DIA, "real"), h)

    def test_nao_altera_o_dicionario_de_entrada(self):
        h = chuva_zero()
        cenarios.aplicar_cenario(h, DIA, "chuva_forte")
        self.assertEqual(sum(h.values()), 0.0)

    def test_chuva_forte_define_os_totais_dos_dias_e_o_pico_as_15h(self):
        h = cenarios.aplicar_cenario(chuva_zero(), DIA, "chuva_forte")
        f = chuva.features_chuva(h, DIA)
        self.assertAlmostEqual(f["chuva_dia_mm"], 70.0, places=1)
        self.assertAlmostEqual(f["chuva_max_1h_mm"], 28.0, places=1)           # 40% de 70 mm
        self.assertEqual(f["hora_pico_utc"], datetime(2026, 12, 3, 18, tzinfo=timezone.utc))   # 15h em Recife = 18h UTC
        self.assertAlmostEqual(f["chuva_d1_mm"], 60.0, places=1)
        self.assertAlmostEqual(f["chuva_ult3d_mm"], 60 + 35 + 20, places=1)

    def test_chuva_extrema_fica_dentro_do_maximo_observado_no_treino(self):
        # maximos do INMET A301 em 2014-2021 (dataset de treino): dia 166, 3 dias 263, 7 dias 321, 30 dias 585, 45,6 mm/h
        f = chuva.features_chuva(cenarios.aplicar_cenario(chuva_zero(), DIA, "chuva_extrema"), DIA)
        self.assertLessEqual(f["chuva_dia_mm"], 166)
        self.assertLessEqual(f["chuva_max_1h_mm"], 45.6)
        self.assertLessEqual(f["chuva_ult3d_mm"], 263)
        self.assertLessEqual(f["chuva_ult7d_mm"], 321)
        self.assertLessEqual(f["chuva_ult30d_mm"], 585)
        self.assertGreater(f["chuva_ult3d_mm"], 200)                           # e e de fato extremo: ~p99,9 do treino
        self.assertGreater(f["chuva_ult30d_mm"], 400)                          # periodo chuvoso, nao so uma tempestade

    def test_cada_cenario_mais_forte_acumula_mais(self):
        totais = [chuva.features_chuva(cenarios.aplicar_cenario(chuva_zero(), DIA, n), DIA)["chuva_ult30d_mm"]
                  for n in ("real", "chuva_moderada", "chuva_forte", "chuva_extrema")]
        self.assertEqual(totais, sorted(totais))
        self.assertEqual(len(set(totais)), 4)

    def test_nome_desconhecido_e_erro(self):
        with self.assertRaises(ValueError):
            cenarios.aplicar_cenario({}, DIA, "dilubio")


class FeaturesHojeTest(unittest.TestCase):
    def test_uma_linha_por_bairro_com_historico_neutro_e_variaveis_do_dia(self):
        conn = Conexao([bairro("Afogados"), bairro("Ibura")], chuva_zero(valor=0.1))
        linhas = features_hoje.montar_features(conn, DIA)
        self.assertEqual([l["bairro"] for l in linhas], ["Afogados", "Ibura"])
        l = linhas[0]
        self.assertEqual(l["data_alvo"], "2026-12-03")
        self.assertEqual(l["mes"], 12)
        self.assertEqual((l["n_alag_bairro_365d"], l["n_bairros_alag_dia_anterior"]), (0, 0))
        self.assertIsNone(l["dias_desde_ultimo_alag"])
        self.assertAlmostEqual(l["chuva_d1_mm"], 2.4, places=1)                # 24 h x 0,1 mm
        self.assertAlmostEqual(l["chuva_ult30d_mm"], 72.0, places=1)
        self.assertLess(l["mare_min_dia_m"], l["mare_max_dia_m"])
        self.assertEqual(l["alt_media_m"], 1.0)                                # a 2a coluna fixa do bairro de teste

    def test_cenario_sobrescreve_a_chuva(self):
        conn = Conexao([bairro("Afogados")], chuva_zero())
        l = features_hoje.montar_features(conn, DIA, cenario="chuva_forte")[0]
        self.assertAlmostEqual(l["chuva_d1_mm"], 60.0, places=1)

    def test_sem_chuva_gravada_falha_em_vez_de_imputar(self):
        with self.assertRaises(features_hoje.DadosIncompletos) as e:
            features_hoje.montar_features(Conexao([bairro("Afogados")], {}), DIA)
        self.assertIn("chuva_d1_mm", str(e.exception))

    def test_cenario_a_exige_a_chuva_do_proprio_dia_e_b_nao(self):
        h = chuva_zero()
        for t in chuva._horas_do_dia(DIA)[:20]:
            del h[t]                                                           # hoje fica com 4 horas validas
        conn = Conexao([bairro("Afogados")], h)
        self.assertEqual(features_hoje.montar_features(conn, DIA, modelo="B")[0]["bairro"], "Afogados")
        with self.assertRaises(features_hoje.DadosIncompletos):
            features_hoje.montar_features(conn, DIA, modelo="A")

    def test_sem_bairros_pede_a_importacao_do_dataset(self):
        with self.assertRaises(features_hoje.DadosIncompletos) as e:
            features_hoje.montar_features(Conexao([], chuva_zero()), DIA)
        self.assertIn("importar_dataset", str(e.exception))

    def test_os_valores_sao_serializaveis_em_json_para_o_xcom_do_airflow(self):
        linhas = features_hoje.montar_features(Conexao([bairro("Afogados")], chuva_zero()), DIA)
        json.dumps(linhas, allow_nan=False)


def sessao(status=200, corpo=None, erro=None):
    class S:
        enviado = None

        @staticmethod
        def post(url, json, timeout):
            S.enviado = (url, json)
            if erro:
                raise erro
            return SimpleNamespace(status_code=status, json=lambda: corpo, text=str(corpo))
    return S


RESPOSTA = {"modelo": "risco_alagamento_cenario_B", "versao": "1", "cenario_modelo": "B",
            "resultados": [{"bairro": "Afogados", "probabilidade": 0.01, "nivel_risco": 2}]}


class InferenciaTest(unittest.TestCase):
    def test_chama_o_lote_com_o_cenario_do_modelo(self):
        s = sessao(corpo=RESPOSTA)
        r = inferencia.prever_via_api([{"bairro": "Afogados"}], "B", "http://api:8000/", sessao=s)
        self.assertEqual(r["versao"], "1")
        self.assertEqual(s.enviado, ("http://api:8000/previsao/lote", {"cenario_modelo": "B", "linhas": [{"bairro": "Afogados"}]}))

    def test_falhas_levantam_para_o_airflow_tentar_de_novo(self):
        for s in (sessao(status=503, corpo="x"), sessao(status=422, corpo="x"), sessao(erro=requests.ConnectionError("fora"))):
            with self.assertRaises(inferencia.APIIndisponivel):
                inferencia.prever_via_api([{"bairro": "Afogados"}], "B", "http://api", sessao=s)

    def test_resposta_com_quantidade_diferente_e_erro(self):
        with self.assertRaises(inferencia.APIIndisponivel):
            inferencia.prever_via_api([{"bairro": "A"}, {"bairro": "B"}], "B", "http://api", sessao=sessao(corpo=RESPOSTA))

    def test_grava_uma_linha_por_bairro_com_as_variaveis_em_json(self):
        conn = Conexao()
        linhas = [{"bairro": "Afogados", "data_alvo": "2026-12-03", "chuva_d1_mm": 2.4, "dias_desde_ultimo_alag": None}]
        n = inferencia.gravar_previsoes(conn, "scheduled__x", "2026-12-03", "real", linhas, RESPOSTA)
        sql, registros = conn.lotes[0]
        self.assertEqual(n, 1)
        self.assertIn("ON CONFLICT (run_id, unidade_id, rotulo, modelo_nome, cenario) DO UPDATE", sql)
        r = registros[0]
        self.assertEqual((r["bairro"], r["nivel"], r["versao"], r["cenario"], r["run_id"], r["rotulo"]),
                         ("Afogados", 2, "1", "real", "scheduled__x", "estrito"))
        self.assertEqual(json.loads(r["features"]), {"chuva_d1_mm": 2.4, "dias_desde_ultimo_alag": None})
        self.assertEqual(conn.commits, 1)

    def test_resultado_fora_de_ordem_nao_e_gravado(self):
        conn = Conexao()
        with self.assertRaises(ValueError):
            inferencia.gravar_previsoes(conn, "r", "2026-12-03", "real", [{"bairro": "Ibura"}], RESPOSTA)
        self.assertEqual(conn.lotes, [])

    def test_nenhuma_consulta_tem_percentual_solto(self):
        for modulo in (inferencia, features_hoje):
            for nome in dir(modulo):
                valor = getattr(modulo, nome)
                if nome.startswith("SQL_") and isinstance(valor, str):
                    self.assertIsNone(re.search(r"%(?!\(\w+\)s|s|%)", valor), f"{modulo.__name__}.{nome} tem % solto")


if __name__ == "__main__":
    unittest.main()
