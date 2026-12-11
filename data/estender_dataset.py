"""Estende o bootstrap dataset (bairro x dia) de 2014-2021 para 2014-2024, com dados reais.

O que vem de onde em 2022-2024:
  rotulos (alagou, alagou_estrito, n_registros_*) .. Defesa Civil do Recife (F01), mesma regra de 2014-2021
  chuva ............................................ Open-Meteo Historical (F10/F18, modelo best_match no ponto da A301),
                                                     calibrada para a distribuicao da A301 por mapeamento de quantis
                                                     (a A301 nao tem dados de 2022 em diante; ver csv/fontes_de_dados.csv)
  mare ............................................. harmonica (src/mare.py), a mesma de 2014-2021
  historico, calendario, lua ....................... recalculados com as mesmas definicoes do dataset original
  caracteristicas do bairro e regional ............. copiadas das linhas do bairro em 2014-2021

As linhas de 2014-2021 nao mudam (o script confere). Antes de gerar 2022-2024, o script tambem confere que a leitura
dos CSVs da Defesa Civil reproduz exatamente os rotulos de 2014-2021 do dataset original.

Uso (precisa de pandas e numpy; baixa ~150 MB na primeira vez e guarda em --raw):
    python data/estender_dataset.py
Le:   csv/dataset_ml_bairro_dia_completo.csv
Gera: csv/dataset_ml_bairro_dia_2014_2024.csv
"""
import argparse
import csv
import datetime as dt
import io
import json
import re
import sys
import unicodedata
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "src"))
import mare  # noqa: E402

BASE = RAIZ / "csv" / "dataset_ml_bairro_dia_completo.csv"
SAIDA = RAIZ / "csv" / "dataset_ml_bairro_dia_2014_2024.csv"
ANOS_NOVOS = [2022, 2023, 2024]

# F01: mesmos recursos de baixar_dados.py
URL_DC = "https://dados.recife.pe.gov.br/dataset/ebda936c-f15a-4e0d-b8b6-5a9e270b0b67/resource/{}/download/atendimentos-{}.csv"
RECURSOS_DC = {2024: "7c7bb871-3906-4d82-8993-857c9e6f137b", 2023: "921d87c7-5ace-4856-9e3f-c31521259c36",
               2022: "10203dd4-9052-4a76-95eb-fd858aa053d4", 2021: "bf6f5af8-3556-425c-bfec-0eddccdeeb73",
               2020: "559ce500-deab-467d-862e-cf50332a9c26", 2019: "9bb859e1-19ae-4b95-9246-139b9273846f",
               2018: "a3a25520-de12-4f56-ae05-6dc1ec4c6207", 2017: "40e0558f-dc49-4ec7-b5e6-5a791703ae34",
               2016: "932fee1e-80fd-49f8-9ae3-6e8dd96e33a3", 2015: "9a5103f7-6bd0-4694-90d6-7e776b1e372d",
               2014: "b81bf4cc-ae19-4a43-94a7-f11b3e0b662b"}
# F18: mesmo ponto de src/chuva.py. best_match = ECMWF IFS 9 km desde 2017 (o que melhor acompanha a A301)
URL_CHUVA = ("https://archive-api.open-meteo.com/v1/archive?latitude=-8.0594&longitude=-34.9592"
             "&start_date=2014-01-01&end_date=2024-12-31&hourly=precipitation&timezone=America%2FRecife&models=best_match")
ANOS_CALIBRACAO = (2017, 2021)                       # anos em que A301 e o mesmo modelo do Open-Meteo coexistem

ESTATICAS = ["regional", "area_km2", "lat_centro", "lon_centro", "n_pontos_grade", "alt_media_m", "alt_mediana_m",
             "alt_min_m", "alt_max_m", "alt_desvio_m", "alt_p10_m", "pct_pontos_abaixo_5m", "pct_area_faixa_marginal",
             "dist_faixa_media_m", "dist_faixa_min_m", "local_casado"]
JANELAS = {"chuva_ult3d_mm": 3, "chuva_ult7d_mm": 7, "chuva_ult15d_mm": 15, "chuva_ult30d_mm": 30}
LUA_NOVA_REF = pd.Timestamp("2000-01-06 18:14")      # lua nova de referencia; mes sinodico abaixo
MES_SINODICO = 29.530588853


