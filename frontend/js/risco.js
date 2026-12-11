// Aba "Risco por bairro": previsao de cada bairro (mapa e tabela) e o historico das previsoes gravadas pela DAG.
import { pegar } from "./api.js";
import { aviso, campo, cartao, h, limpar, opcoes, selo, tabela } from "./dom.js";
import { graficoLinha } from "./graficos.js";
import { criarMapa, desenharBairros, reajustar } from "./mapa.js";
import { contagemPorNivel, formatarDuracao, formatarNumero, formatarPercentual, horarioRecife, hojeEmRecife, rotuloNivel } from "./util.js";

export function criarRisco(raiz, ctx) {
  const estado = { dia: hojeEmRecife(), execucoes: [], bairro: null, busca: "" };
  const inpDia = h("input", { type: "date", id: "data-previsao", value: estado.dia });
  const selExec = h("select", { id: "sel-execucao" });
  const selBairro = h("select", { id: "sel-bairro" });
  const inpBusca = h("input", { type: "search", id: "busca-bairro", placeholder: "filtrar bairro…" });
  const avisos = h("div", { "aria-live": "polite" });
  const kpis = h("div", { class: "grade-kpis" });
  const mapaEl = h("div", { class: "mapa", id: "mapa-risco" });
  const legendaMapa = h("p", { class: "nota" });
  const tabelaBox = h("div", { id: "tabela-risco" });
  const histBox = h("div", { id: "grafico-historico" });
  const histNota = h("p", { class: "nota" });
  const conteudo = h("div");

  raiz.append(
    h("div", { class: "controles" }, campo("Data da previsão", inpDia), campo("Cenário e modelo", selExec)),
    avisos, conteudo);
  conteudo.append(kpis,
    h("div", { class: "painel-dupla" },
      h("section", {}, h("h3", {}, "Mapa de risco"), mapaEl, legendaMapa),
      h("section", {}, h("h3", {}, "Bairros, do maior para o menor risco"), campo("Buscar", inpBusca), tabelaBox)),
    h("h2", {}, "Histórico das previsões gravadas pela DAG"),
    h("div", { class: "quadro" }, h("div", { class: "controles" }, campo("Bairro", selBairro)), histBox, histNota));
  const mapa = criarMapa(mapaEl);

  inpDia.addEventListener("change", () => { estado.dia = inpDia.value; atualizar(); });
  selExec.addEventListener("change", () => { guardarExecucao(); atualizar(); });
  selBairro.addEventListener("change", () => { estado.bairro = selBairro.value; carregarHistorico(); });
  inpBusca.addEventListener("input", () => { estado.busca = inpBusca.value.trim().toLowerCase(); desenharTabela(); });

  function guardarExecucao() {
    const [cenario, modelo] = selExec.value.split("||");
    ctx.estado.execucao = cenario ? { cenario, modelo } : null;
  }

  async function atualizar() {
    limpar(avisos);
    try {
      estado.execucoes = await pegar("/painel/previsoes/execucoes", { data: estado.dia });
      if (!estado.execucoes.length) {
        conteudo.hidden = true;
        ctx.estado.execucao = null;
        avisos.append(aviso("info", "Ainda não há previsão para esta data. A DAG pluvia_inferencia gera a de hoje de hora em hora."));
        return;
      }
      conteudo.hidden = false;
      const anterior = selExec.value;
      const lista = estado.execucoes.map((e) => ({ valor: `${e.cenario}||${e.modelo}`, texto: `${e.cenario} · ${e.modelo}` }));
      opcoes(selExec, lista, lista.some((l) => l.valor === anterior) ? anterior : lista[0].valor);
      guardarExecucao();
      const { cenario, modelo } = ctx.estado.execucao;
      if (cenario !== "real") avisos.append(aviso("atencao", `Cenário simulado (${cenario}): a chuva foi substituída para a demonstração. Não é uma previsão do tempo real.`));
      const d = await pegar("/painel/previsoes", { data: estado.dia, cenario, modelo });
      estado.dados = d;
      desenhar(d);
      await carregarHistorico();
    } catch (erro) {
      ctx.erro(avisos, erro);
    }
  }

  function desenhar(d) {
    const idade = d.gerada_em ? (Date.now() - Date.parse(d.gerada_em)) / 1000 : null;
    limpar(kpis).append(
      ...contagemPorNivel(d.contagem).map((c) => cartao({ titulo: rotuloNivel(c.nivel), valor: formatarNumero(c.quantidade, 0), nivel: c.quantidade ? c.nivel : null })),
      cartao({ titulo: "Gerada há", valor: idade === null ? "—" : formatarDuracao(idade), ajuda: `${d.modelo} v${d.versao}` }),
      cartao({ titulo: "Bairros em alerta (Alerta ou Crítico)", valor: formatarNumero(d.em_alerta, 0), nivel: d.em_alerta ? 2 : 0 }));
    const comMapa = desenharBairros(mapa, d.bairros, (bairro) => { selBairro.value = bairro; estado.bairro = bairro; carregarHistorico(); });
    legendaMapa.textContent = `Cor e tamanho = nível de risco (verde normal, amarelo atenção, laranja alerta, vermelho crítico). ${d.bairros.length - comMapa} bairro(s) sem coordenada aparecem só na tabela. Clique num círculo para ver o histórico do bairro.`;
    desenharTabela();
    const nomes = d.bairros.map((b) => b.bairro).sort((a, b) => a.localeCompare(b, "pt-BR"));
    const preferido = estado.bairro && nomes.includes(estado.bairro) ? estado.bairro : nomes.includes(ctx.estado.bairroPonto) ? ctx.estado.bairroPonto : nomes[0];
    estado.bairro = preferido;
    opcoes(selBairro, nomes.map((n) => ({ valor: n, texto: n })), preferido);
    reajustar(mapa);
  }

  function desenharTabela() {
    const d = estado.dados;
    if (!d) return;
    const linhas = d.bairros.filter((b) => b.bairro.toLowerCase().includes(estado.busca))
      .map((b) => [b.bairro, selo(b.nivel), formatarPercentual(b.probabilidade, 3)]);
    limpar(tabelaBox).append(linhas.length ? tabela(["Bairro", "Nível", "Probabilidade"], linhas) : h("p", { class: "nota" }, "Nenhum bairro encontrado."));
  }

  async function carregarHistorico() {
    const e = ctx.estado.execucao;
    if (!estado.bairro || !e) return;
    try {
      const pontos = await pegar("/painel/previsoes/historico", { bairro: estado.bairro, cenario: e.cenario, modelo: e.modelo, dias: 7 });
      graficoLinha(histBox, {
        series: [{ nome: `probabilidade (${estado.bairro})`, cor: "#7b3fa0", pontos: pontos.map((p) => ({ x: Date.parse(p.gerada_em), y: p.probabilidade * 100 })) }],
        yMin: 0, rotuloY: "%", formatoY: (v) => `${formatarNumero(v, 3)}%`, formatoX: (x) => horarioRecife(new Date(x).toISOString()).slice(0, 11),
        descricao: `Histórico da probabilidade de alagamento em ${estado.bairro}`, vazio: "Sem histórico para este bairro nos últimos 7 dias.",
      });
      histNota.textContent = pontos.length ? `${pontos.length} previsões de ${estado.bairro} nos últimos 7 dias · cada ponto é uma execução da DAG.` : "";
    } catch (erro) {
      limpar(histBox).append(aviso("atencao", erro.message));
    }
  }

  return { atualizar, aoMostrar: () => reajustar(mapa) };
}
