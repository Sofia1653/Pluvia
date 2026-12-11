// Cliente da API do PLUVIA. Nunca deixa uma falha de rede virar tela quebrada: levanta ErroApi com uma mensagem em portugues.
import { paraQuery } from "./util.js";

const BASE = (window.PLUVIA_API_URL || "").replace(/\/$/, "");          // vazio = a mesma origem (a API serve o front-end)

export class ErroApi extends Error {
  constructor(mensagem, { status = null, rede = false } = {}) {
    super(mensagem);
    this.name = "ErroApi";
    this.status = status;
    this.rede = rede;
  }
}

export async function pegar(caminho, parametros = {}, { timeoutMs = 12000 } = {}) {
  const controle = new AbortController();
  const relogio = setTimeout(() => controle.abort(), timeoutMs);
  let resposta;
  try {
    resposta = await fetch(`${BASE}${caminho}${paraQuery(parametros)}`, { signal: controle.signal, headers: { Accept: "application/json" } });
  } catch (erro) {
    throw new ErroApi(erro.name === "AbortError" ? "A API demorou demais para responder." : "Não foi possível falar com a API. Ela está no ar?", { rede: true });
  } finally {
    clearTimeout(relogio);
  }
  if (!resposta.ok) {
    let detalhe = null;
    try {
      detalhe = (await resposta.json()).detail;
    } catch (_) { /* corpo que nao e JSON */ }
    throw new ErroApi(typeof detalhe === "string" ? detalhe : `A API respondeu ${resposta.status}.`, { status: resposta.status });
  }
  return resposta.json();
}

/** URL de uma figura ou foto servida pela API; `t` evita que o navegador reuse uma imagem velha quando ela e atualizada. */
export function urlDaApi(caminho, parametros = {}) {
  return `${BASE}${caminho}${paraQuery(parametros)}`;
}
