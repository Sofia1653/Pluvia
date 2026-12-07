import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import validacao


class AvaliarDiaTest(unittest.TestCase):
    def test_sensor_dois_niveis_acima_do_modelo_e_subestimativa(self):
        self.assertTrue(validacao.avaliar_dia(2, 0, None)["modelo_subestimou"])
        self.assertTrue(validacao.avaliar_dia(3, 1, None)["modelo_subestimou"])
        self.assertFalse(validacao.avaliar_dia(1, 0, None)["modelo_subestimou"])      # so 1 nivel: dentro da margem
        self.assertFalse(validacao.avaliar_dia(2, 2, None)["modelo_subestimou"])

    def test_modelo_em_alerta_com_sensor_normal_e_alarme_sem_confirmacao(self):
        self.assertTrue(validacao.avaliar_dia(0, 2, None)["alarme_sem_confirmacao"])
        self.assertTrue(validacao.avaliar_dia(0, 3, None)["alarme_sem_confirmacao"])
        self.assertFalse(validacao.avaliar_dia(1, 3, None)["alarme_sem_confirmacao"])   # o sensor viu alguma agua
        self.assertFalse(validacao.avaliar_dia(0, 1, None)["alarme_sem_confirmacao"])   # modelo so em Atencao

    def test_foto_e_ultrassom_distantes_divergem_nos_dois_sentidos(self):
        self.assertTrue(validacao.avaliar_dia(0, None, 2)["foto_sensor_divergem"])      # foto mostra agua, sensor seco
        self.assertTrue(validacao.avaliar_dia(3, None, 0)["foto_sensor_divergem"])      # sensor alto, foto normal
        self.assertFalse(validacao.avaliar_dia(2, None, 1)["foto_sensor_divergem"])
        self.assertFalse(validacao.avaliar_dia(2, None, 2)["foto_sensor_divergem"])

    def test_sem_uma_das_fontes_a_marca_fica_vazia_e_nao_falsa(self):
        m = validacao.avaliar_dia(None, 2, 2)
        self.assertEqual(m, {"modelo_subestimou": None, "alarme_sem_confirmacao": None, "foto_sensor_divergem": None})
        m = validacao.avaliar_dia(2, None, None)
        self.assertEqual(m, {"modelo_subestimou": None, "alarme_sem_confirmacao": None, "foto_sensor_divergem": None})
        m = validacao.avaliar_dia(2, 0, None)
        self.assertIsNone(m["foto_sensor_divergem"])

    def test_explicar_gera_uma_frase_por_marca_ativa(self):
        marcas = validacao.avaliar_dia(3, 0, 0)
        frases = validacao.explicar(marcas, 3, 0, 0)
        self.assertEqual(len(frases), 2)
        self.assertIn("Modelo subestimou", frases[0])
        self.assertIn("Crítico", frases[0])
        self.assertIn("Verifique o sensor", frases[1])
        self.assertEqual(validacao.explicar(validacao.avaliar_dia(1, 1, 1), 1, 1, 1), [])


if __name__ == "__main__":
    unittest.main()
