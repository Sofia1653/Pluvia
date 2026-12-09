"""Cenarios de chuva para a demonstracao: nao vai chover na apresentacao, entao a DAG de inferencia aceita um cenario
que SOBRESCREVE a chuva dos ultimos dias antes de calcular as variaveis. O cenario fica gravado em previsoes.cenario,
nunca se confunde com a previsao real.

Os acumulados (chuva_d1_mm ... chuva_ult30d_mm) sao as variaveis do cenario B; a chuva do proprio dia (e o pico
horario) so entram no cenario A. Por isso o cenario mexe tanto em hoje quanto nos dias anteriores.
"""
from datetime import datetime, timedelta, timezone

from mare import UTC_RECIFE

def _com_fundo(topo, fundo_mm, ate=29):
    """`topo` (dias 0..n) mais `fundo_mm` por dia ate o dia `ate`: um periodo chuvoso, nao so uma tempestade isolada."""
    return {**topo, **{k: fundo_mm for k in range(len(topo), ate + 1)}}


# total de chuva (mm) por dia, a contar de hoje (0), e como ele se espalha pelas horas locais da tarde.
# chuva_forte e chuva_moderada sao tempestades isoladas num mes seco. chuva_extrema e coerente com os eventos mais fortes
# do treino (INMET A301, 2014-2021): ontem 100 mm (max 166), 3 dias 240 mm (max 263), 7 dias ~270 mm (max 321),
# 30 dias ~450 mm (max 585) e pico de 44 mm/h (max 45,6). Nao passa de nenhum maximo observado.
CENARIOS = {
    "real": None,
    "chuva_moderada": {0: 25.0, 1: 20.0, 2: 10.0},
    "chuva_forte": {0: 70.0, 1: 60.0, 2: 35.0, 3: 20.0},
    "chuva_extrema": _com_fundo({0: 110.0, 1: 100.0, 2: 80.0, 3: 50.0}, 8.0),
}
DISTRIBUICAO = {14: 0.2, 15: 0.4, 16: 0.3, 17: 0.1}      # hora local -> fracao do total do dia (pico as 15h)


def nomes():
    return list(CENARIOS)


def aplicar_cenario(horas, dia, nome):
    """Copia de `horas` ({instante_utc: mm}) com a chuva dos dias do cenario substituida. `real` devolve igual."""
    if nome not in CENARIOS:
        raise ValueError(f"cenario desconhecido: {nome} (validos: {', '.join(CENARIOS)})")
    novas = dict(horas)
    for atras, total in (CENARIOS[nome] or {}).items():
        d = dia - timedelta(days=atras)
        for hora_local in range(24):
            instante = datetime(d.year, d.month, d.day, hora_local, tzinfo=UTC_RECIFE).astimezone(timezone.utc)
            novas[instante] = round(total * DISTRIBUICAO.get(hora_local, 0.0), 2)
    return novas
