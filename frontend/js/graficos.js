// Graficos em SVG, sem biblioteca: linha (com linhas de referencia e balao) e barras. Redesenham quando a largura muda.
import { h, limpar } from "./dom.js";
import { caminhoLinha, escalaLinear, formatarNumero, marcasDoEixo, pontoMaisProximo } from "./util.js";

const NS = "http://www.w3.org/2000/svg";
const redimensionamento = new WeakMap();

function svg(tag, atributos = {}, ...filhos) {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(atributos)) el.setAttribute(k, v);
  for (const f of filhos) if (f) el.append(f);
  return el;
}

function texto(conteudo, atributos) {
  const t = svg("text", atributos);
  t.textContent = conteudo;
  return t;
}

function acompanharLargura(container, redesenhar) {
  const guardado = redimensionamento.get(container);
  if (guardado) {
    guardado.redesenhar = redesenhar;
    return;
  }
  const estado = { redesenhar, largura: container.clientWidth };
  if (typeof ResizeObserver !== "undefined") {
    new ResizeObserver(() => {
      const largura = container.clientWidth;
      if (largura > 0 && Math.abs(largura - estado.largura) > 8) {
        estado.largura = largura;
        estado.redesenhar();
      }
    }).observe(container);
  }
  redimensionamento.set(container, estado);
}

function vazio(container, mensagem) {
  limpar(container).append(h("p", { class: "grafico-vazio" }, mensagem));
}

/**
 * opcoes: { series: [{nome, cor, pontos: [{x, y}], espessura, tracejado}], linhasRef: [{y, rotulo, cor}], yMin, yMax,
 *           formatoX, formatoY, rotuloY, altura, descricao, vazio }
 */
export function graficoLinha(container, opcoes) {
  desenharLinha(container, opcoes);
  acompanharLargura(container, () => desenharLinha(container, opcoes));
}

function desenharLinha(container, opcoes) {
  const { series, linhasRef = [], formatoX = String, formatoY = (v) => formatarNumero(v, 1), rotuloY = "", altura = 280 } = opcoes;
  const validos = series.flatMap((s) => s.pontos.filter((p) => p.y !== null && p.y !== undefined && !Number.isNaN(p.y)));
  if (!validos.length) return vazio(container, opcoes.vazio || "Sem dados no período.");

  const largura = Math.max(320, container.clientWidth || 640);
  const m = { t: 14, r: 64, b: 30, l: 50 };
  let x0 = Math.min(...validos.map((p) => p.x));
  let x1 = Math.max(...validos.map((p) => p.x));
  if (x0 === x1) { x0 -= 1; x1 += 1; }
  const yTopoDados = Math.max(...validos.map((p) => p.y), ...linhasRef.map((l) => l.y));
  const y0 = opcoes.yMin ?? 0;
  const y1 = opcoes.yMax ?? (yTopoDados > y0 ? yTopoDados * 1.08 : y0 + 1);
  const fx = escalaLinear(x0, x1, m.l, largura - m.r);
  const fy = escalaLinear(y0, y1, altura - m.b, m.t);

  const grade = svg("g", { class: "grafico-grade" });
  for (const v of marcasDoEixo(y0, y1, 5)) {
    grade.append(svg("line", { x1: m.l, x2: largura - m.r, y1: fy(v), y2: fy(v) }), texto(formatoY(v), { x: m.l - 6, y: fy(v) + 4, "text-anchor": "end" }));
  }
  const nx = Math.max(2, Math.min(6, Math.floor((largura - m.l - m.r) / 110)));
  for (let i = 0; i < nx; i++) {
    const v = x0 + ((x1 - x0) * i) / (nx - 1);
    grade.append(texto(formatoX(v), { x: fx(v), y: altura - 8, "text-anchor": i === 0 ? "start" : i === nx - 1 ? "end" : "middle" }));
  }
  if (rotuloY) grade.append(texto(rotuloY, { x: 4, y: m.t + 2, class: "grafico-eixo" }));

  const referencias = svg("g", { class: "grafico-ref" });
  for (const l of linhasRef) {
    if (l.y < y0 || l.y > y1) continue;
    referencias.append(svg("line", { x1: m.l, x2: largura - m.r, y1: fy(l.y), y2: fy(l.y), stroke: l.cor, "stroke-dasharray": "5 4" }),
      texto(l.rotulo, { x: largura - m.r + 4, y: fy(l.y) + 4, fill: l.cor }));
  }

  const linhas = svg("g");
  for (const s of series) {
    linhas.append(svg("path", { d: caminhoLinha(s.pontos, fx, fy), fill: "none", stroke: s.cor, "stroke-width": s.espessura || 2,
      "stroke-dasharray": s.tracejado ? "4 3" : "none", "stroke-linejoin": "round", "stroke-linecap": "round" }));
    const ultimo = [...s.pontos].reverse().find((p) => p.y !== null && p.y !== undefined);
    if (ultimo) linhas.append(svg("circle", { cx: fx(ultimo.x), cy: fy(ultimo.y), r: 3.5, fill: s.cor }));
  }

  const cursor = svg("line", { class: "grafico-cursor", y1: m.t, y2: altura - m.b, visibility: "hidden" });
  const marcadores = series.map((s) => svg("circle", { r: 4.5, fill: "#fff", stroke: s.cor, "stroke-width": 2, visibility: "hidden" }));
  const camada = svg("rect", { x: m.l, y: m.t, width: largura - m.l - m.r, height: altura - m.t - m.b, fill: "transparent" });
  const balao = h("div", { class: "balao", hidden: true });

  const quadro = svg("svg", { viewBox: `0 0 ${largura} ${altura}`, width: largura, height: altura, role: "img", "aria-label": opcoes.descricao || "Gráfico de linha" },
    grade, referencias, linhas, cursor, ...marcadores, camada);
  limpar(container).append(quadro, balao);
  if (series.length > 1 || linhasRef.length) {
    container.append(h("ul", { class: "legenda" }, series.map((s) => h("li", {}, h("i", { style: `background:${s.cor}` }), s.nome))));
  }
  container.classList.add("grafico");

  camada.addEventListener("mousemove", (ev) => {
    const caixa = quadro.getBoundingClientRect();
    const px = ((ev.clientX - caixa.left) / caixa.width) * largura;
    const xv = x0 + ((px - m.l) / (largura - m.l - m.r)) * (x1 - x0);
    const linhasBalao = [];
    let xRef = null;
    series.forEach((s, i) => {
      const p = pontoMaisProximo(s.pontos, xv);
      if (!p) return marcadores[i].setAttribute("visibility", "hidden");
      xRef = xRef ?? p.x;
      marcadores[i].setAttribute("cx", fx(p.x));
      marcadores[i].setAttribute("cy", fy(p.y));
      marcadores[i].setAttribute("visibility", "visible");
      linhasBalao.push(`${s.nome}: ${formatoY(p.y)}`);
    });
    if (xRef === null) return;
    cursor.setAttribute("x1", fx(xRef));
    cursor.setAttribute("x2", fx(xRef));
    cursor.setAttribute("visibility", "visible");
    balao.replaceChildren(h("strong", {}, formatoX(xRef)), ...linhasBalao.map((l) => h("div", {}, l)));
    balao.hidden = false;
    const esquerda = (fx(xRef) / largura) * caixa.width;
    balao.style.left = `${Math.min(esquerda + 12, caixa.width - 150)}px`;
    balao.style.top = "8px";
  });
  camada.addEventListener("mouseleave", () => {
    cursor.setAttribute("visibility", "hidden");
    marcadores.forEach((c) => c.setAttribute("visibility", "hidden"));
    balao.hidden = true;
  });
}

