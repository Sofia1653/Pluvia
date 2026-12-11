"""Gera docs/arquitetura_integrada.png e .svg: o pipeline completo do PLUVIA (campo, coleta, dados, Airflow, ML e dashboard).

O diagrama da arquitetura so do fluxo embarcado (docs/arquitetura_pluvia.png) continua como estava, porque o relatorio de embarcados
o usa. Este mostra tambem Airflow, MLflow, API, a validacao cruzada e os avisos.

Uso (precisa de matplotlib):  python docs/gerar_arquitetura_integrada.py
"""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

SAIDA = Path(__file__).resolve().parent
COR = {"campo": "#e3f2fd", "coleta": "#e8eaf6", "dados": "#fff8e1", "airflow": "#e8f5e9", "ml": "#f3e5f5", "ui": "#fce4ec", "externo": "#f5f5f5"}
BORDA = "#37474f"

fig, ax = plt.subplots(figsize=(17, 12.4))
ax.set_xlim(0, 122)
ax.set_ylim(-9, 103)
ax.axis("off")


def faixa(y0, y1, rotulo):
    ax.add_patch(FancyBboxPatch((1.2, y0), 119.6, y1 - y0, boxstyle="round,pad=0,rounding_size=1.2", fc="none", ec="#90a4ae", lw=1.1, ls=(0, (5, 3))))
    ax.text(2.4, y1 - 1.1, rotulo, fontsize=10.5, color="#546e7a", fontweight="bold", va="top")


def caixa(x0, x1, y0, y1, titulo, linhas=(), cor="coleta", tracejada=False, tam_titulo=11.5, tam=9):
    ax.add_patch(FancyBboxPatch((x0, y0), x1 - x0, y1 - y0, boxstyle="round,pad=0,rounding_size=0.9", fc=COR[cor], ec=BORDA, lw=1.5, ls=(0, (4, 2)) if tracejada else "-"))
    topo = y1 - 2.0
    ax.text((x0 + x1) / 2, topo, titulo, fontsize=tam_titulo, fontweight="bold", ha="center", va="center", color="#111")
    for i, linha in enumerate(linhas):
        ax.text((x0 + x1) / 2, topo - 2.6 - i * 2.25, linha, fontsize=tam, ha="center", va="center", color="#333")


def seta(p0, p1, rotulo=None, dupla=False, tracejada=False, rot_xy=None, curva=0.0, cor="#263238"):
    ax.add_patch(FancyArrowPatch(p0, p1, arrowstyle="<|-|>" if dupla else "-|>", mutation_scale=15, lw=1.5, color=cor,
                                 ls=(0, (4, 2)) if tracejada else "-", connectionstyle=f"arc3,rad={curva}", shrinkA=0, shrinkB=0))
    if rotulo:
        x, y = rot_xy or ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)
        ax.text(x, y, rotulo, fontsize=8.8, ha="center", va="center", color="#263238",
                bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="none", alpha=0.92))


ax.text(61, 101, "PLUVIA — arquitetura integrada: sensor, dados, Airflow, modelo de risco e dashboard", fontsize=15, fontweight="bold", ha="center", va="center")

# ---------------------------------------------------------------- 1. campo
faixa(84.5, 99, "Ponto de medição")
caixa(8, 33, 85, 95.3, "HC-SR04", ["distância até a água", "TRIG 14 · ECHO 15"], "campo")
caixa(40, 82, 85, 95.3, "ESP32-CAM", ["firmware PlatformIO · 4 tarefas FreeRTOS", "(ultrassom, rede, câmera e LED)", "leitura a cada 2 s · foto JPEG a cada 10 s"], "campo", tam=8.8)
caixa(89, 114, 85, 95.3, "OV2640", ["câmera da ESP32-CAM", "JPEG 320×240"], "campo")
seta((33, 90), (40, 90))
seta((89, 90), (82, 90))

# ---------------------------------------------------------------- 2. coleta
faixa(67, 82.5, "Coleta (Docker Compose)")
caixa(8, 38, 68.5, 79, "Mosquitto", ["broker MQTT · porta 1883", "pluvia/+/leituras · pluvia/+/camera"], "coleta")
caixa(46, 82, 68.5, 79, "Coletor (embarcado/coletor.py)", ["valida o payload, grava leitura e foto,", "liga o sensor ao bairro e calcula o nível da água"], "coleta")
caixa(90, 114, 68.5, 79, "Alerta por e-mail", ["nível Alerta/Crítico e normalização", "SMTP (Gmail) · alerta_email.py"], "coleta")
seta((52, 85), (28, 79), "Wi-Fi · MQTT", rot_xy=(38, 82.0))
seta((38, 73.5), (46, 73.5))
seta((82, 73.5), (90, 73.5))

