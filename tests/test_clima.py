import sys
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import re

import chuva
import clima
import ingestao


class Conexao:
    def __init__(self):
        self.execucoes, self.lotes, self.commits = [], [], 0

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self.execucoes.append((" ".join(sql.split()), params))

    def executemany(self, sql, linhas):
        self.lotes.append((" ".join(sql.split()), list(linhas)))

    def fetchone(self):
        return (7,)

    def commit(self):
        self.commits += 1


def sessao_com(corpo):
    class S:
        @staticmethod
        def get(url, params, timeout):
            return SimpleNamespace(status_code=200, json=lambda: corpo, text="")
    return S


class SqlTest(unittest.TestCase):
    def test_nenhuma_consulta_tem_percentual_solto(self):
        # psycopg2 trata todo % como marcador de parametro: so valem %s, %(nome)s e %% (erro real: "~22%" num texto)
        for modulo in (clima, ingestao):
            for nome in dir(modulo):
                valor = getattr(modulo, nome)
                if nome.startswith("SQL_") and isinstance(valor, str):
                    self.assertIsNone(re.search(r"%(?!\(\w+\)s|s|%)", valor), f"{modulo.__name__}.{nome} tem % solto")


class ClimaTest(unittest.TestCase):
    def test_chuva_cadastra_a_estacao_e_grava_por_upsert(self):
        conn = Conexao()
        s = sessao_com({"hourly": {"time": ["2026-12-03T03:00", "2026-12-03T04:00"], "precipitation": [0.2, 1.4]}})
        r = clima.atualizar_chuva(conn, sessao=s)
        self.assertEqual(r["horas"], 2)
        self.assertEqual(r["ultima"], "2026-12-03T04:00:00+00:00")
        self.assertTrue(any("INTO fontes" in sql for sql, _ in conn.execucoes))
        self.assertTrue(any("INTO estacoes" in sql for sql, _ in conn.execucoes))
        sql, linhas = conn.lotes[0]
        self.assertIn("ON CONFLICT (estacao_id, ts_utc) DO UPDATE", sql)
        self.assertEqual(linhas, [(7, datetime(2026, 12, 3, 3, tzinfo=timezone.utc), 0.2),
                                  (7, datetime(2026, 12, 3, 4, tzinfo=timezone.utc), 1.4)])
        self.assertGreaterEqual(conn.commits, 2)

    def test_chuva_sem_nenhuma_hora_falha_em_vez_de_gravar_nada(self):
        conn = Conexao()
        with self.assertRaises(chuva.OpenMeteoIndisponivel):
            clima.atualizar_chuva(conn, sessao=sessao_com({"hourly": {"time": ["2026-12-03T03:00"], "precipitation": [None]}}))
        self.assertEqual(conn.lotes, [])

    def test_mare_grava_ontem_ate_sete_dias_a_frente(self):
        conn = Conexao()
        n = clima.atualizar_mare(conn, hoje=date(2026, 12, 3))
        sql, linhas = conn.lotes[0]
        self.assertEqual(n, 9 * 24)                                   # ontem + hoje + 7 dias
        self.assertIn("ON CONFLICT (ts_utc) DO UPDATE", sql)
        self.assertEqual(linhas[0][0], datetime(2026, 12, 2, 3, tzinfo=timezone.utc))
        self.assertEqual(conn.commits, 1)


if __name__ == "__main__":
    unittest.main()
