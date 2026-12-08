import re
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import campo
import chuva

HOJE = date(2026, 12, 7)


def horas_chuva(valor=0.1):
    h = {}
    for k in range(32):
        h.update({t: valor for t in chuva._horas_do_dia(HOJE - timedelta(days=k))})
    return h


class Conexao:
    """Responde cada consulta pelo texto: base (sensor_dia), chuva horaria e niveis ja gravados."""

    def __init__(self, base=(), niveis=(), horas=None):
        self.base, self.niveis, self.horas = list(base), list(niveis), horas if horas is not None else horas_chuva()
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
        if "FROM sensor_dia" in self._ultimo:
            return self.base
        if "FROM dados_campo_dia" in self._ultimo:
            return self.niveis
        return list(self.horas.items())

    def commit(self):
        self.commits += 1


def linha_base(sensor="sensor01", dia=HOJE, nivel_max=20.0, altura=30.0, fotos=2, nivel_foto=2, prob=0.01, nivel_modelo=1):
    # ordem de SQL_BASE: sensor_id, dia, unidade_id, n_leituras, altura_cm, nivel_max_cm, nivel_mediano_cm, n_fotos_classif,
    #                    n_fotos_lixo, n_fotos_agua, nivel_foto_max, prob_max, nivel_max, modelo
    return (sensor, dia, 7, 100, altura, nivel_max, 18.0, fotos, 0, 1, nivel_foto, prob, nivel_modelo, "risco_alagamento_cenario_B")


class AtualizarDadosCampoTest(unittest.TestCase):
    def test_monta_o_registro_com_sensor_foto_modelo_chuva_e_mare(self):
        conn = Conexao([linha_base()])
        n = campo.atualizar_dados_campo(conn, dias=7, hoje=HOJE)
        self.assertEqual(n, 1)
        sql, registros = conn.lotes[0]
        self.assertIn("ON CONFLICT (sensor_id, dia) DO UPDATE", sql)
        r = registros[0]
        self.assertEqual((r["sensor_id"], r["dia"], r["unidade_id"]), ("sensor01", HOJE, 7))
        self.assertEqual(r["nivel_sensor_max"], 2)                                  # 20 cm de 30 cm = 66%
        self.assertEqual((r["nivel_foto_max"], r["nivel_modelo_max"], r["modelo_nome"]), (2, 1, "risco_alagamento_cenario_B"))
        self.assertAlmostEqual(r["chuva_dia_mm"], 2.4, places=1)                     # 24 horas x 0,1 mm
        self.assertAlmostEqual(r["chuva_ult30d_mm"], 72.0, places=1)
        self.assertLess(r["mare_min_dia_m"], r["mare_max_dia_m"])
        self.assertEqual(conn.commits, 1)

    def test_a_janela_termina_hoje_e_tem_o_tamanho_pedido(self):
        conn = Conexao([linha_base()])
        campo.atualizar_dados_campo(conn, dias=3, hoje=HOJE)
        params = conn.execucoes[0][1]
        self.assertEqual((params["inicio"], params["fim"]), (date(2026, 12, 5), HOJE))

    def test_chuva_de_30_dias_do_dia_mais_antigo_da_janela_vem_completa(self):
        conn = Conexao([linha_base(dia=HOJE - timedelta(days=6))])
        campo.atualizar_dados_campo(conn, dias=7, hoje=HOJE)
        desde = next(p["desde"] for sql, p in conn.execucoes if "observacoes_chuva" in sql)
        primeira_hora_necessaria = min(chuva._horas_do_dia(HOJE - timedelta(days=6 + 30)))
        self.assertLessEqual(desde, primeira_hora_necessaria)

    def test_sem_fotos_classificadas_nao_ha_nivel_de_foto(self):
        conn = Conexao([linha_base(fotos=0, nivel_foto=0)])                          # a consulta devolve 0 quando so ha fotos sem classe
        campo.atualizar_dados_campo(conn, hoje=HOJE)
        self.assertIsNone(conn.lotes[0][1][0]["nivel_foto_max"])

    def test_sem_altura_valida_nao_ha_nivel_de_sensor(self):
        conn = Conexao([linha_base(altura=0)])
        campo.atualizar_dados_campo(conn, hoje=HOJE)
        self.assertIsNone(conn.lotes[0][1][0]["nivel_sensor_max"])

    def test_dia_antigo_sem_chuva_gravada_fica_com_valores_vazios_em_vez_de_falhar(self):
        conn = Conexao([linha_base(dia=HOJE - timedelta(days=6))], horas={})
        campo.atualizar_dados_campo(conn, hoje=HOJE)
        r = conn.lotes[0][1][0]
        self.assertIsNone(r["chuva_dia_mm"])
        self.assertIsNone(r["chuva_d1_mm"])
        self.assertIsNotNone(r["mare_max_dia_m"])                                    # a mare e calculada, nao depende de dados gravados

    def test_sem_dados_no_periodo_nao_grava_nada(self):
        conn = Conexao([])
        self.assertEqual(campo.atualizar_dados_campo(conn, hoje=HOJE), 0)
        self.assertEqual(conn.lotes, [])

    def test_usa_a_confianca_minima_e_as_classes_da_foto_da_fusao(self):
        conn = Conexao([linha_base()])
        campo.atualizar_dados_campo(conn, hoje=HOJE)
        params = conn.execucoes[0][1]
        self.assertEqual(params["conf"], 0.6)
        self.assertEqual(set(params["classes"]), {"lixo", "agua", "normal", "fora"})


