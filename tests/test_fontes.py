import socket
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "applications" / "dashboard"))
import fontes


def resposta(status=200, corpo=None, conteudo=b""):
    def json_():
        if corpo is None:
            raise ValueError("sem json")
        return corpo
    return SimpleNamespace(status_code=status, json=json_, content=conteudo)


def rede(**por_trecho):
    """Substitui requests.request: devolve a resposta do primeiro trecho que aparece na URL (ou levanta a excecao)."""
    chamadas = []

    def falsa(metodo, url, **kwargs):
        chamadas.append((metodo, url, kwargs))
        for trecho, r in por_trecho.items():
            if trecho in url:
                if isinstance(r, Exception):
                    raise r
                return r
        raise AssertionError(f"chamada inesperada: {metodo} {url}")
    falsa.chamadas = chamadas
    return patch.object(fontes.requests, "request", side_effect=falsa), chamadas


class CacheTest(unittest.TestCase):
    def setUp(self):
        fontes.limpar_cache()

    def test_chamadas_dentro_da_validade_reaproveitam_o_resultado(self):
        n = []

        @fontes.com_cache(60)
        def f(x):
            n.append(x)
            return x * 2
        self.assertEqual((f(2), f(2), f(3)), (4, 4, 6))
        self.assertEqual(n, [2, 3])

    def test_falha_tambem_e_lembrada_por_pouco_tempo(self):
        n = []

        @fontes.com_cache(60)
        def f():
            n.append(1)
            raise fontes.FonteIndisponivel("fora")
        for _ in range(3):
            with self.assertRaises(fontes.FonteIndisponivel):
                f()
        self.assertEqual(len(n), 1)                  # nao martela um servico que acabou de falhar

    def test_limpar_cache(self):
        n = []

        @fontes.com_cache(60)
        def f():
            n.append(1)
            return 1
        f(); fontes.limpar_cache(); f()
        self.assertEqual(len(n), 2)


class ApiTest(unittest.TestCase):
    def setUp(self):
        fontes.limpar_cache()

    def test_risco_envia_bairro_data_e_cenario(self):
        patcher, chamadas = rede(**{"/risco": resposta(200, {"nivel_final": 2})})
        with patcher:
            r = fontes.risco_do_ponto("Afogados", date(2026, 12, 3), "chuva_forte")
        self.assertEqual(r, {"nivel_final": 2})
        self.assertEqual(chamadas[0][2]["json"], {"bairro": "Afogados", "data": "2026-12-03", "cenario": "chuva_forte"})

    def test_risco_envia_o_modelo_so_quando_pedido(self):
        patcher, chamadas = rede(**{"/risco": resposta(200, {"nivel_final": 0})})
        with patcher:
            fontes.risco_do_ponto("Afogados", date(2026, 12, 3), "real", "B")
        self.assertEqual(chamadas[0][2]["json"]["cenario_modelo"], "B")

    def test_sem_previsao_devolve_none_e_erro_do_servidor_levanta(self):
        with rede(**{"/risco": resposta(404, {"detail": "x"})})[0]:
            self.assertIsNone(fontes.risco_do_ponto("A", date(2035, 1, 1)))
        fontes.limpar_cache()
        with rede(**{"/risco": resposta(503, {"detail": "x"})})[0], self.assertRaises(fontes.FonteIndisponivel):
            fontes.risco_do_ponto("A", date(2026, 1, 1))

    def test_api_fora_e_resposta_que_nao_e_json_levantam(self):
        with rede(**{"/saude": requests.ConnectionError("x")})[0], self.assertRaises(fontes.FonteIndisponivel):
            fontes.saude_api()
        fontes.limpar_cache()
        with rede(**{"/saude": resposta(200, None)})[0], self.assertRaises(fontes.FonteIndisponivel):
            fontes.saude_api()

    def test_metricas_pedem_o_cenario(self):
        patcher, chamadas = rede(**{"/metricas": resposta(200, {"metricas": {}})})
        with patcher:
            fontes.metricas_modelo("B")
        self.assertEqual(chamadas[0][2]["params"], {"cenario": "B"})