/** opcoes: { rotulos: [..], valores: [..], cor, formatoY, yMax, altura, descricao, vazio } */
export function graficoBarras(container, opcoes) {
  desenharBarras(container, opcoes);
  acompanharLargura(container, () => desenharBarras(container, opcoes));
}

function desenharBarras(container, opcoes) {
  const { rotulos, valores, cor = "#2f6fb0", formatoY = (v) => formatarNumero(v, 2), altura = 240 } = opcoes;
  if (!valores.length) return vazio(container, opcoes.vazio || "Sem dados.");
  const largura = Math.max(320, container.clientWidth || 640);
  const m = { t: 22, r: 12, b: 28, l: 50 };
  const y1 = opcoes.yMax ?? (Math.max(...valores, 0) * 1.15 || 1);
  const fy = escalaLinear(0, y1, altura - m.b, m.t);
  const faixa = (largura - m.l - m.r) / valores.length;
  const grade = svg("g", { class: "grafico-grade" });
  for (const v of marcasDoEixo(0, y1, 4)) grade.append(svg("line", { x1: m.l, x2: largura - m.r, y1: fy(v), y2: fy(v) }), texto(formatoY(v), { x: m.l - 6, y: fy(v) + 4, "text-anchor": "end" }));
  const barras = svg("g");
  valores.forEach((v, i) => {
    const x = m.l + faixa * i + faixa * 0.18;
    const w = faixa * 0.64;
    barras.append(svg("rect", { x, y: fy(v), width: w, height: Math.max(0, fy(0) - fy(v)), fill: cor, rx: 2 }, (() => { const t = svg("title"); t.textContent = `${rotulos[i]}: ${formatoY(v)}`; return t; })()),
      texto(formatoY(v), { x: x + w / 2, y: fy(v) - 5, "text-anchor": "middle", class: "grafico-valor" }),
      texto(rotulos[i], { x: x + w / 2, y: altura - 8, "text-anchor": "middle" }));
  });
  limpar(container).append(svg("svg", { viewBox: `0 0 ${largura} ${altura}`, width: largura, height: altura, role: "img", "aria-label": opcoes.descricao || "Gráfico de barras" }, grade, barras));
  container.classList.add("grafico");
}
