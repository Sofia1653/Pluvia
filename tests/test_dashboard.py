import io
import json
import os
import sys
import unittest
import urllib.error
import urllib.request
from contextlib import ExitStack, contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import psycopg
import pandas as pd
import streamlit as st
from streamlit.testing.v1 import AppTest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "applications" / "dashboard"))
import app as dashboard
import fontes

ARQUIVO_APP = str(RAIZ / "applications" / "dashboard" / "app.py")


def _png():
    import io
    from PIL import Image
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), "white").save(buffer, format="PNG")
    return buffer.getvalue()


class Cursor:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class BancoTeste:
    """Banco falso: responde pelo texto da consulta. Os atributos de classe ajustam o cenario de cada teste."""
    previsoes = []          # (bairro, probabilidade, nivel, gerada_em, versao)
    execucoes = []          # (cenario, modelo, ultima)
    fotos = {}              # sensor -> [(ts, caminho, classe, confianca)]
    ultima_geral = None     # (sensor, ts) ou None = calcula a partir dos registros
    dados_campo = []        # (dia, sensor, bairro, nivel_sensor, nivel_modelo, nivel_foto, nivel_max_cm, prob, chuva, 3 marcas)

    def __init__(self):
        agora = datetime.now(timezone.utc)
        self.registros = [
            (agora - timedelta(minutes=30), "A", 10.0),
            (agora - timedelta(minutes=20), "A", 20.0),
            (agora - timedelta(seconds=5), "B", 25.0),
        ]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def close(self):
        pass

    def execute(self, sql, params=None):
        if "DISTINCT sensor_id" in sql:
            return Cursor([("A",), ("B",)])
        if "FROM dados_campo_dia" in sql:
            return Cursor(self.dados_campo)
        if "FROM sensores s JOIN unidades" in sql:
            return Cursor([("Afogados",)] if params[0] == "A" else [])
        if "FROM fotos_sensor" in sql:
            return Cursor(self.fotos.get(params[0], [])[:params[1]])
        if "FROM dataset_historico" in sql:
            return Cursor([("Afogados", -8.0777, -34.9112), ("Ibura", -8.1, -34.95)])
        if "GROUP BY cenario, modelo_nome" in sql:
            return Cursor(self.execucoes)
        if "SELECT DISTINCT ON (p.unidade_id)" in sql:
            return Cursor(self.previsoes)
        if "FROM previsoes p" in sql:
            return Cursor([(datetime.now(timezone.utc), date.today(), 0.001, 1)])
        if "SELECT sensor_id, ts_utc FROM leituras_sensor" in sql:
            ultimo = max(self.registros, key=lambda r: r[0])
            return Cursor([self.ultima_geral or (ultimo[1], ultimo[0])])
        sensor = params[0]
        registros = [r for r in self.registros if r[1] == sensor]
        if "MIN(distancia_cm)" in sql:
            valores = [r[2] for r in registros if params[1] <= r[0] < params[2]]
            return Cursor([(min(valores) if valores else None,)])
        if "LIMIT 1" in sql:
            return Cursor([(registros[-1][0], registros[-1][2])] if registros else [])
        return Cursor([r for r in registros if params[1] <= r[0] < params[2]])


def risco_ficticio(nivel_modelo=1, nivel_final=1, sensor_status="ok"):
    return {"bairro": "Afogados", "cenario": "real", "probabilidade": 0.0123, "nivel_risco": nivel_modelo,
            "nivel_modelo": nivel_modelo, "nivel_sensor": None, "nivel_foto": None, "nivel_final": nivel_final,
            "origens_final": ["modelo"], "sensor_status": sensor_status, "modelo": "risco_alagamento_cenario_B", "versao": "1"}


METRICAS = {"modelo": "risco_alagamento_cenario_B", "versao": "1", "alias": "campeao", "cenario": "B", "run_id_metricas": "abc",
            "metricas": {"pr_auc": 0.02, "roc_auc": 0.86, "taxa_base": 0.0007, "recall_top1": 0.29, "precisao_top1": 0.02, "f1_top1": 0.04}}