class MlflowTest(unittest.TestCase):
    def setUp(self):
        fontes.limpar_cache()

    def test_run_final_procura_pelo_nome_em_todos_os_experimentos(self):
        patcher, chamadas = rede(**{"experiments/search": resposta(200, {"experiments": [{"experiment_id": "1"}, {"experiment_id": "4"}]}),
                                    "runs/search": resposta(200, {"runs": [{"info": {"run_id": "r123"}}]})})
        with patcher:
            self.assertEqual(fontes.run_final("B"), "r123")
        corpo = chamadas[1][2]["json"]
        self.assertEqual(corpo["experiment_ids"], ["1", "4"])
        self.assertIn("final_logistica_cenarioB", corpo["filter"])

    def test_sem_run_final_levanta(self):
        with rede(**{"experiments/search": resposta(200, {"experiments": [{"experiment_id": "1"}]}),
                     "runs/search": resposta(200, {"runs": []})})[0], self.assertRaises(fontes.FonteIndisponivel):
            fontes.run_final("A")

    def test_tabela_de_niveis_vem_do_artefato_csv(self):
        csv = b"nivel,linhas,eventos\n0,100,5\n3,1,6\n"
        patcher, chamadas = rede(**{"experiments/search": resposta(200, {"experiments": [{"experiment_id": "4"}]}),
                                    "runs/search": resposta(200, {"runs": [{"info": {"run_id": "r1"}}]}),
                                    "get-artifact": resposta(200, None, csv)})
        with patcher:
            t = fontes.tabela_niveis("A")
        self.assertEqual(t["eventos"].tolist(), [5, 6])
        self.assertEqual(chamadas[-1][2]["params"], {"run_uuid": "r1", "path": "relatorios/niveis_de_risco_A.csv"})

    def test_artefato_inexistente_levanta(self):
        with rede(**{"get-artifact": resposta(500)})[0], self.assertRaises(fontes.FonteIndisponivel):
            fontes.artefato("r", "relatorios/nao_existe.csv")


class AirflowTest(unittest.TestCase):
    def setUp(self):
        fontes.limpar_cache()

    def test_saude_do_agendador(self):
        with rede(**{"/health": resposta(200, {"scheduler": {"status": "healthy", "latest_scheduler_heartbeat": "2026-12-06T15:00:00+00:00"}})})[0]:
            self.assertEqual(fontes.airflow_saude(), ("healthy", "2026-12-06T15:00:00+00:00"))

    def test_ultima_execucao_e_ultimo_sucesso_de_cada_dag(self):
        def corpo(url, kwargs):
            if url.endswith("/dagRuns"):
                if kwargs.get("params", {}).get("state") == "success":
                    return {"dag_runs": [{"end_date": "2026-12-06T15:33:51+00:00"}]}
                return {"dag_runs": [{"state": "running"}]}
            return {"is_paused": False}

        def falsa(metodo, url, **kwargs):
            return resposta(200, corpo(url, kwargs))
        with patch.object(fontes.requests, "request", side_effect=falsa):
            d = fontes.execucoes_dags(("pluvia_inferencia",))[0]
        self.assertEqual((d["dag"], d["pausada"], d["ultimo_estado"]), ("pluvia_inferencia", False, "running"))
        self.assertEqual(d["ultimo_sucesso"], datetime(2026, 12, 6, 15, 33, 51, tzinfo=timezone.utc))

    def test_dag_que_nunca_rodou_e_dag_inexistente(self):
        def falsa(metodo, url, **kwargs):
            if url.endswith("/dagRuns"):
                return resposta(200, {"dag_runs": []})
            return resposta(404, {}) if "naoexiste" in url else resposta(200, {"is_paused": True})
        with patch.object(fontes.requests, "request", side_effect=falsa):
            r = fontes.execucoes_dags(("pluvia_clima", "naoexiste"))
        self.assertEqual((r[0]["pausada"], r[0]["ultimo_estado"], r[0]["ultimo_sucesso"]), (True, None, None))
        self.assertIsNone(r[1]["pausada"])

    def test_login_recusado_tem_mensagem_propria(self):
        with rede(**{"/api/v1/dags": resposta(401, {})})[0], self.assertRaises(fontes.FonteIndisponivel) as e:
            fontes.execucoes_dags(("pluvia_clima",))
        self.assertIn("login", str(e.exception))