class CruzarTest(unittest.TestCase):
    def test_marca_e_conta_cada_divergencia(self):
        niveis = [("sensor01", HOJE, 3, 0, 0),                       # modelo subestimou + foto e sensor divergem
                  ("sensor01", HOJE - timedelta(days=1), 0, 3, None),  # alarme sem confirmacao
                  ("sensor01", HOJE - timedelta(days=2), 1, 1, 1),   # tudo em acordo
                  ("demo", HOJE, None, 2, 2)]                        # sem sensor: nada a comparar
        conn = Conexao(niveis=niveis)
        resumo = campo.cruzar_previsao_sensor(conn, hoje=HOJE)
        self.assertEqual(resumo, {"dias_avaliados": 4, "modelo_subestimou": 1, "alarme_sem_confirmacao": 1, "foto_sensor_divergem": 1})
        sql, registros = conn.lotes[0]
        self.assertIn("UPDATE dados_campo_dia", sql)
        por_dia = {(r["sensor_id"], r["dia"]): r for r in registros}
        self.assertTrue(por_dia[("sensor01", HOJE)]["modelo_subestimou"])
        self.assertTrue(por_dia[("sensor01", HOJE - timedelta(days=1))]["alarme_sem_confirmacao"])
        self.assertFalse(por_dia[("sensor01", HOJE - timedelta(days=2))]["foto_sensor_divergem"])
        self.assertIsNone(por_dia[("demo", HOJE)]["modelo_subestimou"])
        self.assertEqual(conn.commits, 1)

    def test_sem_dias_nao_atualiza_nada(self):
        conn = Conexao(niveis=[])
        self.assertEqual(campo.cruzar_previsao_sensor(conn, hoje=HOJE)["dias_avaliados"], 0)
        self.assertEqual(conn.lotes, [])


class SqlTest(unittest.TestCase):
    def test_nenhuma_consulta_tem_percentual_solto(self):
        for nome in dir(campo):
            valor = getattr(campo, nome)
            if nome.startswith("SQL_") and isinstance(valor, str):
                self.assertIsNone(re.search(r"%(?!\(\w+\)s|s|%)", valor), f"campo.{nome} tem % solto")


if __name__ == "__main__":
    unittest.main()
