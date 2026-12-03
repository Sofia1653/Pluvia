"""Mare astronomica de Recife (F17) para qualquer data, e as variaveis de mare que o modelo usa.

Os coeficientes (data/mare_recife_coeficientes.json) vem da analise harmonica da UHSLC 712; ver
data/gerar_coeficientes_mare.py. Python puro: roda no Airflow e na API sem dependencias extras.
So a mare astronomica (anomalia em metros, media zero): nao inclui mare meteorologica nem ressaca.
"""
import json
import math
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

UTC_RECIFE = timezone(timedelta(hours=-3))           # Recife nao tem horario de verao: o dia local e UTC-3 o ano todo
_ARQUIVO = Path(__file__).resolve().parent.parent / "data" / "mare_recife_coeficientes.json"


def _carregar():
    dados = json.loads(_ARQUIVO.read_text(encoding="utf-8"))
    epoca = datetime.strptime(dados["epoca_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    termos = [(math.radians(c["graus_por_hora"]), c["cos"], c["sin"]) for c in dados["constituintes"]]
    return epoca, termos


_EPOCA, _TERMOS = _carregar()


def mare_m(instante):
    """Altura prevista (m, anomalia) no instante dado. Datetime sem fuso e tratado como UTC."""
    if instante.tzinfo is None:
        instante = instante.replace(tzinfo=timezone.utc)
    h = (instante - _EPOCA).total_seconds() / 3600
    return sum(c * math.cos(w * h) + s * math.sin(w * h) for w, c, s in _TERMOS)


def serie_dia(dia):
    """As 24 mares horarias do dia local (America/Recife): lista de (instante_utc, altura_m)."""
    inicio = datetime(dia.year, dia.month, dia.day, tzinfo=UTC_RECIFE)
    horas = [(inicio + timedelta(hours=i)).astimezone(timezone.utc) for i in range(24)]
    return [(t, mare_m(t)) for t in horas]


def features_mare_dia(dia, hora_pico_utc=None):
    """Variaveis de mare de um dia local, com os mesmos nomes e definicoes do schema.sql (view features_dia).

    mare_max/min/amp_dia_m: extremos das 24 horas do dia. mare_na_hora_pico_chuva_m e mare_subindo_na_hora_pico
    so existem se `hora_pico_utc` (hora cheia de maior chuva do dia) for informada; sem chuva ficam None.
    """
    alturas = [a for _, a in serie_dia(dia)]
    f = {"mare_max_dia_m": max(alturas), "mare_min_dia_m": min(alturas),
         "mare_amp_dia_m": max(alturas) - min(alturas),
         "mare_na_hora_pico_chuva_m": None, "mare_subindo_na_hora_pico": None}
    if hora_pico_utc is not None:
        agora = mare_m(hora_pico_utc)
        f["mare_na_hora_pico_chuva_m"] = agora
        f["mare_subindo_na_hora_pico"] = int(mare_m(hora_pico_utc + timedelta(hours=1)) > agora)
    return f


def mare_horaria(inicio, dias):
    """Linhas (instante_utc, altura_m) hora a hora, de `inicio` (date, dia local) por `dias` dias. Arredonda a 1 mm,
    como a serie original, para gravar em mare_prevista."""
    linhas = []
    for i in range(dias):
        linhas += [(t, round(a, 3)) for t, a in serie_dia(inicio + timedelta(days=i))]
    return linhas
