import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import alertas_dag

EMAIL = {"ALERTA_EMAIL_USUARIO": "pluvia@exemplo.com", "ALERTA_EMAIL_SENHA": "abcd efgh ijkl mnop",
         "ALERTA_EMAIL_DESTINO": "a@x.com, b@x.com"}


def contexto(dag="pluvia_ingestao", tarefa="classificar_fotos", erro=RuntimeError("API fora do ar")):
    return {"dag": SimpleNamespace(dag_id=dag), "task_instance": SimpleNamespace(task_id=tarefa, try_number=4, log_url="http://airflow/log/1"),
            "run_id": "scheduled__2026-12-07T10:00:00", "exception": erro}


class NotificarFalhaTest(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory()
        self.ambiente = {**EMAIL, "ALERTA_DAG_ESTADO": str(Path(self.pasta.name) / "estado.json"), "PLUVIA_DASHBOARD_URL": "http://localhost:8501"}
        self.enviados = []

    def tearDown(self):
        self.pasta.cleanup()

    def enviar(self, assunto, corpo):
        self.enviados.append((assunto, corpo))

    def test_mensagem_traz_dag_tarefa_erro_e_links(self):
        assunto, corpo = alertas_dag.montar_mensagem(contexto(), "http://localhost:8501")
        self.assertEqual(assunto, "[PLUVIA] Falha na DAG pluvia_ingestao (tarefa classificar_fotos)")
        for trecho in ("API fora do ar", "scheduled__2026-12-07T10:00:00", "Tentativas: 4", "http://airflow/log/1", "http://localhost:8501"):
            self.assertIn(trecho, corpo)

    def test_envia_quando_ha_email_configurado(self):
        with patch.dict(os.environ, self.ambiente, clear=True):
            self.assertEqual(alertas_dag.notificar_falha(contexto(), enviar=self.enviar, agora=1000), "enviado")
        self.assertEqual(len(self.enviados), 1)

    def test_sem_email_so_registra_no_log(self):
        with patch.dict(os.environ, {"ALERTA_DAG_ESTADO": self.ambiente["ALERTA_DAG_ESTADO"]}, clear=True):
            with self.assertLogs("pluvia.alertas_dag", level="ERROR") as logs:
                self.assertEqual(alertas_dag.notificar_falha(contexto(), enviar=self.enviar), "sem_email")
        self.assertEqual(self.enviados, [])
        self.assertIn("Falha na DAG pluvia_ingestao", logs.output[0])

    def test_uma_dag_que_falha_toda_hora_nao_gera_enxurrada_de_emails(self):
        with patch.dict(os.environ, self.ambiente, clear=True):
            resultados = [alertas_dag.notificar_falha(contexto(), enviar=self.enviar, agora=t) for t in (1000, 1900, 2800, 4700)]
        self.assertEqual(resultados, ["enviado", "limitado", "limitado", "enviado"])         # intervalo padrao: 3600 s
        self.assertEqual(len(self.enviados), 2)

    def test_dags_diferentes_tem_limites_independentes(self):
        with patch.dict(os.environ, self.ambiente, clear=True):
            a = alertas_dag.notificar_falha(contexto(dag="pluvia_clima"), enviar=self.enviar, agora=1000)
            b = alertas_dag.notificar_falha(contexto(dag="pluvia_ingestao"), enviar=self.enviar, agora=1001)
        self.assertEqual((a, b), ("enviado", "enviado"))

    def test_erro_ao_enviar_nunca_vira_excecao(self):
        def quebra(assunto, corpo):
            raise OSError("smtp fora")
        with patch.dict(os.environ, self.ambiente, clear=True):
            with self.assertLogs("pluvia.alertas_dag", level="ERROR"):
                self.assertEqual(alertas_dag.notificar_falha(contexto(), enviar=quebra, agora=1000), "erro")

    def test_envio_que_falhou_nao_conta_para_o_limite(self):
        def quebra(assunto, corpo):
            raise OSError("smtp fora")
        with patch.dict(os.environ, self.ambiente, clear=True):
            with self.assertLogs("pluvia.alertas_dag", level="ERROR"):
                primeiro = alertas_dag.notificar_falha(contexto(), enviar=quebra, agora=1000)
            segundo = alertas_dag.notificar_falha(contexto(), enviar=self.enviar, agora=1900)
        self.assertEqual((primeiro, segundo), ("erro", "enviado"))
        self.assertEqual(len(self.enviados), 1)

    def test_contexto_incompleto_nao_quebra(self):
        with patch.dict(os.environ, {"ALERTA_DAG_ESTADO": self.ambiente["ALERTA_DAG_ESTADO"]}, clear=True):
            self.assertEqual(alertas_dag.notificar_falha({}), "sem_email")

    def test_senha_de_app_com_espacos_e_destinos_com_espaco(self):
        with patch.dict(os.environ, self.ambiente, clear=True):
            cfg = alertas_dag._configuracao()
        self.assertEqual(cfg["senha"], "abcdefghijklmnop")
        self.assertEqual(cfg["destinos"], ["a@x.com", "b@x.com"])

    def test_estado_corrompido_nao_impede_o_aviso(self):
        Path(self.ambiente["ALERTA_DAG_ESTADO"]).write_text("isto nao e json", encoding="utf-8")
        with patch.dict(os.environ, self.ambiente, clear=True):
            self.assertEqual(alertas_dag.notificar_falha(contexto(), enviar=self.enviar, agora=1000), "enviado")


if __name__ == "__main__":
    unittest.main()
