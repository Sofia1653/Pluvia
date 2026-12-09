"""Fusao por regra do nivel de alerta (0-3): modelo, sensor de nivel e foto.

O modelo estima a propensao a alagar (chuva, mare, historico, bairro); o sensor mede o nivel da agua AGORA e a foto
mostra o ponto. Nao ha historico do sensor para virar variavel do modelo, entao a combinacao e uma regra: vale o MAIOR
dos niveis disponiveis, e a resposta diz qual fonte determinou o resultado.

O nivel do sensor e a fracao da altura de montagem ocupada pela agua (25%, 50% e 75% = Atencao, Alerta e Critico), a mesma
regra do painel do dashboard e do alerta por e-mail do coletor. Limites, idades maximas e confianca minima da foto sao
PROVISORIOS: calibrar com a instalacao real do sensor.
So biblioteca padrao: roda na API e no Airflow.
"""
import os


def _numeros(nome, padrao):
    return tuple(float(x) for x in os.environ.get(nome, padrao).split(","))


# fracao da altura de montagem (%) ocupada pela agua que dispara os niveis 1, 2 e 3
LIMITES_AGUA_PCT = _numeros("PLUVIA_LIMITES_AGUA_PCT", "25,50,75")
ALTURA_PADRAO_CM = float(os.environ.get("PLUVIA_ALTURA_CM", "30"))      # sensor sem altura propria em `sensores`
IDADE_MAX_LEITURA_S = int(os.environ.get("PLUVIA_IDADE_MAX_LEITURA_S", "600"))   # leitura mais velha: sensor offline
IDADE_MAX_FOTO_S = int(os.environ.get("PLUVIA_IDADE_MAX_FOTO_S", "900"))
# o classificador e zero-shot com 4 classes (acaso = 0,25): foto pouco confiante nao aciona alerta
CONFIANCA_MIN_FOTO = float(os.environ.get("PLUVIA_CONFIANCA_MIN_FOTO", "0.6"))
# igual a CLASSES de applications/dashboard/classificador.py (nivel minimo de alerta de cada classe)
NIVEL_POR_CLASSE = {"normal": 0, "fora": 0, "lixo": 1, "agua": 2}
PRIORIDADE = ("sensor", "foto", "modelo")


def nivel_agua(nivel_agua_cm, altura_cm=ALTURA_PADRAO_CM, limites_pct=LIMITES_AGUA_PCT):
    """Nivel 0-3 pela fracao da altura ocupada pela agua; None se nao ha medida ou altura valida."""
    if nivel_agua_cm is None or not altura_cm or altura_cm <= 0:
        return None
    pct = 100 * nivel_agua_cm / altura_cm
    return sum(pct >= l for l in limites_pct)


def nivel_foto(classe, confianca, confianca_min=CONFIANCA_MIN_FOTO):
    """Nivel 0-3 pela classe da foto; None se nao ha foto classificada. Foto pouco confiante conta como 0."""
    if classe is None:
        return None
    if confianca is None or confianca < confianca_min:
        return 0
    return NIVEL_POR_CLASSE.get(classe, 0)


def fundir(nivel_modelo, nivel_sensor=None, nivel_foto=None):
    """Maior nivel entre as fontes disponiveis e as fontes que o atingem (vazio se ninguem indica risco)."""
    fontes = {"modelo": nivel_modelo, "sensor": nivel_sensor, "foto": nivel_foto}
    disponiveis = {k: v for k, v in fontes.items() if v is not None}
    final = max(disponiveis.values())
    origens = [k for k in PRIORIDADE if disponiveis.get(k) == final] if final > 0 else []
    return {"nivel_final": final, "origens": origens}