def baixar(url, destino):
    if destino.exists() and destino.stat().st_size > 1000:
        return destino
    destino.parent.mkdir(parents=True, exist_ok=True)
    print("baixando", destino.name)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=300) as r:
        destino.write_bytes(r.read())
    return destino


# ------------------------------------------------------------------ rotulos (F01)
def _norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", s)


def _so_ascii(s):
    """Grafia com as letras acentuadas perdidas, como aparece em alguns anos (ex.: 'Imveis')."""
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _data(*candidatos):
    for c in candidatos:
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
            try:
                return dt.datetime.strptime((c or "").strip()[:10], fmt).date()
            except ValueError:
                pass
    return None


def ler_defesa_civil(caminho):
    """Uma linha por atendimento: data, bairro (como escrito), Ocorrencia e Solicitacao.

    Todos os anos tem 16 campos. Em alguns anos (ou linhas) falta a Regional e o endereco quebra em dois campos;
    a linha comeca pelo Ano. O Bairro fica sempre no campo 7, e a Data_da_Acao (campo 10) cobre a Data vazia."""
    txt = Path(caminho).read_bytes().decode("utf-8", "replace")
    linhas = []
    for r in list(csv.reader(io.StringIO(txt), delimiter=";"))[1:]:
        if len(r) != 16:
            continue
        o = -1 if re.fullmatch(r"\d{4}", r[0].strip()) else 0
        linhas.append((_data(r[3 + o], r[10]), r[7], r[4 + o], r[5 + o]))
    df = pd.DataFrame(linhas, columns=["data", "bairro_raw", "ocorrencia", "solicitacao"]).dropna(subset=["data"])
    oc, sol = df["ocorrencia"].map(_norm), df["solicitacao"].map(_norm)
    df["amplo"] = (oc.str.contains("alag") | sol.str.contains("alag")).astype(int)
    df["estrito"] = (oc.str.contains("alagamento") | (oc.str.contains("alagad") & oc.str.contains("im"))).astype(int)
    return df


def rotulos_por_bairro_dia(raw, bairros):
    mapa = {}
    for b in bairros:
        mapa.setdefault(_norm(b), b)
        mapa.setdefault(_so_ascii(b), b)
    partes = [ler_defesa_civil(baixar(URL_DC.format(rid, ano), raw / f"dc_{ano}.csv"))
              for ano, rid in sorted(RECURSOS_DC.items())]
    at = pd.concat(partes)
    at = at[at["amplo"] == 1].copy()
    at["bairro"] = at["bairro_raw"].map(lambda b: mapa.get(_norm(b)) or mapa.get(_so_ascii(b)))
    fora = at["bairro"].isna().sum()
    if fora:
        print(f"aviso: {fora} registro(s) de alagamento sem bairro reconhecido (ficam de fora, como em 2014-2021)")
    at["data"] = pd.to_datetime(at["data"])
    return (at.dropna(subset=["bairro"]).groupby(["bairro", "data"])
            .agg(n_registros_alag=("amplo", "sum"), n_registros_alag_estrito=("estrito", "sum")).reset_index())


def conferir_rotulos(base, rot):
    r = rot[rot["data"].dt.year <= 2021]
    for col_reg, col_alvo in [("n_registros_alag", "alagou"), ("n_registros_alag_estrito", "alagou_estrito")]:
        meu = set(map(tuple, r.loc[r[col_reg] > 0, ["bairro", "data"]].values))
        orig = set(map(tuple, base.loc[base[col_alvo] == 1, ["bairro", "data"]].values))
        if meu != orig:
            sys.exit(f"ERRO: a leitura da Defesa Civil nao reproduz {col_alvo} de 2014-2021 "
                     f"({len(meu & orig)} iguais, {len(orig - meu)} faltando, {len(meu - orig)} sobrando)")
        print(f"ok: {col_alvo} de 2014-2021 reproduzido exatamente ({len(orig)} pares bairro-dia)")


