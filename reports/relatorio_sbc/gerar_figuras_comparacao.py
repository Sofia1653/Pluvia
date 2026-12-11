"""Monta relatorio_figuras/comparacao_matrizes_confusao.png: a matriz de confusao (alerta nos 5% de maior risco) de cada
modelo, recortada dos paineis que o notebook 02 grava em relatorio_figuras/painel_<modelo>.png.

Uso (precisa de Pillow e matplotlib): python reports/relatorio_sbc/gerar_figuras_comparacao.py
"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from PIL import Image

FIG = Path(__file__).resolve().parents[2] / "relatorio_figuras"
MODELOS = [("logistica", "Regressão logística"), ("arvore", "Árvore de decisão"), ("floresta", "Floresta aleatória"),
           ("adaboost", "AdaBoost"), ("boosting", "Gradient boosting")]
RECORTE = (95, 112, 600, 535)   # quadrante da matriz nos paineis de 1416 x 1056 px (sem o titulo do quadrante)

fig, grade = plt.subplots(2, 3, figsize=(12, 7.2))
eixos = grade.ravel()
eixos[-1].axis("off")
for ax, (arquivo, nome) in zip(eixos, MODELOS):
    ax.imshow(Image.open(FIG / f"painel_{arquivo}.png").convert("RGB").crop(RECORTE))
    ax.set_title(nome, fontsize=12)
    ax.axis("off")
fig.tight_layout()
fig.savefig(FIG / "comparacao_matrizes_confusao.png", dpi=150, bbox_inches="tight")
print("gerado:", FIG / "comparacao_matrizes_confusao.png")


# Telas do painel web para a Secao 6: recortes dos prints que tests/frontend/e2e_navegador.py grava (passe a pasta
# como argumento: python reports/relatorio_sbc/gerar_figuras_comparacao.py PASTA_DOS_PRINTS).
TELAS = {"painel_web_ponto.png": ("01_ponto_monitorado.png", 880), "painel_web_status.png": ("01b_status_integrado.png", 600),
         "painel_web_risco.png": ("02_risco_por_bairro.png", 820)}
if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        for saida, (entrada, altura) in TELAS.items():
            img = Image.open(Path(sys.argv[1]) / entrada).convert("RGB")
            img.crop((0, 0, img.width, min(altura, img.height))).save(FIG / saida, optimize=True)
            print("gerado:", FIG / saida)
