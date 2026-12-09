import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alerta_email
from alerta_email import AlertaEmail, nivel_risco


class Relogio:
    def __init__(self):
        self.agora = 0.0

    def __call__(self):
        return self.agora


def criar(**extra):
    enviados = []
    relogio = Relogio()
    opcoes = dict(usuario="pluvia@gmail.com", senha="x", destinos=["a@b.com"], altura_cm=30,
                  nivel_minimo=2, confirmacoes=2, intervalo_s=600,
                  enviar=lambda assunto, corpo: enviados.append((assunto, corpo)), relogio=relogio)
    opcoes.update(extra)
    return AlertaEmail(**opcoes), enviados, relogio


class AlertaEmailTest(unittest.TestCase):
    def test_nivel_segue_regra_do_dashboard(self):
        # altura 30 cm: distancia 25 -> 5 cm (17%), 15 -> 15 cm (50%), 5 -> 25 cm (83%)
        self.assertEqual(nivel_risco(25, 30)[0], 0)
        self.assertEqual(nivel_risco(22, 30)[0], 1)
        self.assertEqual(nivel_risco(15, 30)[0], 2)
        self.assertEqual(nivel_risco(5, 30)[0], 3)
        self.assertEqual(nivel_risco(200, 30)[1], 0.0)

    def test_altura_cadastrada_do_sensor_substitui_a_do_ambiente(self):
        alerta, enviados, _ = criar()                       # altura do ambiente: 30 cm
        for _ in range(2):
            alerta.processar("sensor01", 20, altura_cm=50)  # 30 cm de 50 cm = 60%: Alerta (com 30 cm seriam 33%)
        self.assertEqual(len(enviados), 1)
        self.assertIn("60% da altura de 50 cm", enviados[0][1])

    def test_altura_invalida_usa_a_do_ambiente(self):
        alerta, enviados, _ = criar()
        for _ in range(2):
            alerta.processar("sensor01", 5, altura_cm=0)
        self.assertIn("da altura de 30 cm", enviados[0][1])

    def test_sem_configuracao_fica_desligado(self):
        alerta, enviados, _ = criar(senha=None)
        self.assertFalse(alerta.ativo)
        for _ in range(5):
            alerta.processar("sensor01", 5)
        self.assertEqual(enviados, [])

    def test_leitura_isolada_nao_dispara(self):
        alerta, enviados, _ = criar()
        alerta.processar("sensor01", 5)
        alerta.processar("sensor01", 25)
        alerta.processar("sensor01", 5)
        self.assertEqual(enviados, [])

    def test_avisa_uma_vez_por_faixa_e_quando_normaliza(self):
        alerta, enviados, _ = criar()
        for distancia in [15, 15, 15, 15, 5, 5, 5, 15, 25, 25, 25, 25, 25]:
            alerta.processar("sensor01", distancia)
        assuntos = [a for a, _ in enviados]
        self.assertEqual(len(assuntos), 3, assuntos)
        self.assertIn("Alerta", assuntos[0])
        self.assertIn("Crítico", assuntos[1])
        self.assertIn("voltou para Normal", assuntos[2])
        self.assertIn("25.0 cm", enviados[1][1])

    def test_leitura_oscilando_nao_gera_alerta_e_normal_alternados(self):
        alerta, enviados, _ = criar()
        for distancia in [5, 5, 60, 5, 5, 55, 9, 9, 44, 5, 5]:
            alerta.processar("sensor01", distancia)
        self.assertEqual(len(enviados), 1)
        for _ in range(4):
            alerta.processar("sensor01", 60)
        self.assertEqual(len(enviados), 1)
        alerta.processar("sensor01", 60)
        self.assertEqual(len(enviados), 2)
        self.assertIn("voltou para Normal", enviados[1][0])

    def test_repete_depois_do_intervalo(self):
        alerta, enviados, relogio = criar()
        alerta.processar("sensor01", 15)
        alerta.processar("sensor01", 15)
        relogio.agora = 599
        alerta.processar("sensor01", 15)
        relogio.agora = 600
        alerta.processar("sensor01", 15)
        self.assertEqual(len(enviados), 2)

    def test_sensores_sao_independentes(self):
        alerta, enviados, _ = criar()
        alerta.processar("sensor01", 15)
        alerta.processar("sensor02", 15)
        alerta.processar("sensor01", 15)
        self.assertEqual(len(enviados), 1)
        self.assertIn("sensor01", enviados[0][0])

    def test_falha_smtp_nao_levanta_excecao(self):
        alerta, _, _ = criar()
        with patch.object(alerta_email.smtplib, "SMTP", side_effect=OSError("rede bloqueada")):
            with self.assertLogs(level="WARNING"):
                alerta._enviar_smtp("assunto", "corpo")

    def test_envio_smtp_usa_starttls_e_login(self):
        alerta, _, _ = criar(destinos=["a@b.com", " c@d.com "])
        with patch.object(alerta_email.smtplib, "SMTP") as smtp:
            alerta._enviar_smtp("assunto", "corpo")
        conexao = smtp.return_value.__enter__.return_value
        conexao.starttls.assert_called_once()
        conexao.login.assert_called_once_with("pluvia@gmail.com", "x")
        msg = conexao.send_message.call_args.args[0]
        self.assertEqual(msg["To"], "a@b.com, c@d.com")


if __name__ == "__main__":
    unittest.main()