def servicos(**mudancas):
    """Substitui as chamadas de rede de fontes.py por respostas fixas; `mudancas` troca ou derruba (Exception) alguma."""
    base = {
        "risco_do_ponto": risco_ficticio(), "metricas_modelo": METRICAS, "saude_api": {"status": "ok", "banco": "ok", "broker": "ok", "mlflow": "ok", "modelo": "ok"},
        "mlflow_ok": True, "airflow_saude": ("healthy", None), "broker_ok": True,
        "execucoes_dags": [{"dag": "pluvia_inferencia", "pausada": False, "ultimo_estado": "success",
                            "ultimo_sucesso": datetime.now(timezone.utc) - timedelta(minutes=5)}],
        "tabela_niveis": pd.DataFrame({"nivel": [0, 1, 2, 3], "linhas": [100, 10, 5, 1], "eventos": [5, 2, 3, 6], "taxa_%": [0.1, 0.2, 0.3, 0.4], "% dos eventos": [31.0, 14.0, 15.0, 40.0]}),
        "metricas_por_ano": pd.DataFrame({"ano": [2018, 2019], "pr_auc": [0.1, 0.2], "roc_auc": [0.8, 0.9], "recall_top1": [0.3, 0.4], "positivos": [1, 5]}),
        "painel_validacao": _png(), "importancia_variaveis": _png(), "run_do_modelo": "run1",
    }
    base.update(mudancas)
    patchs = {}
    for nome, valor in base.items():
        patchs[nome] = (lambda v: (lambda *a, **k: (_ for _ in ()).throw(v) if isinstance(v, Exception) else v))(valor)
    return patch.multiple(fontes, **patchs)


# o painel original (Thiago) consulta a API com urllib: respostas no formato dela
METRICAS_ORIGINAL = {"modelo": "risco_alagamento", "versao": "1", "alias": "campeao", "cenario": "A", "run_id_metricas": "avaliacao1",
                     "metricas_vinculadas_ao_modelo": True,
                     "metricas": {"pr_auc": 0.057, "roc_auc": 0.893, "recall_top1": 0.475, "recall_top5": 0.636}}


def _urlopen_falso(url, timeout=None):
    if "/metricas/painel" in url:
        return io.BytesIO(_png())
    if "/metricas" in url:
        return io.BytesIO(json.dumps(METRICAS_ORIGINAL).encode())
    raise urllib.error.URLError("sem rede nos testes")


@contextmanager
def ambiente(banco=BancoTeste, conectar=None, urlopen=_urlopen_falso, **mudancas):
    """Tudo que a tela consulta, substituido: banco, servicos de fontes.py e a API usada pelo painel original."""
    fontes.limpar_cache()
    st.cache_data.clear()
    with ExitStack() as pilha:
        pilha.enter_context(patch.dict(os.environ, {"PLUVIA_DB_URL": "postgresql://teste"}))
        pilha.enter_context(patch("psycopg.connect", side_effect=conectar or (lambda *a, **k: banco())))
        pilha.enter_context(servicos(**mudancas))
        pilha.enter_context(patch("urllib.request.urlopen", side_effect=urlopen))
        yield


def executar(banco=BancoTeste, **mudancas):
    with ambiente(banco, **mudancas):
        return AppTest.from_file(ARQUIVO_APP, default_timeout=30).run()


def metricas_da_tela(app):
    return {m.label: m.value for m in app.metric}


class FuncoesPuras(unittest.TestCase):
    def test_rotulos_e_semaforo(self):
        self.assertEqual(dashboard.rotulo_nivel(2), "🟠 Alerta")
        self.assertEqual(dashboard.rotulo_nivel(None), "—")
        self.assertEqual((dashboard.semaforo(True), dashboard.semaforo(False), dashboard.semaforo(None)), ("🟢", "🔴", "⚪"))

    def test_cenario_do_modelo_pelo_nome_no_registry(self):
        self.assertEqual((dashboard.cenario_do_modelo("risco_alagamento_cenario_B"), dashboard.cenario_do_modelo("risco_alagamento"),
                          dashboard.cenario_do_modelo(None)), ("B", "A", "A"))

    def test_nivel_da_foto_exige_classe_confianca_e_foto_recente(self):
        agora = datetime.now(timezone.utc)
        foto = lambda classe, conf, idade_s: {"classe": classe, "confianca": conf, "timestamp": agora - timedelta(seconds=idade_s)}
        self.assertEqual(dashboard.nivel_da_foto(foto("agua", 0.9, 60), agora), 2)
        self.assertEqual(dashboard.nivel_da_foto(foto("agua", 0.4, 60), agora), 0)           # pouco confiante
        self.assertIsNone(dashboard.nivel_da_foto(foto("agua", 0.9, 3600), agora))            # antiga
        self.assertIsNone(dashboard.nivel_da_foto(foto(None, None, 5), agora))                # ainda sem classe
        self.assertIsNone(dashboard.nivel_da_foto(None, agora))

    def test_tabela_relacao_traz_as_quatro_linhas_e_diz_quem_determinou(self):
        foto = {"classe": "agua", "confianca": 0.9}
        t = dashboard.tabela_relacao(18.0, 2, 30, foto, 2, risco_ficticio(1), 2, ["sensor", "foto"])
        self.assertEqual(list(t["Fonte"]), ["Sensor ultrassônico", "Imagem (ESP32-CAM)", "Modelo de risco (bairro, hoje)", "Nível final (maior)"])
        self.assertEqual(list(t["Nível"]), ["🟠 Alerta", "🟠 Alerta", "🟡 Atencao", "🟠 Alerta"])
        self.assertIn("sensor, foto", t["O que mostra"].iloc[3])
        self.assertIn("1.23%", t["O que mostra"].iloc[2])

    def test_tabela_relacao_sem_dados(self):
        t = dashboard.tabela_relacao(None, None, None, None, None, None, None, [])
        self.assertEqual(list(t["Nível"]), ["—", "—", "—", "—"])
        self.assertEqual(list(t["O que mostra"][:3]), ["sem leitura", "sem foto", "sem previsão"])


