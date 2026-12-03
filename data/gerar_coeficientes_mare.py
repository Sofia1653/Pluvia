"""Recupera os coeficientes da mare harmonica de Recife (F17) a partir da serie horaria ja calculada.

A serie processed/mare_prevista_horaria_recife_2014_2024.csv foi gerada por scripts/mare_harmonica.py: soma de 32
constituintes (velocidades angulares abaixo) com amplitudes ajustadas aos dados da UHSLC 712 (1955-1968), media zero.
Como a serie e exatamente essa soma (arredondada a 1 mm), um ajuste de minimos quadrados nas mesmas 32 frequencias
devolve os mesmos 65 coeficientes. Com eles a mare pode ser calculada para QUALQUER data (src/mare.py), inclusive
hoje, sem o arquivo bruto da UHSLC nem rede.

Uso (precisa de numpy):
    python data/gerar_coeficientes_mare.py CAMINHO/mare_prevista_horaria_recife_2014_2024.csv
Gera data/mare_recife_coeficientes.json.
"""
import csv
import datetime as dt
import json
import sys
from pathlib import Path

import numpy as np

# velocidades angulares (graus/hora), identicas as de scripts/mare_harmonica.py
VELOCIDADES = {"Sa": 0.0410686, "Ssa": 0.0821373, "Mm": 0.5443747, "Mf": 1.0980331, "2Q1": 12.8542862,
               "Q1": 13.3986609, "O1": 13.9430356, "M1": 14.4966939, "P1": 14.9589314, "S1": 15.0,
               "K1": 15.0410686, "J1": 15.5854433, "OO1": 16.1391017, "2N2": 27.8953548, "MU2": 27.9682084,
               "N2": 28.4397295, "NU2": 28.5125831, "M2": 28.9841042, "L2": 29.5284789, "T2": 29.9589333,
               "S2": 30.0, "K2": 30.0821373, "M3": 43.4761563, "MK3": 44.0251729, "MN4": 57.4238337,
               "M4": 57.9682084, "MS4": 58.9841042, "S4": 60.0, "2MN6": 86.4079380, "M6": 86.9523127,
               "2MS6": 87.9682084, "M8": 115.9364166}
EPOCA = dt.datetime(1955, 1, 1)                       # as fases sao relativas a esta data (UTC)
SAIDA = Path(__file__).resolve().parent / "mare_recife_coeficientes.json"


def ler(caminho):
    horas, valores = [], []
    with open(caminho, newline="") as f:
        for linha in list(csv.reader(f))[1:]:
            t = dt.datetime.strptime(linha[0], "%Y-%m-%dT%H:%M:%SZ")
            horas.append((t - EPOCA).total_seconds() / 3600)
            valores.append(float(linha[1]))
    return np.array(horas), np.array(valores), horas


def matriz(horas):
    ang = np.radians(np.array(list(VELOCIDADES.values())))[None, :] * horas[:, None]
    X = np.empty((len(horas), 2 * ang.shape[1]))
    X[:, 0::2], X[:, 1::2] = np.cos(ang), np.sin(ang)   # sem termo constante: a media da serie e zero
    return X


def ajustar(horas, valores):
    return np.linalg.lstsq(matriz(horas), valores, rcond=None)[0]


def main(caminho):
    h, v, _ = ler(caminho)
    # 1) extrapolacao: ajusta em 2014-2021 e preve 2022-2024 (que o ajuste nunca viu)
    corte = (dt.datetime(2022, 1, 1) - EPOCA).total_seconds() / 3600
    b_treino = ajustar(h[h < corte], v[h < corte])
    erro = v[h >= corte] - matriz(h[h >= corte]) @ b_treino
    print(f"extrapolacao 2022-2024 (ajuste so ate 2021): erro max = {np.abs(erro).max():.4f} m | RMSE = {np.sqrt((erro**2).mean()):.5f} m")
    # 2) ajuste final com toda a serie
    beta = ajustar(h, v)
    erro = v - matriz(h) @ beta
    print(f"ajuste final (toda a serie, {len(v)} horas): erro max = {np.abs(erro).max():.4f} m (arredondamento da serie = 0,0005)")
    saida = {
        "descricao": "Mare astronomica de Recife por analise harmonica (F17): anomalia em metros, media zero.",
        "origem": "Coeficientes recuperados por minimos quadrados da serie horaria 2014-2024 gerada por "
                  "scripts/mare_harmonica.py (UHSLC 712, 1955-1968). Gerado por data/gerar_coeficientes_mare.py.",
        "epoca_utc": EPOCA.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "limitacao": "Mare astronomica apenas: nao inclui mare meteorologica nem ressaca (RMSE 0,11 m na validacao original).",
        "constituintes": [{"nome": n, "graus_por_hora": g, "cos": float(beta[2 * i]), "sin": float(beta[2 * i + 1])}
                          for i, (n, g) in enumerate(VELOCIDADES.items())],
    }
    SAIDA.write_text(json.dumps(saida, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print("gerado:", SAIDA)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(sys.argv[1])
