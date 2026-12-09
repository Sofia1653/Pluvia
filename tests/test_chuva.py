import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import chuva
import mare

DIA = date(2026, 12, 3)


def horas_do_dia(dia, valor=0.0):
    return {t: valor for t in chuva._horas_do_dia(dia)}


def historico(dias, valor=0.0):
    """`dias` dias completos antes de DIA mais o proprio DIA."""
    h = {}
    for k in range(0, dias + 1):
        h.update(horas_do_dia(DIA - timedelta(days=k), valor))
    return h


class FeaturesChuvaTest(unittest.TestCase):
    def test_soma_do_dia_maximo_horario_e_hora_de_pico(self):
        h = historico(30)
        horas = chuva._horas_do_dia(DIA)
        h[horas[10]], h[horas[15]] = 2.0, 5.0
        f = chuva.features_chuva(h, DIA)
        self.assertEqual(f["chuva_dia_mm"], 7.0)
        self.assertEqual(f["chuva_max_1h_mm"], 5.0)
        self.assertEqual(f["hora_pico_utc"], horas[15])

    def test_dia_sem_chuva_nao_tem_hora_de_pico(self):
        f = chuva.features_chuva(historico(30), DIA)
        self.assertEqual(f["chuva_dia_mm"], 0.0)
        self.assertIsNone(f["hora_pico_utc"])

    def test_janelas_terminam_no_dia_anterior_e_nao_incluem_o_proprio_dia(self):
        h = historico(30)
        h[chuva._horas_do_dia(DIA)[5]] = 100.0                              # hoje: nao entra em nenhuma janela
        h[chuva._horas_do_dia(DIA - timedelta(days=1))[5]] = 10.0           # ontem: entra em todas
        h[chuva._horas_do_dia(DIA - timedelta(days=5))[5]] = 4.0            # 5 dias atras: so 7d, 15d, 30d
        h[chuva._horas_do_dia(DIA - timedelta(days=20))[5]] = 1.0           # 20 dias atras: so 30d
        f = chuva.features_chuva(h, DIA)
        self.assertEqual((f["chuva_d1_mm"], f["chuva_ult3d_mm"], f["chuva_ult7d_mm"], f["chuva_ult15d_mm"],
                          f["chuva_ult30d_mm"]), (10.0, 10.0, 14.0, 14.0, 15.0))

    def test_o_dia_local_comeca_as_3h_utc(self):
        h = historico(30)
        h[datetime(2026, 12, 3, 2, tzinfo=timezone.utc)] = 9.0              # 23h de ontem em Recife
        h[datetime(2026, 12, 3, 3, tzinfo=timezone.utc)] = 1.0              # 00h de hoje em Recife
        f = chuva.features_chuva(h, DIA)
        self.assertEqual(f["chuva_dia_mm"], 1.0)
        self.assertEqual(f["chuva_d1_mm"], 9.0)

    def test_menos_de_12_horas_validas_no_dia_deixa_o_dia_vazio(self):
        h = historico(30)
        for t in chuva._horas_do_dia(DIA)[:13]:
            del h[t]                                                        # sobram 11 horas hoje
        f = chuva.features_chuva(h, DIA)
        self.assertIsNone(f["chuva_dia_mm"])
        self.assertIsNone(f["chuva_max_1h_mm"])
        self.assertIsNone(f["hora_pico_utc"])
        self.assertEqual(f["chuva_d1_mm"], 0.0)                             # as janelas nao dependem de hoje

    def test_janela_exige_12_horas_validas_por_dia(self):
        h = historico(30)
        for k in (1, 2):                                                    # 2 dos 3 dias da janela de 3 dias somem
            for t in chuva._horas_do_dia(DIA - timedelta(days=k)):
                del h[t]
        f = chuva.features_chuva(h, DIA)
        self.assertIsNone(f["chuva_d1_mm"])                                 # ontem sumiu: 0 de 12 horas
        self.assertIsNone(f["chuva_ult3d_mm"])                              # sobram 24 de 36 horas exigidas
        self.assertEqual(f["chuva_ult7d_mm"], 0.0)                          # sobram 120 de 84 horas exigidas
        self.assertEqual(f["chuva_ult30d_mm"], 0.0)

    def test_um_dia_inteiro_ausente_ainda_deixa_a_janela_valida(self):
        h = historico(30)
        for t in chuva._horas_do_dia(DIA - timedelta(days=2)):
            del h[t]                                                        # sobram 48 de 36 horas exigidas
        self.assertEqual(chuva.features_chuva(h, DIA)["chuva_ult3d_mm"], 0.0)


class BuscaTest(unittest.TestCase):
    def sessao(self, resposta=None, erro=None):
        class S:
            chamada = None

            @staticmethod
            def get(url, params, timeout):
                S.chamada = (url, params)
                if erro:
                    raise erro
                return resposta
        return S

    def ok(self, corpo, status=200):
        return SimpleNamespace(status_code=status, json=lambda: corpo, text=str(corpo))

    def test_converte_a_resposta_e_descarta_horas_sem_valor(self):
        s = self.sessao(self.ok({"hourly": {"time": ["2026-12-03T00:00", "2026-12-03T01:00", "2026-12-03T02:00"],
                                            "precipitation": [0.0, None, 1.5]}}))
        r = chuva.buscar_chuva_horaria(sessao=s)
        self.assertEqual(r, {datetime(2026, 12, 3, 0, tzinfo=timezone.utc): 0.0,
                             datetime(2026, 12, 3, 2, tzinfo=timezone.utc): 1.5})
        url, params = s.chamada
        self.assertEqual(url, chuva.URL_PREVISAO)
        self.assertEqual((params["past_days"], params["forecast_days"], params["timezone"]), (31, 2, "UTC"))

    def test_falhas_levantam_para_o_airflow_tentar_de_novo(self):
        for s in (self.sessao(self.ok("x", status=500)), self.sessao(self.ok({"sem": "hourly"})),
                  self.sessao(erro=requests.ConnectionError("fora"))):
            with self.assertRaises(chuva.OpenMeteoIndisponivel):
                chuva.buscar_chuva_horaria(sessao=s)


if __name__ == "__main__":
    unittest.main()
