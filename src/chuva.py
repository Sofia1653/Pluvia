"""Chuva em tempo real (Open-Meteo) e as variaveis de chuva que o modelo usa.

O modelo foi treinado com a chuva horaria da estacao INMET A301 (Recife). Para o dia de hoje nao ha A301 disponivel
(a serie so vai ate 2021 no dataset), entao usamos o Open-Meteo: medicao reanalisada do passado recente e previsao
das proximas horas. E OUTRA FONTE, com distribuicao um pouco diferente da do treino: e uma limitacao a declarar.

As variaveis seguem a view features_dia do schema.sql: dia local America/Recife (UTC-3), soma das 24 horas,
janelas de n dias que terminam no DIA ANTERIOR, e cada valor so existe se houver horas validas suficientes.
"""
from datetime import date, datetime, timedelta, timezone

import requests

from mare import UTC_RECIFE

# estacao INMET A301 (Recife): a referencia do treino
LATITUDE, LONGITUDE = -8.0594, -34.9592
URL_PREVISAO = "https://api.open-meteo.com/v1/forecast"        # ate 92 dias para tras e 16 para frente
URL_ARQUIVO = "https://archive-api.open-meteo.com/v1/archive"  # historico (para comparar com o treino)
CODIGO_ESTACAO = "OPENMETEO_RECIFE"

MIN_HORAS_DIA = 12                                   # igual a view: dia com menos de 12 horas validas nao conta
JANELAS_DIAS = {"chuva_d1_mm": 1, "chuva_ult3d_mm": 3, "chuva_ult7d_mm": 7, "chuva_ult15d_mm": 15,
                "chuva_ult30d_mm": 30}


class OpenMeteoIndisponivel(RuntimeError):
    """A API nao respondeu ou devolveu algo inesperado: a tarefa deve falhar e ser tentada de novo."""


def _parametros(**extra):
    return {"latitude": LATITUDE, "longitude": LONGITUDE, "hourly": "precipitation", "timezone": "UTC", **extra}


def _consultar(url, params, sessao, timeout):
    try:
        r = sessao.get(url, params=params, timeout=timeout)
    except requests.RequestException as erro:
        raise OpenMeteoIndisponivel(f"Open-Meteo fora do ar: {erro}") from erro
    if r.status_code != 200:
        raise OpenMeteoIndisponivel(f"Open-Meteo respondeu {r.status_code}: {r.text[:200]}")
    try:
        horas, mm = r.json()["hourly"]["time"], r.json()["hourly"]["precipitation"]
    except (KeyError, ValueError, TypeError) as erro:
        raise OpenMeteoIndisponivel(f"resposta inesperada do Open-Meteo: {r.text[:200]}") from erro
    return {datetime.strptime(t, "%Y-%m-%dT%H:%M").replace(tzinfo=timezone.utc): v
            for t, v in zip(horas, mm) if v is not None}


def buscar_chuva_horaria(dias_passados=31, dias_futuros=2, sessao=requests, timeout=30):
    """Chuva horaria (mm) recente e prevista: dict {instante_utc: mm}. 31 dias para tras cobrem a janela de 30 dias."""
    return _consultar(URL_PREVISAO, _parametros(past_days=dias_passados, forecast_days=dias_futuros), sessao, timeout)


def buscar_chuva_arquivo(inicio, fim, sessao=requests, timeout=60):
    """Chuva horaria historica entre duas datas (inclusive), para comparar o Open-Meteo com o INMET do treino."""
    return _consultar(URL_ARQUIVO, _parametros(start_date=inicio.isoformat(), end_date=fim.isoformat()), sessao, timeout)


def _horas_do_dia(dia):
    inicio = datetime(dia.year, dia.month, dia.day, tzinfo=UTC_RECIFE)
    return [(inicio + timedelta(hours=i)).astimezone(timezone.utc) for i in range(24)]


def features_chuva(horas, dia):
    """Variaveis de chuva do dia local `dia` a partir de `horas` ({instante_utc: mm}).

    Devolve chuva_dia_mm, chuva_max_1h_mm, chuva_d1_mm ... chuva_ult30d_mm (None quando faltam horas validas) e
    hora_pico_utc (hora cheia de maior chuva do dia, None se nao choveu): entrada de mare_na_hora_pico_chuva_m.
    """
    validas_dia = [(t, horas[t]) for t in _horas_do_dia(dia) if t in horas]
    f = {"chuva_dia_mm": None, "chuva_max_1h_mm": None, "hora_pico_utc": None}
    if len(validas_dia) >= MIN_HORAS_DIA:
        f["chuva_dia_mm"] = sum(v for _, v in validas_dia)
        f["chuva_max_1h_mm"] = max(v for _, v in validas_dia)
        com_chuva = [(t, v) for t, v in validas_dia if v > 0]
        if com_chuva:
            f["hora_pico_utc"] = max(com_chuva, key=lambda tv: tv[1])[0]
    for nome, n in JANELAS_DIAS.items():
        janela = [horas[t] for k in range(1, n + 1) for t in _horas_do_dia(dia - timedelta(days=k)) if t in horas]
        f[nome] = round(sum(janela), 1) if len(janela) >= MIN_HORAS_DIA * n else None
    return f