class BrokerTest(unittest.TestCase):
    def test_porta_aberta_e_fechada(self):
        servidor = socket.socket()
        servidor.bind(("127.0.0.1", 0))
        servidor.listen(1)
        porta = servidor.getsockname()[1]
        self.assertTrue(fontes.broker_ok("127.0.0.1", porta))      # a conexao entra na fila do listen
        servidor.close()
        self.assertFalse(fontes.broker_ok("127.0.0.1", porta, timeout=0.5))


class Cursor:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class Conexao:
    def __init__(self, linhas):
        self.linhas, self.consultas = linhas, []

    def execute(self, sql, params=None):
        self.consultas.append((" ".join(sql.split()), params))
        return Cursor(self.linhas)


class BancoTest(unittest.TestCase):
    def test_previsoes_do_dia_vira_dataframe_com_as_colunas_esperadas(self):
        agora = datetime.now(timezone.utc)
        c = Conexao([("Afogados", 0.01, 2, agora, "1")])
        df = fontes.previsoes_do_dia(c, date(2026, 12, 6), "real", "risco_alagamento_cenario_B")
        self.assertEqual(df.columns.tolist(), ["bairro", "probabilidade", "nivel", "gerada_em", "versao"])
        self.assertEqual(c.consultas[0][1], (date(2026, 12, 6), "real", "risco_alagamento_cenario_B"))
        self.assertIn("DISTINCT ON (p.unidade_id)", c.consultas[0][0])

    def test_historico_converte_o_horario_para_utc(self):
        c = Conexao([(datetime(2026, 12, 6, 12, 0, tzinfo=timezone(timedelta(hours=-3))), date(2026, 12, 6), 0.01, 1)])
        df = fontes.historico_previsoes(c, "Afogados", "real", "m")
        self.assertEqual(str(df["gerada_em"].iloc[0].tz), "UTC")
        self.assertEqual(df["gerada_em"].iloc[0].hour, 15)

    def test_historico_vazio_tem_colunas(self):
        df = fontes.historico_previsoes(Conexao([]), "Afogados", "real", "m")
        self.assertTrue(df.empty)
        self.assertEqual(df.columns.tolist(), ["gerada_em", "data_alvo", "probabilidade", "nivel"])

    def test_fotos_do_sensor(self):
        ts = datetime.now(timezone.utc)
        f = fontes.fotos_do_sensor(Conexao([(ts, "imagens/demo/a.jpg", "agua", 0.9), (ts, "imagens/demo/b.jpg", None, None)]), "demo", 2)
        self.assertEqual([x["classe"] for x in f], ["agua", None])
        self.assertEqual(f[0]["caminho"], "imagens/demo/a.jpg")

    def test_bairro_do_sensor_e_sensor_sem_bairro(self):
        self.assertEqual(fontes.bairro_do_sensor(Conexao([("Afogados",)]), "demo"), "Afogados")
        self.assertIsNone(fontes.bairro_do_sensor(Conexao([]), "novo"))

    def test_nenhuma_consulta_tem_percentual_solto(self):
        import re
        fonte = Path(fontes.__file__).read_text(encoding="utf-8")
        for sql in re.findall(r'"((?:SELECT|INSERT)[^"]*)"', fonte):
            self.assertIsNone(re.search(r"%(?!\(\w+\)s|s|%)", sql), sql[:60])



class DagsMonitoradasTest(unittest.TestCase):
    def test_painel_monitora_todas_as_dags_do_pipeline(self):
        pasta = Path(__file__).resolve().parents[1] / "dags"
        do_pipeline = {p.stem for p in pasta.glob("pluvia_*.py")} - {"pluvia_saude"}     # saude e infraestrutura, fora do painel
        self.assertEqual(set(fontes.DAGS), do_pipeline)

if __name__ == "__main__":
    unittest.main()
