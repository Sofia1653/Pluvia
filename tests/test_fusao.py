import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import fusao


class NivelAguaTest(unittest.TestCase):
    def test_limites_padrao_25_50_75_por_cento_da_altura(self):
        # altura 30 cm: 25% = 7,5 cm, 50% = 15 cm, 75% = 22,5 cm
        self.assertEqual([fusao.nivel_agua(x, 30) for x in (0, 7.4, 7.5, 14.9, 15, 22.4, 22.5, 30)], [0, 0, 1, 1, 2, 2, 3, 3])

    def test_a_mesma_agua_vale_menos_num_ponto_mais_fundo(self):
        self.assertEqual((fusao.nivel_agua(20, 30), fusao.nivel_agua(20, 100)), (2, 0))

    def test_sem_medida_ou_sem_altura_valida_nao_ha_nivel(self):
        self.assertIsNone(fusao.nivel_agua(None, 30))
        self.assertIsNone(fusao.nivel_agua(10, 0))
        self.assertIsNone(fusao.nivel_agua(10, None))

    def test_limites_podem_ser_trocados(self):
        self.assertEqual(fusao.nivel_agua(10, 100, limites_pct=(2, 4, 8)), 3)

    def test_mesma_regra_do_painel_e_do_alerta_de_email(self):
        # applications/dashboard/app.py: nivel_risco(nivel_cm, altura, (25, 50, 75)); embarcado/alerta_email.py: idem
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "embarcado"))
        import alerta_email
        for altura in (30.0, 100.0):
            for nivel_cm in (0, 3, 7.5, 12, 15, 20, 22.5, 29, 60, 100):
                esperado = alerta_email.nivel_risco(altura - nivel_cm, altura)[0]
                self.assertEqual(fusao.nivel_agua(nivel_cm, altura), esperado, (nivel_cm, altura))


class NivelFotoTest(unittest.TestCase):
    def test_classe_define_o_nivel_minimo(self):
        self.assertEqual([fusao.nivel_foto(c, 0.9) for c in ("normal", "fora", "lixo", "agua")], [0, 0, 1, 2])

    def test_foto_pouco_confiante_nao_aciona_alerta(self):
        self.assertEqual(fusao.nivel_foto("agua", 0.59), 0)
        self.assertEqual(fusao.nivel_foto("agua", 0.6), 2)
        self.assertEqual(fusao.nivel_foto("agua", None), 0)

    def test_sem_foto_nao_ha_nivel(self):
        self.assertIsNone(fusao.nivel_foto(None, None))

    def test_classe_desconhecida_vale_zero(self):
        self.assertEqual(fusao.nivel_foto("arquivo_ausente", 0.99), 0)

    def test_niveis_batem_com_o_classificador_do_dashboard(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "applications" / "dashboard"))
        import classificador
        self.assertEqual(fusao.NIVEL_POR_CLASSE, {k: v[2] for k, v in classificador.CLASSES.items()})


class FundirTest(unittest.TestCase):
    def test_vale_o_maior_nivel_e_diz_quem_o_determinou(self):
        self.assertEqual(fusao.fundir(1, 3, 2), {"nivel_final": 3, "origens": ["sensor"]})
        self.assertEqual(fusao.fundir(3, 1, 0), {"nivel_final": 3, "origens": ["modelo"]})
        self.assertEqual(fusao.fundir(0, 0, 2), {"nivel_final": 2, "origens": ["foto"]})

    def test_empate_lista_todas_as_fontes_na_ordem_de_prioridade(self):
        self.assertEqual(fusao.fundir(2, 2, 2)["origens"], ["sensor", "foto", "modelo"])
        self.assertEqual(fusao.fundir(2, 1, 2)["origens"], ["foto", "modelo"])

    def test_fontes_ausentes_sao_ignoradas(self):
        self.assertEqual(fusao.fundir(2, None, None), {"nivel_final": 2, "origens": ["modelo"]})

    def test_nivel_zero_nao_tem_origem(self):
        self.assertEqual(fusao.fundir(0, 0, 0), {"nivel_final": 0, "origens": []})
        self.assertEqual(fusao.fundir(0), {"nivel_final": 0, "origens": []})

    def test_sensor_e_foto_nunca_reduzem_o_nivel_do_modelo(self):
        for sensor in (None, 0, 1, 2, 3):
            for foto in (None, 0, 1, 2, 3):
                self.assertGreaterEqual(fusao.fundir(2, sensor, foto)["nivel_final"], 2)


if __name__ == "__main__":
    unittest.main()