# ------------------------------------------------------------------ chuva (F18 calibrada)
def _mapear_quantis(x_treino, y_treino, x):
    """Mapeamento empirico de quantis: o valor com probabilidade acumulada p no modelo vira o quantil p da A301."""
    xs = np.sort(np.asarray(x_treino))
    ys = np.sort(np.asarray(y_treino))
    p = (np.searchsorted(xs, x, side="left") + np.searchsorted(xs, x, side="right")) / (2 * len(xs))
    y = np.quantile(ys, np.clip(p, 0, 1))
    acima = x > xs[-1]                                # fora da faixa do treino: escala proporcional ao maximo
    y[acima] = x[acima] * ys[-1] / max(xs[-1], 1e-9)
    y[np.asarray(x) <= 0] = 0.0
    return y


def chuva_open_meteo(raw, a301):
    """Serie diaria (dia local) calibrada: chuva_dia_mm, chuva_max_1h_mm e a hora (UTC) do pico de chuva."""
    j = json.loads(baixar(URL_CHUVA, raw / "open_meteo_best_match_2014_2024.json").read_text())
    h = pd.Series(j["hourly"]["precipitation"], index=pd.to_datetime(j["hourly"]["time"]), dtype=float)
    d = h.resample("D").agg(["sum", "max"])
    d.columns = ["dia", "max1h"]
    d["hora_pico_utc"] = h.groupby(h.index.normalize()).idxmax() + pd.Timedelta(hours=3)   # Recife = UTC-3
    cal = d.join(a301, how="inner").dropna()
    cal = cal[(cal.index.year >= ANOS_CALIBRACAO[0]) & (cal.index.year <= ANOS_CALIBRACAO[1])]
    d["chuva_dia_mm"] = _mapear_quantis(cal["dia"], cal["chuva_dia_mm"], d["dia"].values).round(1)
    d["chuva_max_1h_mm"] = _mapear_quantis(cal["max1h"], cal["chuva_max_1h_mm"], d["max1h"].values).round(1)
    d["chuva_max_1h_mm"] = np.minimum(d["chuva_max_1h_mm"], d["chuva_dia_mm"])
    r = cal["dia"].corr(cal["chuva_dia_mm"])
    print(f"chuva: calibracao em {len(cal)} dias de {ANOS_CALIBRACAO[0]}-{ANOS_CALIBRACAO[1]}; "
          f"correlacao diaria Open-Meteo x A301 = {r:.2f}")
    return d


# ------------------------------------------------------------------ montagem
def linhas_novas(base, chuva):
    dias = pd.date_range(f"{ANOS_NOVOS[0]}-01-01", f"{ANOS_NOVOS[-1]}-12-31", freq="D")
    fixas = base.sort_values("data").groupby("bairro")[ESTATICAS].last()
    novo = pd.MultiIndex.from_product([fixas.index, dias], names=["bairro", "data"]).to_frame(index=False)
    novo = novo.join(fixas, on="bairro")
    c = chuva.loc[dias]
    novo["chuva_dia_mm"] = novo["data"].map(c["chuva_dia_mm"])
    novo["chuva_max_1h_mm"] = novo["data"].map(c["chuva_max_1h_mm"])
    novo["horas_validas_dia"] = 24

    # calendario e lua (mesmas formulas do original; fase_lunar e sizigia nao entram no modelo)
    doy = novo["data"].dt.dayofyear
    novo["mes"] = novo["data"].dt.month
    novo["dia_do_ano_sin"] = np.sin(2 * np.pi * doy / 365.25).round(4)
    novo["dia_do_ano_cos"] = np.cos(2 * np.pi * doy / 365.25).round(4)
    fase = (((novo["data"] - LUA_NOVA_REF).dt.total_seconds() / 86400 + 0.5) / MES_SINODICO) % 1
    novo["fase_lunar"] = fase.round(3)
    novo["sizigia"] = (np.minimum.reduce([fase, (fase - 0.5).abs(), 1 - fase]) * MES_SINODICO <= 2).astype(int)

    # mare: uma vez por dia (igual para todos os bairros)
    linhas = {}
    for dia in dias:
        pico = c.at[dia, "hora_pico_utc"].to_pydatetime().replace(tzinfo=dt.timezone.utc) \
            if c.at[dia, "chuva_dia_mm"] > 0 else None
        f = mare.features_mare_dia(dia.date(), pico)
        linhas[dia] = {k: (round(v, 3) if isinstance(v, float) else v) for k, v in f.items()}
    m = pd.DataFrame.from_dict(linhas, orient="index")
    for col in m.columns:
        novo[col] = novo["data"].map(m[col])
    return novo


