// Validacao cruzada: o que o modelo previu contra o que o sensor e a foto mediram (dados_campo_dia, DAG pluvia_preparacao).
import { pegar } from "./api.js";
import { aviso, cartao, h, limpar, selo, tabela } from "./dom.js";
import { graficoLinha } from "./graficos.js";
import { diaMes, formatarNumero } from "./util.js";

const MARCAS = [["modelo_subestimou", "modelo subestimou"], ["alarme_sem_confirmacao", "alarme sem confirmação"], ["foto_sensor_divergem", "foto × ultrassom divergem"]];

export function criarValidacao(raiz, ctx) {
  const avisos = h("div", { "aria-live": "polite" });
  const corpo = h("div", { id: "validacao-corpo" });
  raiz.append(h("h2", {}, "Validação cruzada: previsão × sensor × foto"),
    h("p", { class: "nota" }, "O sensor não treina o modelo (não há histórico), mas pode desmenti-lo. Cada marca é uma pista, não um veredito: o sensor cobre um ponto e o modelo, o bairro inteiro."),
    avisos, corpo);

  async function atualizar() {
    limpar(avisos);
    try {
      const d = await pegar("/painel/validacao", { dias: 14 });
      desenhar(d);
    } catch (erro) {
      ctx.erro(avisos, erro);
    }
  }

  function desenhar(d) {
    limpar(corpo);
    if (!d.linhas.length) {
      corpo.append(aviso("info", "Ainda não há dados de campo. A DAG pluvia_preparacao os gera de hora em hora a partir do sensor, das fotos e das previsões."));
      return;
    }
    const r = d.resumo;
    corpo.append(h("div", { class: "grade-kpis" },
      cartao({ titulo: "Dias de campo avaliados", valor: formatarNumero(r.dias_avaliados, 0), ajuda: "Sensor × dia com leitura ou foto nos últimos 14 dias." }),
      cartao({ titulo: "Modelo subestimou", valor: formatarNumero(r.modelo_subestimou, 0), ajuda: "O sensor ficou 2 níveis ou mais acima do que o modelo previu." }),
      cartao({ titulo: "Alarme sem confirmação", valor: formatarNumero(r.alarme_sem_confirmacao, 0), ajuda: "O modelo previu Alerta ou Crítico e o sensor ficou em Normal." }),
      cartao({ titulo: "Foto e ultrassom divergem", valor: formatarNumero(r.foto_sensor_divergem, 0), ajuda: "Foto e sensor a 2 níveis ou mais de distância: um deles pode estar errado." })));

    const marcasTexto = (l) => MARCAS.filter(([c]) => l.marcas[c]).map(([, t]) => `⚠️ ${t}`).join(" · ") || "—";
    corpo.append(tabela(["Dia", "Sensor", "Bairro", "Nível do sensor", "Nível do modelo", "Nível da foto", "Divergências"],
      d.linhas.map((l) => [diaMes(l.dia), l.sensor_id, l.bairro || "—", selo(l.nivel_sensor), selo(l.nivel_modelo), selo(l.nivel_foto), marcasTexto(l)])));

    // maior nivel por dia, de cada fonte
    const porDia = new Map();
    for (const l of d.linhas) {
      const x = porDia.get(l.dia) || { sensor: null, modelo: null };
      for (const [chave, valor] of [["sensor", l.nivel_sensor], ["modelo", l.nivel_modelo]]) if (valor !== null && (x[chave] === null || valor > x[chave])) x[chave] = valor;
      porDia.set(l.dia, x);
    }
    const dias = [...porDia.keys()].sort();
    const ponto = (chave) => dias.map((dia) => ({ x: Date.parse(`${dia}T12:00:00Z`), y: porDia.get(dia)[chave] }));
    const grafico = h("div", { id: "grafico-validacao" });
    corpo.append(h("h3", {}, "Maior nível do dia: sensor × modelo"), grafico,
      h("p", { class: "nota" }, "Nível de 0 (Normal) a 3 (Crítico). Quando as linhas se afastam, uma das fontes está errada."));
    graficoLinha(grafico, {
      series: [{ nome: "sensor", cor: "#1f6fb2", pontos: ponto("sensor") }, { nome: "modelo", cor: "#c0392b", pontos: ponto("modelo"), tracejado: true }],
      yMin: 0, yMax: 3.2, formatoY: (v) => formatarNumero(v, 0), formatoX: (x) => diaMes(new Date(x).toISOString().slice(0, 10)), altura: 220,
      descricao: "Maior nível por dia segundo o sensor e segundo o modelo",
    });

    const explicacoes = d.linhas.flatMap((l) => l.explicacoes.map((e) => h("li", {}, h("strong", {}, `${diaMes(l.dia)} · ${l.sensor_id}: `), e)));
    if (explicacoes.length) corpo.append(h("details", {}, h("summary", {}, `O que cada divergência quer dizer (${explicacoes.length})`), h("ul", {}, explicacoes)));
  }

  return { atualizar };
}
