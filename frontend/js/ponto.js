// Aba "Ponto monitorado": nivel da agua, serie, foto classificada, modelo do bairro e o status integrado (maior dos tres).
import { pegar, urlDaApi } from "./api.js";
import { parametrosDeLimites, salvarConfig } from "./config.js";
import { aviso, campo, cartao, h, limpar, opcoes, selo, tabela } from "./dom.js";
import { graficoLinha } from "./graficos.js";
import { criarMapa, marcarPonto, reajustar } from "./mapa.js";
import { NIVEIS, diaMes, formatarDuracao, formatarNumero, formatarPercentual, horarioRecife, hojeEmRecife, limitesValidos, rotuloNivel, somarDias } from "./util.js";

export function criarPonto(raiz, ctx) {
  const hoje = hojeEmRecife();
  const estado = { sensores: [], inicio: somarDias(hoje, -6), fim: hoje, ultimoBairro: null };

  const selSensor = h("select", { id: "sel-sensor" });
  const inpInicio = h("input", { type: "date", id: "data-inicial", value: estado.inicio });
  const inpFim = h("input", { type: "date", id: "data-final", value: estado.fim });
  const avisos = h("div", { id: "avisos-ponto", "aria-live": "polite" });
  const kpis = h("div", { class: "grade-kpis", id: "kpis-ponto" }, aviso("info", "Carregando…"));
  const grafico = h("div", { id: "grafico-nivel" });
  const legendaGrafico = h("p", { class: "nota" });
  const fotoCaixa = h("div", { class: "foto-caixa" });
  const relacao = h("div", { id: "relacao" });
  const mapaEl = h("div", { class: "mapa mapa-pequeno", id: "mapa-ponto" });
  const legendaMapa = h("p", { class: "nota" });
  const tira = h("div", { class: "tira-fotos", id: "tira-fotos" });

  raiz.append(
    h("div", { class: "controles" }, campo("Sensor", selSensor), campo("Data inicial", inpInicio), campo("Data final", inpFim)),
    avisos, kpis,
    h("div", { class: "painel-dupla" },
      h("section", {}, h("h3", {}, "Nível da água ao longo do tempo"), grafico, legendaGrafico),
      h("section", {}, h("h3", {}, "Última foto"), fotoCaixa)),
    h("h2", {}, "Relação entre sensor, imagem e modelo"),
    h("div", { class: "quadro" }, relacao),
    h("div", { class: "painel-dupla", style: "margin-top:16px" },
      h("section", {}, h("h3", {}, "Ponto monitorado"), mapaEl, legendaMapa),
      h("section", {}, h("h3", {}, "Fotos recentes e classificação"), tira)));

  // O diagnóstico detalhado e a localização continuam disponíveis, mas ficam recolhidos
  // para que a tela principal mostre primeiro apenas leitura, gráfico, foto e status.
  const filhos = [...raiz.children];
  const tituloRelacao = filhos.find((el) => el.tagName === "H2");
  const quadroRelacao = tituloRelacao?.nextElementSibling;
  const paineisLocal = filhos.filter((el) => el.classList.contains("painel-dupla"));
  const painelLocal = paineisLocal[1];
  if (tituloRelacao && quadroRelacao && painelLocal) {
    const relacaoSecao = h("details", { class: "secao-secundaria" }, h("summary", {}, "Como o status foi calculado"), quadroRelacao);
    const localSecao = h("details", { class: "secao-secundaria" }, h("summary", {}, "Localização e fotos recentes"));

    tituloRelacao.replaceWith(relacaoSecao);
    painelLocal.replaceWith(localSecao);
    localSecao.append(painelLocal);
  }

  const mapa = criarMapa(mapaEl);
  const secaoLocal = raiz.querySelector(".secao-secundaria:last-child");
  secaoLocal?.addEventListener("toggle", () => { if (secaoLocal.open) reajustar(mapa); });
  selSensor.addEventListener("change", () => { salvarConfig({ sensor: selSensor.value }); atualizar(); });
  for (const i of [inpInicio, inpFim]) i.addEventListener("change", () => { estado.inicio = inpInicio.value; estado.fim = inpFim.value; atualizar(); });

  async function carregarSensores() {
    estado.sensores = await pegar("/painel/sensores");
    if (!estado.sensores.length) return false;
    const cfg = ctx.config();
    const comLeitura = estado.sensores.filter((s) => s.idade_s !== null && s.idade_s !== undefined);
    const maisRecente = [...comLeitura].sort((a, b) => a.idade_s - b.idade_s)[0]?.sensor_id;
    const escolhido = estado.sensores.some((s) => s.sensor_id === cfg.sensor)
      ? cfg.sensor
      : (maisRecente || estado.sensores[0].sensor_id);
    opcoes(selSensor, estado.sensores.map((s) => ({ valor: s.sensor_id, texto: s.bairro ? `${s.sensor_id} · ${s.bairro}` : s.sensor_id })), escolhido);
    return true;
  }

  async function atualizar() {
    limpar(avisos);
    const cfg = ctx.config();
    if (!limitesValidos(cfg.atencao, cfg.alerta, cfg.critico)) {
      avisos.append(aviso("erro", "Os limites precisam estar em ordem crescente: atenção, alerta e crítico. Corrija em “Configurar o ponto”."));
      return;
    }
    if (estado.inicio > estado.fim) {
      avisos.append(aviso("atencao", "A data inicial deve ser anterior ou igual à data final."));
      return;
    }
    try {
      if (!(await carregarSensores())) {
        limpar(kpis).append(aviso("info", "Nenhum ponto monitorado está cadastrado no banco ainda. Para testar sem a ESP32, execute `docker compose --profile simulador up -d --build` na raiz do projeto."));
        return;
      }
      const id = selSensor.value;
      const [d, fotos] = await Promise.all([
        pegar(`/painel/sensores/${encodeURIComponent(id)}`, { inicio: estado.inicio, fim: estado.fim, cenario: ctx.estado.execucao?.cenario || "real", ...parametrosDeLimites(cfg) }),
        pegar(`/painel/sensores/${encodeURIComponent(id)}/fotos`, { limite: 6 }),
      ]);
      ctx.estado.bairroPonto = d.bairro;
      desenhar(d, fotos);
    } catch (erro) {
      ctx.erro(avisos, erro);
    }
  }

  function desenhar(d, fotos) {
    const u = d.ultima;
    if (!u) avisos.append(aviso("info", `O sensor ${d.sensor_id} ainda não enviou leituras.`));
    else if (u.desatualizada) avisos.append(aviso("atencao", `O sensor ${d.sensor_id} não envia leituras há ${formatarDuracao(u.idade_s)} (mais de 10 minutos). Verifique o sensor, o Wi-Fi, o broker e o coletor.`));

    const statusNivel = d.status ? d.status.nivel : null;
    limpar(kpis).append(
      cartao({ titulo: "Status do ponto", grande: true, nivel: statusNivel,
        valor: d.status ? rotuloNivel(d.status.nivel) : "Sem leitura recente",
        ajuda: "O maior nível entre o sensor (limites configurados), a foto classificada e o modelo de risco do bairro." }),
      cartao({ titulo: "Nível da água", valor: u ? `${formatarNumero(u.nivel_cm)} cm` : "—", ajuda: `Altura do sensor (${formatarNumero(d.altura_cm, 0)} cm) menos a distância medida.` }),
      cartao({ titulo: "Distância medida", valor: u ? `${formatarNumero(u.distancia_cm)} cm` : "—" }),
      cartao({ titulo: "Última leitura", valor: u ? `há ${formatarDuracao(u.idade_s)}` : "—" }),
      cartao({ titulo: "Máximo de hoje", valor: d.nivel_maximo_hoje_cm === null ? "Sem leituras" : `${formatarNumero(d.nivel_maximo_hoje_cm)} cm` }),
      cartao({ titulo: "Leituras em alerta (período)", valor: formatarNumero(d.periodo.leituras_em_alerta, 0),
        ajuda: `Leituras do período com nível Alerta ou Crítico (a partir de ${d.limites_pct[1]}% da altura), entre ${formatarNumero(d.periodo.n_leituras, 0)} leituras.` }),
      cartao({ titulo: "Bairro monitorado", valor: d.bairro || "Sem bairro" }),
      cartao({ titulo: "Risco do modelo (hoje)", valor: d.modelo ? rotuloNivel(d.modelo.nivel) : "Sem previsão", nivel: d.modelo ? d.modelo.nivel : null,
        ajuda: d.modelo ? `${d.modelo.modelo} v${d.modelo.versao} · cenário ${d.modelo.cenario}` : "A DAG pluvia_inferencia grava a previsão de hoje de hora em hora." }),
      cartao({ titulo: "Foto classificada pela DAG", valor: !d.foto ? "Sem foto" : d.foto.classe ? d.foto.rotulo : "Aguardando IA" }));

    if (d.modelo && d.modelo.cenario !== "real") avisos.append(aviso("atencao", `Cenário simulado (${d.modelo.cenario}): a chuva foi substituída para a demonstração. Não é previsão do tempo real.`));

    // grafico do nivel, com as linhas dos limites configurados
    const ms = (t) => Date.parse(t);
    const limitesCm = d.limites_pct.map((p) => (p / 100) * d.altura_cm);
    graficoLinha(grafico, {
      series: [
        { nome: "máximo no intervalo", cor: "#1f6fb2", pontos: d.serie.map((p) => ({ x: ms(p.t), y: p.nivel_max_cm })) },
        ...(d.periodo.balde_s > 2 ? [{ nome: "médio", cor: "#7aa7d1", espessura: 1.5, tracejado: true, pontos: d.serie.map((p) => ({ x: ms(p.t), y: p.nivel_medio_cm })) }] : []),
      ],
      linhasRef: [{ y: limitesCm[0], rotulo: "Atenção", cor: NIVEIS[1].cor }, { y: limitesCm[1], rotulo: "Alerta", cor: NIVEIS[2].cor }, { y: limitesCm[2], rotulo: "Crítico", cor: NIVEIS[3].cor }],
      yMin: 0, yMax: d.altura_cm, rotuloY: "cm", formatoY: (v) => formatarNumero(v, 0),
      formatoX: (x) => (d.periodo.inicio === d.periodo.fim ? horarioRecife(new Date(x).toISOString()).slice(6, 11) : horarioRecife(new Date(x).toISOString()).slice(0, 11)),
      descricao: `Nível da água do sensor ${d.sensor_id} entre ${diaMes(d.periodo.inicio)} e ${diaMes(d.periodo.fim)}`,
      vazio: "Nenhuma leitura para este sensor no período selecionado.",
    });
    legendaGrafico.textContent = `Sensor ${d.sensor_id} · ${formatarNumero(d.periodo.n_leituras, 0)} leituras no período · nível = altura do sensor (${formatarNumero(d.altura_cm, 0)} cm) − distância medida`
      + (d.periodo.balde_s > 2 ? ` · cada ponto resume ${formatarDuracao(d.periodo.balde_s)}` : "");

    // foto
    limpar(fotoCaixa);
    if (!d.foto) fotoCaixa.append(aviso("info", "Nenhuma foto recebida deste sensor ainda."));
    else {
      fotoCaixa.append(
        h("img", { src: urlDaApi(d.foto.url), alt: `Última foto do sensor ${d.sensor_id}`, loading: "lazy",
          onerror: (ev) => ev.target.replaceWith(aviso("atencao", "O arquivo da foto não está disponível no volume do coletor.")) }),
        h("p", { class: "legenda-foto" }, `${d.sensor_id} · ${horarioRecife(d.foto.ts_utc)} (há ${formatarDuracao(d.foto.idade_s)})`),
        d.foto.classe
          ? h("p", {}, h("strong", {}, "Classificação: "), `${d.foto.rotulo} (${formatarNumero((d.foto.confianca || 0) * 100, 0)}% de confiança)`)
          : h("p", { class: "nota" }, "Aguardando a classificação (a DAG pluvia_ingestao classifica a cada 15 min)."));
    }

    // tabela sensor x imagem x modelo
    const linhaSensor = u ? `${formatarNumero(u.nivel_cm)} cm de água · há ${formatarDuracao(u.idade_s)}${u.desatualizada ? " (desatualizada)" : ""}` : "sem leitura";
    const linhaFoto = !d.foto ? "sem foto" : !d.foto.classe ? "aguardando classificação"
      : `${d.foto.rotulo} (${formatarNumero((d.foto.confianca || 0) * 100, 0)}%)${d.foto.nivel === null ? " (antiga)" : ""}`;
    const linhaModelo = d.modelo ? `probabilidade ${formatarPercentual(d.modelo.probabilidade, 2)} · ${d.modelo.modelo} v${d.modelo.versao}` : "sem previsão";
    limpar(relacao).append(
      tabela(["Fonte", "O que mostra", "Nível"], [
        ["Sensor ultrassônico", linhaSensor, selo(u && !u.desatualizada ? u.nivel : null)],
        ["Imagem (ESP32-CAM)", linhaFoto, selo(d.foto ? d.foto.nivel : null)],
        ["Modelo de risco (bairro, hoje)", linhaModelo, selo(d.modelo ? d.modelo.nivel : null)],
        [h("strong", {}, "Nível final (o maior)"), d.status ? `determinado por: ${d.status.origens.join(", ") || "nenhuma fonte indica risco"}` : "—", selo(statusNivel)],
      ]),
      h("p", { class: "nota" }, "Limites do sensor: " + d.limites_pct.map((p, i) => `${["atenção", "alerta", "crítico"][i]} a partir de ${p}%`).join(", ") + " da altura. A foto só vale com 60% de confiança ou mais e até 15 minutos de idade."));

    // mapa e fotos recentes
    marcarPonto(mapa, d.ponto, d.bairro || d.sensor_id);
    legendaMapa.textContent = d.ponto ? `Bairro ${d.bairro}: ${formatarNumero(d.ponto.lat, 4)}, ${formatarNumero(d.ponto.lon, 4)} (centro do bairro).` : "O bairro deste sensor não tem coordenadas no dataset.";
    limpar(tira);
    if (!fotos.length) tira.append(h("p", { class: "nota" }, "Sem fotos ainda."));
    for (const f of fotos) {
      tira.append(h("figure", {},
        h("img", { src: urlDaApi(f.url), alt: f.rotulo || "foto do ponto", loading: "lazy", onerror: (ev) => { ev.target.alt = "arquivo indisponível"; } }),
        h("figcaption", {}, `${horarioRecife(f.ts_utc).slice(6)} · ${f.classe ? `${f.rotulo} (${formatarNumero((f.confianca || 0) * 100, 0)}%)` : "aguardando IA"}`)));
    }
  }

  return { atualizar, aoMostrar: () => reajustar(mapa) };
}
