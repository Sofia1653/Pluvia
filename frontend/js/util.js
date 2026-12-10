// Funcoes puras do front-end: formatacao, escalas e montagem de consultas. Nada aqui toca na pagina,
// para poder ser testado no Node (tests/frontend/util.test.js).

export const NIVEIS = {
  0: { nome: "Normal", icone: "🟢", cor: "#2e9e5b" },
  1: { nome: "Atenção", icone: "🟡", cor: "#d9a400" },
  2: { nome: "Alerta", icone: "🟠", cor: "#e8731a" },
  3: { nome: "Crítico", icone: "🔴", cor: "#d32f2f" },
};

export function nomeNivel(nivel) {
  return nivel === null || nivel === undefined ? "—" : NIVEIS[nivel].nome;
}

export function rotuloNivel(nivel) {
  return nivel === null || nivel === undefined ? "—" : `${NIVEIS[nivel].icone} ${NIVEIS[nivel].nome}`;
}

/** "42 s", "3 min 5 s", "2 h 10 min", "1 d 4 h": o mesmo texto do painel antigo. */
export function formatarDuracao(segundos) {
  const s = Math.max(0, Math.floor(segundos));
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min ${s % 60} s`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`;
  return `${Math.floor(s / 86400)} d ${Math.floor((s % 86400) / 3600)} h`;
}

export function formatarNumero(valor, casas = 1) {
  if (valor === null || valor === undefined || Number.isNaN(valor)) return "—";
  return Number(valor).toLocaleString("pt-BR", { minimumFractionDigits: casas, maximumFractionDigits: casas });
}

/** Fracao (0 a 1) como percentual: 0.0123 -> "1,23%". */
export function formatarPercentual(fracao, casas = 2) {
  if (fracao === null || fracao === undefined || Number.isNaN(fracao)) return "—";
  return `${formatarNumero(fracao * 100, casas)}%`;
}

export function escapeHtml(texto) {
  return String(texto ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

/** Querystring sem os valores vazios: {a: 1, b: null, c: ""} -> "a=1". */
export function paraQuery(parametros) {
  const q = new URLSearchParams();
  for (const [chave, valor] of Object.entries(parametros || {})) {
    if (valor !== null && valor !== undefined && valor !== "") q.set(chave, String(valor));
  }
  const texto = q.toString();
  return texto ? `?${texto}` : "";
}

/** Os tres limites precisam estar em ordem estritamente crescente, entre 0 e 100. */
export function limitesValidos(atencao, alerta, critico) {
  return [atencao, alerta, critico].every((v) => Number.isFinite(v) && v >= 0 && v <= 100) && atencao < alerta && alerta < critico;
}

/** Data de hoje (AAAA-MM-DD) em America/Recife, independente do fuso do navegador. */
export function hojeEmRecife(agora = new Date()) {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "America/Recife" }).format(agora);
}

export function somarDias(dataIso, dias) {
  const d = new Date(`${dataIso}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + dias);
  return d.toISOString().slice(0, 10);
}

/** AAAA-MM-DD -> DD/MM. */
export function diaMes(dataIso) {
  const [, m, d] = String(dataIso).slice(0, 10).split("-");
  return `${d}/${m}`;
}

/** Instante ISO (UTC) -> "DD/MM HH:MM:SS" no horario de Recife. */
export function horarioRecife(iso) {
  if (!iso) return "—";
  const partes = new Intl.DateTimeFormat("pt-BR", { timeZone: "America/Recife", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }).formatToParts(new Date(iso));
  const p = Object.fromEntries(partes.map((x) => [x.type, x.value]));
  return `${p.day}/${p.month} ${p.hour}:${p.minute}:${p.second}`;
}

/** Marcas "bonitas" para um eixo: [0, 10, 20, 30] em vez de [0, 7.3, 14.6...]. */
export function marcasDoEixo(minimo, maximo, alvo = 5) {
  if (!(maximo > minimo)) return [minimo];
  const bruto = (maximo - minimo) / Math.max(1, alvo);
  const potencia = 10 ** Math.floor(Math.log10(bruto));
  const passo = [1, 2, 2.5, 5, 10].map((f) => f * potencia).find((p) => p >= bruto) ?? 10 * potencia;
  const casas = Math.max(0, -Math.floor(Math.log10(passo)) + 1);       // precisao do passo: evita 0.6000000000000001
  const marcas = [];
  for (let k = Math.ceil(minimo / passo - 1e-9); k <= Math.floor(maximo / passo + 1e-9); k++) marcas.push(Number((k * passo).toFixed(casas)));
  return marcas;
}

export function escalaLinear(d0, d1, r0, r1) {
  const f = d1 === d0 ? 0 : (r1 - r0) / (d1 - d0);
  return (v) => r0 + (v - d0) * f;
}

/** Caminho SVG de uma linha; pontos sem valor (y nulo) interrompem a linha em vez de ligar pontos distantes. */
export function caminhoLinha(pontos, fx, fy) {
  let caminho = "";
  let anterior = false;
  for (const p of pontos) {
    if (p.y === null || p.y === undefined || Number.isNaN(p.y)) {
      anterior = false;
      continue;
    }
    caminho += `${anterior ? "L" : "M"}${fx(p.x).toFixed(1)} ${fy(p.y).toFixed(1)} `;
    anterior = true;
  }
  return caminho.trim();
}

/** Ponto mais proximo (em x) de uma posicao, para o balao do grafico. */
export function pontoMaisProximo(pontos, x) {
  let melhor = null;
  for (const p of pontos) {
    if (p.y === null || p.y === undefined) continue;
    if (melhor === null || Math.abs(p.x - x) < Math.abs(melhor.x - x)) melhor = p;
  }
  return melhor;
}

/** Contagem de bairros por nivel -> [{nivel, quantidade}] sempre com os 4 niveis. */
export function contagemPorNivel(contagem) {
  return [0, 1, 2, 3].map((nivel) => ({ nivel, quantidade: Number(contagem?.[String(nivel)] ?? 0) }));
}

/** Raio (px) do circulo de um bairro no mapa: quanto mais grave, maior. */
export function raioDoNivel(nivel) {
  return [5, 7, 10, 14][nivel] ?? 5;
}
