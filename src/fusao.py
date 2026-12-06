"""Fusao por regra do nivel de alerta (0-3): modelo, sensor de nivel e foto.

O modelo estima a propensao a alagar (chuva, mare, historico, bairro); o sensor mede o nivel da agua AGORA e a foto
mostra o ponto. Nao ha historico do sensor para virar variavel do modelo, entao a combinacao e uma regra: vale o MAIOR
dos niveis disponiveis, e a resposta diz qual fonte determinou o resultado.

Limiares, idades maximas e confianca minima da foto sao PROVISORIOS: calibrar com a instalacao real do sensor.
So biblioteca padrao: roda na API e no Airflow.
"""
import os


def _numeros(nome, padrao):
    return tuple(float(x) for x in os.environ.get(nome, padrao).split(","))


# nivel da agua (cm acima do fundo) que dispara os niveis 1, 2 e 3
LIMIARES_AGUA_CM = _numeros("PLUVIA_LIMIARES_AGUA_CM", "5,15,30")
IDADE_MAX_LEITURA_S = int(os.environ.get("PLUVIA_IDADE_MAX_LEITURA_S", "600"))   # leitura mais velha: sensor offline
IDADE_MAX_FOTO_S = int(os.environ.get("PLUVIA_IDADE_MAX_FOTO_S", "900"))
# o classificador e zero-shot com 4 classes (acaso = 0,25): foto pouco confiante nao aciona alerta
CONFIANCA_MIN_FOTO = float(os.environ.get("PLUVIA_CONFIANCA_MIN_FOTO", "0.6"))
# igual a CLASSES de applications/dashboard/classificador.py (nivel minimo de alerta de cada classe)
NIVEL_POR_CLASSE = {"normal": 0, "fora": 0, "lixo": 1, "agua": 2}
PRIORIDADE = ("sensor", "foto", "modelo")


def nivel_agua(nivel_agua_cm, limiares=LIMIARES_AGUA_CM):
    """Nivel 0-3 pela altura da agua; None se nao ha medida."""
    if nivel_agua_cm is None:
        return None
    return sum(nivel_agua_cm >= l for l in limiares)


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
