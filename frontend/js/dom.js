// Montagem de elementos da pagina. Todo texto entra por textContent/createTextNode (nunca innerHTML), entao nomes de bairro,
// mensagens de erro e qualquer dado vindo do banco nao conseguem virar marcacao.
import { NIVEIS, rotuloNivel } from "./util.js";

export function h(tag, atributos = {}, ...filhos) {
  const el = document.createElement(tag);
  for (const [chave, valor] of Object.entries(atributos || {})) {
    if (valor === null || valor === undefined || valor === false) continue;
    if (chave === "class") el.className = valor;
    else if (chave.startsWith("on") && typeof valor === "function") el.addEventListener(chave.slice(2), valor);
    else el.setAttribute(chave, valor === true ? "" : valor);
  }
  for (const f of filhos.flat(Infinity)) {
    if (f === null || f === undefined || f === false) continue;
    el.append(f instanceof Node ? f : document.createTextNode(String(f)));
  }
  return el;
}

export function limpar(el) {
  el.replaceChildren();
  return el;
}

/** Selo colorido do nivel (cor, icone e nome: o nivel nunca depende so da cor). */
export function selo(nivel, texto) {
  return h("span", { class: `selo ${nivel === null || nivel === undefined ? "selo-vazio" : `selo-n${nivel}`}` }, texto ?? rotuloNivel(nivel));
}

export function cartao({ titulo, valor, ajuda, nivel, grande = false }) {
  return h("div", { class: `cartao${grande ? " cartao-grande" : ""}${nivel !== undefined && nivel !== null ? ` cartao-n${nivel}` : ""}`, title: ajuda || null },
    h("div", { class: "cartao-titulo" }, titulo),
    h("div", { class: "cartao-valor" }, valor ?? "—"));
}

/** Aviso (informacao, atencao ou erro) com role adequado para leitores de tela. */
export function aviso(tipo, ...conteudo) {
  return h("div", { class: `aviso aviso-${tipo}`, role: tipo === "erro" ? "alert" : "status" }, conteudo);
}

export function tabela(colunas, linhas, { classe = "" } = {}) {
  return h("div", { class: "tabela-rolavel" },
    h("table", { class: `tabela ${classe}` },
      h("thead", {}, h("tr", {}, colunas.map((c) => h("th", { scope: "col" }, c)))),
      h("tbody", {}, linhas.map((linha) => h("tr", {}, linha.map((celula) => h("td", {}, celula)))))));
}

export function campo(rotulo, controle) {
  return h("label", { class: "campo" }, h("span", {}, rotulo), controle);
}

export function opcoes(select, itens, selecionado) {
  limpar(select);
  for (const { valor, texto } of itens) {
    const o = h("option", { value: valor }, texto);
    if (String(valor) === String(selecionado)) o.selected = true;
    select.append(o);
  }
  return select;
}

export { NIVEIS };