def recalcular_derivadas(df, chuva_diaria):
    """Janelas de chuva (so nas linhas novas) e historico sobre o periodo inteiro, que continua o de 2014-2021.
    As definicoes conferem com o original: o script para se o historico de 2014-2021 mudar."""
    s = chuva_diaria.sort_index()
    ant = s.shift(1)
    jan = {"chuva_d1_mm": ant}
    jan.update({col: ant.rolling(n, min_periods=(n + 1) // 2).sum() for col, n in JANELAS.items()})
    novas = df["data"].dt.year >= ANOS_NOVOS[0]
    for col, serie in jan.items():
        df.loc[novas, col] = df.loc[novas, "data"].map(serie.round(1))

    df = df.sort_values(["bairro", "data"]).reset_index(drop=True)
    novas = df["data"].dt.year >= ANOS_NOVOS[0]
    for alvo, c365, cdias in [("alagou", "n_alag_bairro_365d", "dias_desde_ultimo_alag"),
                              ("alagou_estrito", "n_alag_estrito_bairro_365d", "dias_desde_ultimo_alag_estrito")]:
        g = df.groupby("bairro")[alvo]
        df[c365] = g.transform(lambda x: x.shift(1).rolling(365, min_periods=1).sum()).fillna(0).astype(int)
        ultimo = df["data"].where(df[alvo] == 1).groupby(df["bairro"]).transform(lambda x: x.shift(1).ffill())
        df[cdias] = (df["data"] - ultimo).dt.days
    por_dia = df.groupby("data")["alagou"].sum().shift(1).fillna(0).astype(int)
    df.loc[novas, "n_bairros_alag_dia_anterior"] = df.loc[novas, "data"].map(por_dia)
    return df


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--raw", type=Path, default=RAIZ / "raw" / "estender_dataset")
    ap.add_argument("--base", type=Path, default=BASE)
    ap.add_argument("--saida", type=Path, default=SAIDA)
    args = ap.parse_args()
    if not args.base.exists():
        sys.exit(f"{args.base} nao encontrado: coloque o bootstrap dataset em csv/ (ver README)")

    base = pd.read_csv(args.base, parse_dates=["data"])
    colunas = list(base.columns)
    rot = rotulos_por_bairro_dia(args.raw, base["bairro"].unique())
    conferir_rotulos(base, rot)

    a301 = base.groupby("data")[["chuva_dia_mm", "chuva_max_1h_mm"]].first()
    chuva = chuva_open_meteo(args.raw, a301)
    novo = linhas_novas(base, chuva)
    novo = novo.merge(rot, on=["bairro", "data"], how="left")
    for col in ["n_registros_alag", "n_registros_alag_estrito"]:
        novo[col] = novo[col].fillna(0).astype(int)
    novo["alagou"] = (novo["n_registros_alag"] > 0).astype(int)
    novo["alagou_estrito"] = (novo["n_registros_alag_estrito"] > 0).astype(int)

    serie = pd.concat([a301["chuva_dia_mm"], chuva.loc[chuva.index.year >= ANOS_NOVOS[0], "chuva_dia_mm"]])
    df = recalcular_derivadas(pd.concat([base, novo], ignore_index=True), serie)[colunas]

    antigo = df[df["data"].dt.year <= 2021].sort_values(["bairro", "data"]).reset_index(drop=True)
    orig = base.sort_values(["bairro", "data"]).reset_index(drop=True)
    for col in ["alagou", "alagou_estrito", "chuva_dia_mm", "n_alag_bairro_365d", "dias_desde_ultimo_alag",
                "n_alag_estrito_bairro_365d", "dias_desde_ultimo_alag_estrito"]:
        if not antigo[col].equals(orig[col]) and not np.allclose(antigo[col], orig[col], equal_nan=True):
            sys.exit(f"ERRO: a coluna {col} de 2014-2021 mudou ao estender o dataset")

    df.to_csv(args.saida, index=False, date_format="%Y-%m-%d")
    resumo = df.groupby(df["data"].dt.year)[["alagou", "alagou_estrito"]].sum()
    print(f"\n{args.saida.relative_to(RAIZ)}: {len(df):,} linhas, {df['bairro'].nunique()} bairros")
    print(resumo.T.to_string())


if __name__ == "__main__":
    main()