# ---------------------------------------------------------------- 3. dados
faixa(47.5, 65, "Dados")
caixa(8, 33, 49, 60, "Fotos JPEG", ["volume data/imagens/", "uma pasta por sensor"], "dados")
caixa(39, 91, 49, 60, "PostgreSQL", ["leituras_sensor · fotos_sensor (com a classe da foto) · sensores · sensor_dia · previsoes",
                                     "observacoes_chuva · mare_prevista · dados_campo_dia · dataset_historico (227 mil linhas)"], "dados", tam=8.6)
caixa(97, 118, 49, 60, "Open-Meteo", ["chuva horária", "(fonte externa)"], "externo", tracejada=True)
seta((60, 68.5), (60, 60), "grava")
seta((46, 69.5), (26, 60), "fotos", rot_xy=(32.5, 65.4))

# ---------------------------------------------------------------- 4. Airflow
faixa(28, 45.5, "Airflow — DAGs (aviso por e-mail se alguma falhar de vez)")
caixa(8, 33, 29.5, 40.5, "pluvia_ingestao", ["a cada 15 min: classifica as", "fotos novas e agrega o sensor"], "airflow", tam=8.5)
caixa(37, 62, 29.5, 40.5, "pluvia_preparacao", ["de hora em hora: dados de campo", "e validação cruzada (3 marcas)"], "airflow", tam=8.5)
caixa(66, 91, 29.5, 40.5, "pluvia_inferencia", ["de hora em hora: variáveis de hoje,", "previsão por bairro, cenários"], "airflow", tam=8.5)
caixa(95, 118, 29.5, 40.5, "pluvia_clima", ["de hora em hora: chuva", "e maré harmônica"], "airflow", tam=8.5)
seta((49.5, 49), (49.5, 40.5), dupla=True)
seta((78.5, 49), (78.5, 40.5), dupla=True)
ax.text(64, 44.7, "lê e grava", fontsize=8.8, ha="center", va="center", color="#263238", bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="none", alpha=0.92))
seta((20.5, 49), (20.5, 40.5))
seta((107, 49), (107, 40.5), "chuva", rot_xy=(107, 44.7))

# ---------------------------------------------------------------- 5. ML e servico
faixa(9, 26, "Modelo de risco e serviço")
caixa(8, 33, 10.5, 21.5, "Notebooks 01 e 02", ["EDA, validação por ano,", "Optuna · semente fixa"], "ml", tam=8.7)
caixa(40, 68, 10.5, 21.5, "MLflow", ["experimentos e registro:", "risco_alagamento (A) e cenario_B,", "alias campeao"], "ml", tam=8.7)
caixa(76, 118, 10.5, 21.5, "API (FastAPI · porta 8000)", ["POST /risco: modelo + sensor + foto = nível final · POST /previsao/lote",
                                                            "POST /imagem (CLIP) · GET /metricas · /metricas/painel · /leituras · /saude"], "ml", tam=8.5)
seta((33, 16), (40, 16), "registra", rot_xy=(36.5, 18.8))
seta((76, 16), (68, 16), "carrega\no modelo", rot_xy=(72, 19.6))
seta((78, 29.5), (88, 21.5), "/previsao/lote", rot_xy=(86.5, 25.6))
seta((18, 29.5), (18, 27.2), None)
ax.plot([18, 18, 100, 100], [27.2, 26.6, 26.6, 22.6], color="#263238", lw=1.5)
ax.add_patch(FancyArrowPatch((100, 24.0), (100, 21.5), arrowstyle="-|>", mutation_scale=15, lw=1.5, color="#263238"))
ax.text(55, 26.6, "/imagem (a ingestão classifica as fotos pela API)", fontsize=8.8, ha="center", va="center", color="#263238",
        bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="none", alpha=0.92))

# ---------------------------------------------------------------- 6. dashboard
faixa(-8, 7.5, "Apresentação")
caixa(8, 114, -6.5, 5, "Painel web (HTML/CSS/JS servido pela API · porta 8000 · atualiza a cada 5 s)",
      ["Ponto monitorado (sensor, foto, status integrado) · Risco por bairro (mapa, histórico, validação cruzada) · Modelo (métricas, matriz de confusão)",
       "Sistema (semáforo de banco, broker, coletor, API, MLflow e Airflow; última mensagem; última execução de cada DAG)"], "ui", tam=8.7)
for x in (21, 54, 97):
    seta((x, 5), (x, 9), cor="#78909c", tracejada=True)
ax.text(120.3, 6.1, "lê banco, API, MLflow e Airflow", fontsize=8.5, ha="right", va="center", color="#546e7a", style="italic")

fig.savefig(SAIDA / "arquitetura_integrada.png", dpi=150, bbox_inches="tight", facecolor="white")
fig.savefig(SAIDA / "arquitetura_integrada.svg", bbox_inches="tight", facecolor="white")
print("gerado: docs/arquitetura_integrada.png e docs/arquitetura_integrada.svg")
