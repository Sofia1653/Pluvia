import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import ingestao


class Conexao:
    """Conexao DB-API minima: devolve `pendentes` no SELECT e registra o resto."""

    def __init__(self, pendentes=()):
        self.pendentes, self.execucoes, self.commits = list(pendentes), [], 0
        self.rowcount = 0

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self.execucoes.append((" ".join(sql.split()), params))
        self.rowcount = 3

    def fetchall(self):
        return self.pendentes

    def commit(self):
        self.commits += 1

    def updates(self):
        return [p for s, p in self.execucoes if s.startswith("UPDATE fotos_sensor")]


def resposta(status, corpo=None):
    return SimpleNamespace(status_code=status, json=lambda: corpo, text=str(corpo))


class ClassificarFotosTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        (self.base / "imagens" / "sensor01").mkdir(parents=True)
        for nome in ("a.jpg", "b.jpg"):
            (self.base / "imagens" / "sensor01" / nome).write_bytes(b"\xff\xd8x\xff\xd9")

    def tearDown(self):
        self.tmp.cleanup()

    def test_classifica_grava_e_confirma_cada_foto(self):
        conn = Conexao([(1, "imagens/sensor01/a.jpg"), (2, "imagens/sensor01/b.jpg")])
        r = ingestao.classificar_fotos(conn, self.base, "http://api",
                                       classificar=lambda c, u: {"classe": "lixo", "confianca": 0.9})
        self.assertEqual(r, {"classificadas": 2, "ausentes": 0, "invalidas": 0, "com_erro": 0})
        self.assertEqual(conn.updates(), [("lixo", 0.9, 1), ("lixo", 0.9, 2)])
        self.assertEqual(conn.commits, 2)

    def test_so_atualiza_fotos_ainda_sem_classe(self):
        conn = Conexao([(1, "imagens/sensor01/a.jpg")])
        ingestao.classificar_fotos(conn, self.base, "http://api", classificar=lambda c, u: {"classe": "normal", "confianca": 0.5})
        selecionar = conn.execucoes[0][0]
        self.assertIn("WHERE classe IS NULL", selecionar)
        self.assertIn("classe IS NULL", [s for s, _ in conn.execucoes if s.startswith("UPDATE")][0])

    def test_arquivo_ausente_e_caminho_fora_da_pasta_saem_da_fila(self):
        conn = Conexao([(1, "imagens/sensor01/nao_existe.jpg"), (2, "../../etc/passwd")])
        chamadas = []
        r = ingestao.classificar_fotos(conn, self.base, "http://api", classificar=lambda c, u: chamadas.append(c))
        self.assertEqual(r["ausentes"], 2)
        self.assertEqual(chamadas, [])
        self.assertEqual(conn.updates(), [("arquivo_ausente", None, 1), ("arquivo_ausente", None, 2)])

    def test_imagem_recusada_pela_api_vira_invalida(self):
        conn = Conexao([(1, "imagens/sensor01/a.jpg")])
        r = ingestao.classificar_fotos(conn, self.base, "http://api", classificar=lambda c, u: ingestao.CLASSE_INVALIDA)
        self.assertEqual(r["invalidas"], 1)
        self.assertEqual(conn.updates(), [("invalida", None, 1)])

    def test_api_fora_do_ar_falha_mas_preserva_o_que_ja_foi_feito(self):
        conn = Conexao([(1, "imagens/sensor01/a.jpg"), (2, "imagens/sensor01/b.jpg")])
        respostas = iter([{"classe": "agua", "confianca": 0.8}, ingestao.APIIndisponivel("fora")])

        def classificar(c, u):
            r = next(respostas)
            if isinstance(r, Exception):
                raise r
            return r

        with self.assertRaises(ingestao.APIIndisponivel):
            ingestao.classificar_fotos(conn, self.base, "http://api", classificar=classificar)
        self.assertEqual(conn.updates(), [("agua", 0.8, 1)])
        self.assertEqual(conn.commits, 1)


    def test_foto_com_erro_500_e_pulada_sem_travar_as_seguintes(self):
        conn = Conexao([(1, "imagens/sensor01/a.jpg"), (2, "imagens/sensor01/b.jpg")])
        respostas = iter([ingestao.ErroNaClassificacao("500"), {"classe": "lixo", "confianca": 0.7}])

        def classificar(c, u):
            r = next(respostas)
            if isinstance(r, Exception):
                raise r
            return r

        r = ingestao.classificar_fotos(conn, self.base, "http://api", classificar=classificar)
        self.assertEqual((r["classificadas"], r["com_erro"]), (1, 1))
        self.assertEqual(conn.updates(), [("lixo", 0.7, 2)])          # a foto 1 continua sem classe e volta na proxima vez

    def test_todas_as_fotos_com_erro_fazem_a_tarefa_falhar(self):
        conn = Conexao([(1, "imagens/sensor01/a.jpg"), (2, "imagens/sensor01/b.jpg")])

        def classificar(c, u):
            raise ingestao.ErroNaClassificacao("500")

        with self.assertRaises(ingestao.APIIndisponivel):
            ingestao.classificar_fotos(conn, self.base, "http://api", classificar=classificar)
        self.assertEqual(conn.updates(), [])


class ClassificarViaApiTest(unittest.TestCase):
    def sessao(self, retorno):
        class S:
            chamado = None

            @staticmethod
            def post(url, files, timeout):
                S.chamado = (url, files["arquivo"][2])
                if isinstance(retorno, Exception):
                    raise retorno
                return retorno
        return S

    def test_sucesso_envia_jpeg_para_imagem(self):
        s = self.sessao(resposta(200, {"classe": "agua", "confianca": 0.7, "nivel_minimo": 2}))
        r = ingestao.classificar_via_api(b"x", "http://api:8000/", sessao=s)
        self.assertEqual(r["classe"], "agua")
        self.assertEqual(s.chamado, ("http://api:8000/imagem", "image/jpeg"))

    def test_imagem_recusada_nao_e_erro_da_api(self):
        for status in (400, 413, 415):
            self.assertEqual(ingestao.classificar_via_api(b"x", "http://api", sessao=self.sessao(resposta(status))),
                             ingestao.CLASSE_INVALIDA)

    def test_classificador_indisponivel_e_falha_de_rede_levantam_para_o_airflow_tentar_de_novo(self):
        for retorno in (resposta(503, "Classificador indisponivel"), resposta(500), requests.ConnectionError("x")):
            with self.assertRaises(ingestao.APIIndisponivel):
                ingestao.classificar_via_api(b"x", "http://api", sessao=self.sessao(retorno))


class AgregarTest(unittest.TestCase):
    def test_executa_upsert_para_os_ultimos_dias_e_confirma(self):
        conn = Conexao()
        n = ingestao.agregar_sensor_dia(conn, dias=3)
        sql, params = conn.execucoes[0]
        self.assertEqual(n, 3)
        self.assertEqual(params["dias"], 3)
        self.assertEqual(set(params["validas"]), {"lixo", "agua", "normal", "fora"})
        self.assertIn("ON CONFLICT (sensor_id, dia) DO UPDATE", sql)
        self.assertEqual(conn.commits, 1)

    def test_dias_invalido(self):
        with self.assertRaises(ValueError):
            ingestao.agregar_sensor_dia(Conexao(), dias=0)


if __name__ == "__main__":
    unittest.main()
