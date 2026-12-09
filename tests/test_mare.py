import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import mare


class MareTest(unittest.TestCase):
    def test_reproduz_a_serie_horaria_original(self):
        # valores de processed/mare_prevista_horaria_recife_2014_2024.csv (arredondados a 1 mm)
        self.assertAlmostEqual(mare.mare_m(datetime(2014, 1, 1, 0, tzinfo=timezone.utc)), -1.058, delta=0.001)
        self.assertAlmostEqual(mare.mare_m(datetime(2014, 1, 1, 1, tzinfo=timezone.utc)), -1.126, delta=0.001)
        self.assertAlmostEqual(mare.mare_m(datetime(2024, 12, 31, 23, tzinfo=timezone.utc)), -0.145, delta=0.001)

    def test_datetime_sem_fuso_e_tratado_como_utc(self):
        self.assertEqual(mare.mare_m(datetime(2014, 1, 1, 0)), mare.mare_m(datetime(2014, 1, 1, 0, tzinfo=timezone.utc)))

    def test_features_do_dia_batem_com_o_dataset_de_treino(self):
        # valores da view dataset_ml_bairro_dia (mare_max/min/amp_dia_m) nesses dias
        for dia, mx, mn, amp in [(date(2020, 8, 10), 0.470, -0.551, 1.021), (date(2014, 3, 15), 1.027, -0.980, 2.007),
                                 (date(2019, 1, 28), 0.479, -0.509, 0.988)]:
            f = mare.features_mare_dia(dia)
            self.assertAlmostEqual(f["mare_max_dia_m"], mx, delta=0.001)
            self.assertAlmostEqual(f["mare_min_dia_m"], mn, delta=0.001)
            self.assertAlmostEqual(f["mare_amp_dia_m"], amp, delta=0.0015)

    def test_sem_hora_de_pico_as_variaveis_de_pico_ficam_vazias(self):
        f = mare.features_mare_dia(date(2020, 8, 10))
        self.assertIsNone(f["mare_na_hora_pico_chuva_m"])
        self.assertIsNone(f["mare_subindo_na_hora_pico"])

    def test_hora_de_pico_no_auge_da_mare_nao_esta_subindo(self):
        serie = mare.serie_dia(date(2014, 3, 15))
        instante, altura = max(serie, key=lambda x: x[1])
        f = mare.features_mare_dia(date(2014, 3, 15), hora_pico_utc=instante)
        self.assertAlmostEqual(f["mare_na_hora_pico_chuva_m"], altura)
        self.assertEqual(f["mare_subindo_na_hora_pico"], 0)       # igual ao dataset em 2014-03-15 (1.027, subindo=0)

    def test_hora_de_pico_no_fundo_da_mare_esta_subindo(self):
        instante, _ = min(mare.serie_dia(date(2014, 3, 15)), key=lambda x: x[1])
        self.assertEqual(mare.features_mare_dia(date(2014, 3, 15), hora_pico_utc=instante)["mare_subindo_na_hora_pico"], 1)

    def test_o_dia_local_tem_24_horas_a_partir_da_meia_noite_de_recife(self):
        serie = mare.serie_dia(date(2026, 12, 3))
        self.assertEqual(len(serie), 24)
        self.assertEqual(serie[0][0], datetime(2026, 12, 3, 3, tzinfo=timezone.utc))   # 00:00 em UTC-3 = 03:00 UTC
        self.assertEqual(serie[-1][0] - serie[0][0], timedelta(hours=23))

    def test_mare_horaria_gera_uma_linha_por_hora_com_3_casas(self):
        linhas = mare.mare_horaria(date(2026, 12, 2), 3)
        self.assertEqual(len(linhas), 72)
        self.assertTrue(all(round(a, 3) == a for _, a in linhas))


if __name__ == "__main__":
    unittest.main()
