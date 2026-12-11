// Ponto de entrada: abas, atualizacao automatica, configuracao do ponto e tratamento de erro comum a todas as areas.
import { ErroApi } from "./api.js";
import { PADRAO, lerConfig, salvarConfig } from "./config.js";
import { aviso, limpar } from "./dom.js";
import { criarModelo } from "./modelo.js";
import { criarPonto } from "./ponto.js";
import { criarRisco } from "./risco.js";
import { criarSistema } from "./sistema.js";
import { criarValidacao } from "./validacao.js";
import { limitesValidos } from "./util.js";

const $ = (id) => document.getElementById(id);

// Estado compartilhado entre as abas: o cenario escolhido na aba de risco vale para o ponto, e o bairro do ponto abre o historico.
const ctx = {
  estado: { execucao: null, bairroPonto: null },
  config: lerConfig,
  /** Mostra a falha dentro da propria area, sem derrubar o resto. A tela anterior continua visivel. */
  erro(alvo, erro) {
    limpar(alvo).append(aviso(erro instanceof ErroApi && erro.rede ? "erro" : "atencao", erro?.message || "Algo deu errado ao atualizar."));
    marcarAtualizacao(false);
  },
};

const INTERVALOS_MS = { ponto: 5000, status: 5000, local: 15000, risco: 15000, modelo: 60000, sistema: 10000 };
const ponto = criarPonto({ ponto: $("aba-ponto"), status: $("aba-status"), local: $("aba-local") }, ctx);
const paineis = {
  ponto,
  status: { atualizar: () => ponto.atualizar() },
  local: { atualizar: () => ponto.atualizar(), aoMostrar: () => ponto.aoMostrar() },
  risco: criarRisco($("aba-risco"), ctx),
  modelo: criarModelo($("aba-modelo"), ctx),
  sistema: criarSistema($("aba-sistema"), ctx),
};
const validacao = criarValidacao($("aba-risco"), ctx);
const atualizadores = {
  ponto: () => ponto.atualizar(),
  status: () => ponto.atualizar(),
  local: () => ponto.atualizar(),
  risco: () => Promise.all([paineis.risco.atualizar(), validacao.atualizar()]),
  modelo: () => paineis.modelo.atualizar(),
  sistema: () => paineis.sistema.atualizar(),
};

let aba = "ponto";
let pausado = false;
let temporizador = null;

function marcarAtualizacao(ok = true) {
  $("atualizado").textContent = ok ? `Atualizado às ${new Date().toLocaleTimeString("pt-BR", { timeZone: "America/Recife" })}` : "Falha ao atualizar — tentando de novo";
}

async function atualizar() {
  try {
    await atualizadores[aba]();
    if (!$("atualizado").textContent.startsWith("Falha")) marcarAtualizacao(true);
  } finally {
    agendar();
  }
}

function agendar() {
  clearTimeout(temporizador);
  temporizador = setTimeout(() => {
    if (pausado || document.hidden) agendar();
    else atualizar();
  }, INTERVALOS_MS[aba]);
}

function mostrar(nome) {
  aba = nome;
  for (const botao of document.querySelectorAll(".abas [role=tab]")) botao.setAttribute("aria-selected", String(botao.dataset.aba === nome));
  for (const chave of Object.keys(paineis)) $(`aba-${chave}`).hidden = chave !== nome;
  history.replaceState(null, "", `#${nome}`);
  paineis[nome].aoMostrar?.();
  atualizar();
}

for (const botao of document.querySelectorAll(".abas [role=tab]")) botao.addEventListener("click", () => mostrar(botao.dataset.aba));
$("btn-agora").addEventListener("click", () => atualizar());
$("btn-pausar").addEventListener("click", (ev) => {
  pausado = !pausado;
  ev.target.setAttribute("aria-pressed", String(pausado));
  ev.target.textContent = pausado ? "Retomar atualização" : "Pausar atualização";
});
document.addEventListener("visibilitychange", () => { if (!document.hidden && !pausado) atualizar(); });

// ------------------------------------------------------------------ configuracao do ponto
const dlg = $("dlg-config");
const campos = { altura: $("cfg-altura"), atencao: $("cfg-atencao"), alerta: $("cfg-alerta"), critico: $("cfg-critico") };

function preencher(cfg) {
  campos.altura.value = cfg.altura ?? "";
  campos.atencao.value = cfg.atencao;
  campos.alerta.value = cfg.alerta;
  campos.critico.value = cfg.critico;
  $("cfg-erro").hidden = true;
}

$("btn-config").addEventListener("click", () => { preencher(lerConfig()); dlg.showModal(); });
$("cfg-cancelar").addEventListener("click", () => dlg.close());
$("cfg-padrao").addEventListener("click", () => preencher({ ...PADRAO }));
$("form-config").addEventListener("submit", (ev) => {
  const altura = campos.altura.value === "" ? null : Number(campos.altura.value);
  const [atencao, alerta, critico] = [campos.atencao, campos.alerta, campos.critico].map((c) => Number(c.value));
  const erro = !limitesValidos(atencao, alerta, critico) ? "Os limites precisam estar em ordem crescente (atenção < alerta < crítico), entre 0 e 100."
    : altura !== null && !(altura >= 5 && altura <= 400) ? "A altura deve ficar entre 5 e 400 cm." : null;
  if (erro) {
    ev.preventDefault();
    $("cfg-erro").textContent = erro;
    $("cfg-erro").hidden = false;
    return;
  }
  salvarConfig({ altura, atencao, alerta, critico });
  atualizar();
});

const inicial = location.hash.replace("#", "");
mostrar(inicial in paineis ? inicial : "ponto");