class DashboardTest(unittest.TestCase):
    def tearDown(self):
        BancoTeste.previsoes, BancoTeste.execucoes, BancoTeste.fotos, BancoTeste.ultima_geral, BancoTeste.dados_campo = [], [], {}, None, []

    def test_filtro_sensor_maximo_e_sensor_parado(self):
        app = executar()
        self.assertFalse(app.exception)
        metricas = metricas_da_tela(app)
        self.assertEqual(metricas["Máximo de hoje"], "20.0 cm")
        self.assertEqual(metricas["Status do ponto"], "Sem leitura recente")
        self.assertTrue(any("não envia leituras" in w.value for w in app.warning))
        with ambiente():
            app.selectbox[0].select("B").run()
            self.assertFalse(app.exception)
            metricas = metricas_da_tela(app)
            self.assertEqual(metricas["Nível da água"], "5.0 cm")
            self.assertFalse(any("não envia leituras" in w.value for w in app.warning))
            ontem = datetime.now(dashboard.FUSO).date() - timedelta(days=1)     # o dia do painel e o de Recife, nao o do relogio local
            app.date_input[0].set_value(ontem).run()
            app.date_input[1].set_value(ontem).run()
            self.assertTrue(any("Nenhuma leitura" in i.value for i in app.info))
            self.assertEqual(metricas_da_tela(app)["Nível da água"], "5.0 cm")

    def test_status_do_ponto_funde_sensor_foto_e_modelo(self):
        agora = datetime.now(timezone.utc)
        BancoTeste.fotos = {"B": [(agora - timedelta(seconds=30), "imagens/b/x.jpg", "agua", 0.9)]}
        app = executar(risco_do_ponto=risco_ficticio(nivel_modelo=0, nivel_final=0))
        self.assertEqual(metricas_da_tela(app)["Status do ponto"], "Sem leitura recente")      # o sensor A (padrao) esta parado
        # sensor B: 25 cm de distancia, altura 30 -> 5 cm de agua = 16% (Normal); a foto "agua" (nivel 2) puxa o status
        with ambiente():
            app.selectbox[0].select("B").run()
            # o seletor de sensor vive no fragmento do painel original: a secao nova acompanha na proxima atualizacao (5 s)
            app.run()
            m = metricas_da_tela(app)
            self.assertEqual(m["Status integrado"], "🟠 Alerta")                  # sensor 16% (0) + foto "agua" (2) + modelo 0
            self.assertEqual(m["Status do ponto"], "🟢 Normal")                   # o status original (sensor + analise local) segue igual
            self.assertEqual(m["Foto classificada pela DAG"], "Agua acumulada")
            self.assertEqual(m["Leituras em alerta (período)"], "0")

    def test_aba_de_risco_conta_niveis_e_bairros_em_alerta(self):
        agora = datetime.now(timezone.utc)
        BancoTeste.execucoes = [("real", "risco_alagamento_cenario_B", agora)]
        BancoTeste.previsoes = [("Afogados", 0.02, 3, agora, "1"), ("Ibura", 0.004, 2, agora, "1"), ("Aflitos", 0.0001, 0, agora, "1")]
        app = executar()
        self.assertFalse(app.exception)
        m = metricas_da_tela(app)
        self.assertEqual((m["🟢 Normal"], m["🟡 Atencao"], m["🟠 Alerta"], m["🔴 Critico"]), ("1", "0", "1", "1"))
        self.assertEqual(m["Bairros em alerta (nível Alerta ou Crítico)"], "2")
        self.assertFalse(any("Cenário simulado" in w.value for w in app.warning))

    def test_cenario_simulado_e_avisado(self):
        agora = datetime.now(timezone.utc)
        BancoTeste.execucoes = [("chuva_extrema", "risco_alagamento_cenario_B", agora)]
        BancoTeste.previsoes = [("Afogados", 0.02, 3, agora, "1")]
        app = executar()
        self.assertTrue(any("Cenário simulado (chuva_extrema)" in w.value for w in app.warning))

    def test_validacao_cruzada_mostra_contagens_tabela_e_explicacoes(self):
        hoje = date.today()
        BancoTeste.dados_campo = [
            (hoje, "sensor01", "Afogados", 3, 0, 0, 25.0, 0.0001, 4.0, True, False, True),      # subestimou + foto x sensor divergem
            (hoje - timedelta(days=1), "sensor01", "Afogados", 0, 3, None, 2.0, 0.02, 30.0, False, True, None),
            (hoje - timedelta(days=2), "sensor01", "Afogados", 1, 1, 1, 8.0, 0.001, 1.0, False, False, False),
        ]
        app = executar()
        self.assertFalse(app.exception)
        m = metricas_da_tela(app)
        self.assertEqual((m["Dias de campo avaliados"], m["Modelo subestimou"], m["Alarme sem confirmação"], m["Foto e ultrassom divergem"]),
                         ("3", "1", "1", "1"))
        tabela = next(d.value for d in app.dataframe if "Divergências" in d.value.columns)
        self.assertEqual(len(tabela), 3)
        self.assertIn("modelo subestimou", tabela["Divergências"].iloc[0])
        self.assertIn("foto × ultrassom divergem", tabela["Divergências"].iloc[0])
        self.assertEqual(tabela["Divergências"].iloc[2], "—")
        self.assertEqual(tabela["Nível da foto"].iloc[1], "—")                              # sem foto classificada no dia
        self.assertTrue(any("O que cada divergência quer dizer (3)" in e.label for e in app.expander))

    def test_validacao_cruzada_sem_dados_explica_de_onde_vem(self):
        app = executar()
        self.assertFalse(app.exception)
        self.assertTrue(any("pluvia_preparacao" in i.value for i in app.info))

    def test_sem_previsao_para_a_data(self):
        app = executar()
        self.assertTrue(any("Ainda não há previsão" in i.value for i in app.info))

    def test_atualizacoes_seguidas_nao_quebram_nenhuma_aba(self):
        # o painel se atualiza sozinho a cada 5-60 s: a segunda e a terceira execucao precisam dar o mesmo resultado
        agora = datetime.now(timezone.utc)
        BancoTeste.execucoes = [("real", "risco_alagamento_cenario_B", agora)]
        BancoTeste.previsoes = [("Afogados", 0.02, 3, agora, "1")]
        with ambiente():
            app = AppTest.from_file(ARQUIVO_APP, default_timeout=30).run()
            primeira = metricas_da_tela(app)
            for _ in range(2):
                app.run()
                self.assertFalse(app.exception)
            self.assertEqual({k: v for k, v in metricas_da_tela(app).items() if "há" not in v}, {k: v for k, v in primeira.items() if "há" not in v})

    def test_aba_modelo_mostra_metricas_da_api_e_avisa_quando_nao_ha_tabela_do_cenario(self):
        app = executar(tabela_niveis=fontes.FonteIndisponivel("sem csv"))
        m = metricas_da_tela(app)
        self.assertEqual((m["PR-AUC (cenário B)"], m["Versão em produção"], m["Recall no top 1% (cenário B)"]), ("0.020", "1", "29.0%"))
        self.assertTrue(any("só existe no MLflow para o cenário A" in i.value for i in app.info))

    def test_figura_invalida_no_mlflow_nao_derruba_a_aba(self):
        app = executar(painel_validacao=b"isto nao e uma imagem")
        self.assertFalse(app.exception)
        self.assertTrue(any("Figura indisponível no MLflow: painel de validação" in i.value for i in app.info))

    def test_api_fora_nao_derruba_a_tela(self):
        app = executar(risco_do_ponto=fontes.FonteIndisponivel("api"), metricas_modelo=fontes.FonteIndisponivel("api"),
                       saude_api=fontes.FonteIndisponivel("api"))
        self.assertFalse(app.exception)
        self.assertTrue(any("A API de risco indisponível" in w.value for w in app.warning))
        self.assertTrue(any("A API de métricas indisponível" in w.value for w in app.warning))
        m = metricas_da_tela(app)
        self.assertEqual(m["API"], "🔴 fora")
        self.assertEqual(m["Máximo de hoje"], "20.0 cm")                       # o resto da tela segue funcionando

    def test_sistema_mostra_semaforos_e_dags(self):
        app = executar(mlflow_ok=fontes.FonteIndisponivel("mlflow"), broker_ok=False)
        m = metricas_da_tela(app)
        self.assertEqual((m["PostgreSQL"], m["MLflow"], m["Broker MQTT"], m["Airflow"], m["API"]),
                         ("🟢 ok", "🔴 fora", "🔴 fora", "🟢 ok", "🟢 ok"))
        self.assertEqual(m["Coletor e sensor"], "🟢 ok")
        tabelas = [df.value for df in app.dataframe]
        self.assertTrue(any("pluvia_inferencia" in str(t["DAG"].tolist()) for t in tabelas if "DAG" in t))

    def test_sensor_que_para_de_enviar_gera_alerta_no_sistema(self):
        BancoTeste.ultima_geral = ("A", datetime.now(timezone.utc) - timedelta(minutes=30))
        app = executar()
        self.assertTrue(any("Nenhuma mensagem do sensor A" in e.value for e in app.error))
        self.assertEqual(metricas_da_tela(app)["Coletor e sensor"], "🔴 fora")

    def test_banco_indisponivel_mostra_erro_e_mantem_o_monitoramento(self):
        def fora(*a, **k):
            raise psycopg.OperationalError("fora")
        with ambiente(conectar=fora):
            app = AppTest.from_file(ARQUIVO_APP, default_timeout=30).run()
        self.assertFalse(app.exception)
        self.assertTrue(any("PostgreSQL" in e.value for e in app.error))
        self.assertEqual(metricas_da_tela(app)["PostgreSQL"], "🔴 fora")       # a aba Sistema continua mostrando o estado
        self.assertEqual(metricas_da_tela(app)["API"], "🟢 ok")


