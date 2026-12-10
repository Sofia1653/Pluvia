"""Teste de ponta a ponta do front-end num navegador de verdade (Chromium, via Playwright), contra a API em execucao.

Abre a pagina, percorre as quatro abas, mexe na configuracao, e falha se houver erro de JavaScript, requisicao quebrada ou area
sem conteudo. Fotografa cada tela em /saida. Nao faz parte da suite automatica (precisa do Compose no ar e de um navegador):

  docker run --rm -i --network pluvia_default -e URL=http://api:8000/ -v "$PWD/reports/prints_frontend":/saida \\
      pluvia-browser python - < tests/frontend/e2e_navegador.py
(a imagem pluvia-browser e um Chromium descartavel; veja docs/pipeline.md)
"""
import os
import sys

from playwright.sync_api import sync_playwright

URL = os.environ.get("URL", "http://localhost:8000/")
SAIDA = os.environ.get("SAIDA", "/saida")
problemas, verificacoes = [], []


def ok(nome, condicao, detalhe=""):
    verificacoes.append((nome, bool(condicao), detalhe))
    print(("  OK   " if condicao else "  FALHOU ") + nome + (f"  [{detalhe}]" if detalhe and not condicao else ""))


with sync_playwright() as p:
    nav = p.chromium.launch(args=["--no-sandbox"])
    pg = nav.new_page(viewport={"width": 1440, "height": 1000})
    pg.on("pageerror", lambda e: problemas.append(f"excecao JS: {e}"))
    pg.on("console", lambda m: problemas.append(f"console.{m.type}: {m.text}") if m.type == "error" and "openstreetmap" not in m.text and "tile" not in m.text.lower() else None)
    pg.on("response", lambda r: problemas.append(f"HTTP {r.status}: {r.url}") if r.status >= 400 and "openstreetmap" not in r.url else None)
    pg.on("requestfailed", lambda r: problemas.append(f"requisicao falhou: {r.url} {r.failure}") if "openstreetmap" not in r.url else None)

    pg.goto(URL, wait_until="domcontentloaded", timeout=60000)
    print("== aba 1: ponto monitorado")
    pg.wait_for_selector("#kpis-ponto .cartao", timeout=30000)
    pg.wait_for_selector("#grafico-nivel svg, #grafico-nivel .grafico-vazio", timeout=30000)
    pg.wait_for_timeout(1500)
    ok("titulo da pagina", "PLUVIA" in pg.title())
    cartoes = pg.locator("#kpis-ponto .cartao").count()
    ok("cartoes de indicadores", cartoes == 6, f"{cartoes}")
    ok("seletor de sensor preenchido", pg.locator("#sel-sensor option").count() >= 1)
    pg.screenshot(path=f"{SAIDA}/01_ponto_monitorado.png", full_page=True)

    print("== aba: status integrado")
    pg.click("#tab-status")
    pg.wait_for_selector("#aba-status:not([hidden]) #relacao table", timeout=20000)
    ok("tabela sensor x imagem x modelo", pg.locator("#relacao table tbody tr").count() == 4)
    ok("cartoes das fontes", pg.locator("#kpis-fontes .cartao").count() == 4)
    pg.screenshot(path=f"{SAIDA}/01b_status_integrado.png", full_page=True)

    print("== aba: localizacao e fotos")
    pg.click("#tab-local")
    pg.wait_for_selector("#aba-local:not([hidden]) #mapa-ponto", timeout=20000)
    pg.wait_for_timeout(2000)
    ok("mapa do ponto desenhado", pg.locator("#mapa-ponto.leaflet-container").count() == 1 and pg.locator("#mapa-ponto").bounding_box()["width"] > 200)
    ok("tira de fotos", pg.locator("#tira-fotos figure, #tira-fotos .nota").count() >= 1)
    pg.screenshot(path=f"{SAIDA}/01c_localizacao_fotos.png", full_page=True)
    pg.click("#tab-ponto")
    pg.wait_for_selector("#aba-ponto:not([hidden])")

    print("== configuracao do ponto")
    pg.click("#btn-config")
    ok("dialogo de configuracao abre", pg.locator("#dlg-config[open]").count() == 1)
    pg.fill("#cfg-atencao", "70"); pg.fill("#cfg-alerta", "50"); pg.fill("#cfg-critico", "90")
    pg.click("#cfg-salvar")
    pg.wait_for_timeout(300)
    ok("limites fora de ordem sao recusados com mensagem", pg.locator("#cfg-erro:visible").count() == 1 and pg.locator("#dlg-config[open]").count() == 1)
    pg.fill("#cfg-atencao", "30"); pg.fill("#cfg-alerta", "60"); pg.fill("#cfg-critico", "90")
    with pg.expect_response(lambda r: "/painel/sensores/" in r.url and "alerta_pct=60" in r.url and r.request.method == "GET", timeout=20000) as resp:
        pg.click("#cfg-salvar")
    ok("limites novos vao para a API", resp.value.status == 200 and "critico_pct=90" in resp.value.url)
    ok("configuracao fica guardada no navegador", pg.evaluate("JSON.parse(localStorage.getItem('pluvia.config.v1')).alerta") == 60)
    pg.click("#btn-config"); pg.click("#cfg-padrao"); pg.click("#cfg-salvar"); pg.wait_for_timeout(500)

    print("== aba 2: risco por bairro")
    pg.click("#tab-risco")
    pg.wait_for_selector("#aba-risco:not([hidden])", timeout=10000)
    pg.wait_for_timeout(2500)
    sem_previsao = pg.locator("#aba-risco .aviso-info").count() > 0
    if not sem_previsao:
        pg.wait_for_selector("#tabela-risco table", timeout=30000)
        ok("tabela de bairros", pg.locator("#tabela-risco tbody tr").count() >= 10, str(pg.locator("#tabela-risco tbody tr").count()))
        ok("mapa com circulos", pg.locator("#mapa-risco path.leaflet-interactive").count() >= 10, str(pg.locator("#mapa-risco path.leaflet-interactive").count()))
        pg.fill("#busca-bairro", "afog")
        ok("busca filtra a tabela", pg.locator("#tabela-risco tbody tr").count() == 1)
        pg.fill("#busca-bairro", "")
        ok("grafico de historico", pg.locator("#grafico-historico svg, #grafico-historico .grafico-vazio").count() == 1)
    else:
        print("  (sem previsao para a data: area mostra o aviso)")
    pg.wait_for_selector("#validacao-corpo > *", timeout=20000)
    ok("validacao cruzada renderizada", pg.locator("#validacao-corpo .cartao, #validacao-corpo .aviso").count() >= 1)
    pg.screenshot(path=f"{SAIDA}/02_risco_por_bairro.png", full_page=True)

    print("== aba 3: modelo")
    pg.click("#tab-modelo")
    pg.wait_for_selector("#modelo-corpo .cartao", timeout=30000)
    pg.wait_for_timeout(3500)
    ok("metricas do modelo", pg.locator("#modelo-corpo .cartao").count() >= 7)
    carregadas = pg.evaluate("Array.from(document.querySelectorAll('#modelo-corpo img.figura')).filter(i => i.complete && i.naturalWidth > 0).length")
    ok("figuras do MLflow carregaram", carregadas == 2, str(carregadas))
    pg.select_option("#sel-cenario-modelo", "A")
    pg.wait_for_selector("#modelo-corpo h2:has-text('Eventos por nível')", timeout=30000)
    ok("cenario A mostra a tabela de eventos por nivel", pg.locator("#modelo-corpo table").count() >= 2)
    pg.select_option("#sel-cenario-modelo", "B")
    pg.wait_for_timeout(2500)
    pg.wait_for_selector("#modelo-corpo .aviso", timeout=20000)
    ok("cenario B avisa que nao ha tabela por nivel", "cenario A" in pg.inner_text("#modelo-corpo"))
    pg.screenshot(path=f"{SAIDA}/03_modelo.png", full_page=True)

    print("== aba 4: sistema")
    pg.click("#tab-sistema")
    pg.wait_for_selector("#servicos .servico", timeout=40000)
    ok("seis servicos monitorados", pg.locator("#servicos .servico").count() == 6)
    ok("tabela de DAGs", pg.locator("#sistema-corpo table tbody tr").count() >= 3)
    pg.screenshot(path=f"{SAIDA}/04_sistema.png", full_page=True)

    print("== comportamento geral")
    pg.click("#btn-pausar")
    ok("pausar atualizacao muda o botao", pg.inner_text("#btn-pausar") == "Retomar atualização")
    pg.click("#btn-pausar")
    pg.goto(URL + "?t=1#modelo", wait_until="domcontentloaded")
    pg.wait_for_selector("#aba-modelo:not([hidden])", timeout=10000)
    ok("endereco com # abre a aba certa", True)
    nav.close()

print()
print("problemas de console/rede:", len(problemas))
for x in problemas[:15]:
    print("   -", x[:200])
falhas = [v for v in verificacoes if not v[1]]
print(f"{len(verificacoes) - len(falhas)}/{len(verificacoes)} verificacoes ok")
sys.exit(1 if falhas or problemas else 0)
