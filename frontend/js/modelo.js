// Aba "Modelo": versao em producao, metricas, matriz de confusao (painel de validacao), eventos por nivel e estabilidade por ano.
import { pegar, urlDaApi } from "./api.js";
import { aviso, campo, cartao, h, limpar, opcoes, tabela } from "./dom.js";
import { graficoBarras } from "./graficos.js";
import { formatarNumero, formatarPercentual, rotuloNivel } from "./util.js";

const CENARIOS = [{ valor: "B", texto: "B · só acumulados de chuva (usado pela DAG)" }, { valor: "A", texto: "A · usa a chuva do dia" }];

export function criarModelo(raiz, ctx) {
  const sel = h("select", { id: "sel-cenario-modelo" });
  const avisos = h("div", { "aria-live": "polite" });
  const corpo = h("div", { id: "modelo-corpo" });
  opcoes(sel, CENARIOS, "B");
  raiz.append(h("div", { class: "controles" }, campo("Cenário do modelo", sel)), avisos, corpo);
  sel.addEventListener("change", atualizar);

  async function atualizar() {
    limpar(avisos);
    try {
      desenhar(await pegar("/painel/modelo", { cenario: sel.value }), sel.value);
    } catch (erro) {
      ctx.erro(avisos, erro);
    }
  }

  function figura(caminho, cenario, legenda) {
    return h("figure", { style: "margin:0" },
      h("img", { class: "figura", src: urlDaApi(caminho, { cenario }), alt: legenda, loading: "lazy",
        onerror: (ev) => ev.target.replaceWith(aviso("info", `Figura indisponível no MLflow: ${legenda}.`)) }),
      h("figcaption", { class: "nota" }, legenda));
  }

  function desenhar(d, cenario) {
    const m = d.metricas;
    limpar(corpo).append(
      h("div", { class: "grade-kpis" },
        cartao({ titulo: "Modelo", valor: d.modelo, ajuda: `alias ${d.alias}` }),
        cartao({ titulo: "Versão em produção", valor: d.versao }),
        cartao({ titulo: "PR-AUC", valor: formatarNumero(m.pr_auc, 3), ajuda: `Taxa base (acaso): ${formatarNumero(m.taxa_base, 4)}` }),
        cartao({ titulo: "ROC-AUC", valor: formatarNumero(m.roc_auc, 3) }),
        cartao({ titulo: "Recall no top 1%", valor: formatarPercentual(m.recall_top1, 1), ajuda: "Dos alagamentos reais, quantos caem entre os 1% de dias-bairro de maior risco previsto." }),
        cartao({ titulo: "Precisão no top 1%", valor: formatarPercentual(m.precisao_top1, 1) }),
        cartao({ titulo: "F1 no top 1%", valor: formatarNumero(m.f1_top1, 3) })),
      h("p", { class: "nota" }, "Evento raro (cerca de 0,07% dos dias-bairro): por isso PR-AUC e recall nos 1% de maior risco, não acurácia. Validação leave-one-year-out, 2014–2021."),
      ...d.avisos.map((a) => aviso("info", a)),
      h("h2", {}, "Painel de validação"),
      h("div", { class: "grade-duas" }, figura("/painel/modelo/painel.png", cenario, `Painel de validação do cenário ${cenario}: matriz de confusão, curvas ROC e PR e erro por ano`),
        figura("/painel/modelo/importancia.png", cenario, "Importância das variáveis (permutação)")));

    if (d.niveis) {
      corpo.append(h("h2", {}, "Eventos por nível de risco (matriz de confusão por nível)"),
        tabela(["Nível previsto", "Dias-bairro", "Alagamentos reais", "Taxa de alagamento (%)", "% dos alagamentos"],
          d.niveis.map((n) => [rotuloNivel(n.nivel), formatarNumero(n.linhas, 0), formatarNumero(n.eventos, 0), formatarNumero(n["taxa_%"], 3), formatarNumero(n["% dos eventos"], 1)])),
        h("p", { class: "nota" }, "Previsões fora da amostra (cada ano previsto por um modelo que não o viu): quanto mais alto o nível, mais alagamentos reais."));
    }
    if (d.por_ano && d.por_ano.length) {
      const grafico = h("div", { id: "grafico-por-ano" });
      corpo.append(h("h2", {}, "Estabilidade: PR-AUC por ano"), grafico,
        h("p", { class: "nota" }, "Anos com poucos alagamentos (coluna positivos) têm métrica instável."),
        tabela(["Ano", "PR-AUC", "ROC-AUC", "Recall top 1%", "Positivos"], d.por_ano.map((a) => [a.ano, formatarNumero(a.pr_auc, 3), formatarNumero(a.roc_auc, 3), formatarPercentual(a.recall_top1, 1), a.positivos])));
      graficoBarras(grafico, { rotulos: d.por_ano.map((a) => String(a.ano)), valores: d.por_ano.map((a) => a.pr_auc), formatoY: (v) => formatarNumero(v, 2), descricao: "PR-AUC do modelo por ano" });
    }
  }

  return { atualizar };
}