class PainelOriginalTest(unittest.TestCase):
    """O painel original (sensor, fotos locais com CLIP opcional e metricas da API) continua funcionando ao lado dos acrescimos."""

    def test_associacao_de_camera_usa_foto_correta_e_recente(self):
        agora = datetime.now()
        fotos = [
            {"sensor": "camera_a", "arquivo": "a.jpg", "timestamp": agora - timedelta(seconds=5)},
            {"sensor": "camera_b", "arquivo": "b.jpg", "timestamp": agora - timedelta(seconds=2)},
        ]
        analises = pd.DataFrame([
            {"arquivo": "a.jpg", "nivel_minimo": 2},
            {"arquivo": "b.jpg", "nivel_minimo": 3},
        ])
        nivel, analise = dashboard.nivel_imagem_recente(fotos, analises, "camera_a", agora)
        self.assertEqual((nivel, analise["arquivo"]), (2, "a.jpg"))
        self.assertEqual(dashboard.nivel_imagem_recente(fotos, analises, "Nenhuma", agora), (0, None))
        self.assertEqual(dashboard.nivel_imagem_recente(fotos, analises, "camera_a", agora + timedelta(minutes=11))[0], 0)

    def test_status_geral_e_o_maior_entre_sensor_e_imagem(self):
        self.assertEqual((dashboard.status_geral(1, 2), dashboard.status_geral(3, None), dashboard.status_geral(0, 0)), (2, 3, 0))

    def test_secao_de_metricas_original_mostra_os_valores_da_api(self):
        with ambiente():
            app = AppTest.from_file(ARQUIVO_APP, default_timeout=30).run()
        self.assertFalse(app.exception)
        m = metricas_da_tela(app)
        self.assertEqual((m["PR-AUC"], m["ROC-AUC"], m["Recall top 1%"], m["Recall top 5%"]), ("0.057", "0.893", "47.50%", "63.60%"))
        self.assertTrue(any("Desempenho do modelo de risco" in h.value for h in app.subheader))

    def test_secao_de_metricas_original_avisa_quando_a_api_cai(self):
        def cai(url, timeout=None):
            raise urllib.error.URLError("api fora")
        with ambiente(urlopen=cai):
            app = AppTest.from_file(ARQUIVO_APP, default_timeout=30).run()
        self.assertFalse(app.exception)
        self.assertTrue(any("Não foi possível consultar as métricas do modelo na API" in w.value for w in app.warning))

    def test_seletor_manual_de_camera_e_o_botao_de_ia_continuam_na_tela(self):
        app = executar()
        self.assertTrue(any(s.label == "Câmera associada ao sensor" for s in app.selectbox))
        self.assertTrue(any(s.label == "Analisar fotos com IA (CLIP)" for s in app.toggle))
        self.assertTrue(any(s.label == "Sensor" for s in app.selectbox))


if __name__ == "__main__":
    unittest.main()
