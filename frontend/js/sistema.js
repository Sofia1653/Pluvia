// Aba "Sistema": semaforo de cada servico, ultima mensagem do sensor e ultima execucao de cada DAG.
import { pegar } from "./api.js";
import { aviso, cartao, h, limpar, tabela } from "./dom.js";
import { formatarDuracao, horarioRecife } from "./util.js";

export function criarSistema(raiz, ctx) {
  const avisos = h("div", { "aria-live": "polite" });
  const corpo = h("div", { id: "sistema-corpo" });
  raiz.append(h("h2", {}, "Monitoramento do sistema"), avisos, corpo);

  async function atualizar() {
    limpar(avisos);
    try {
      desenhar(await pegar("/painel/sistema", {}, { timeoutMs: 20000 }));
    } catch (erro) {
      ctx.erro(avisos, erro);
    }
  }

  const luz = (ok) => (ok === null || ok === undefined ? "⚪" : ok ? "🟢" : "🔴");
  const estado = (ok) => (ok === null || ok === undefined ? "sem dados" : ok ? "ok" : "fora");

  function desenhar(d) {
    const u = d.ultima_mensagem;
    limpar(corpo);
    if (!u) corpo.append(aviso("info", "Nenhuma leitura de sensor no banco ainda."));
    else if (d.sensor_vivo === false) corpo.append(aviso("erro", `🔴 Nenhuma mensagem do sensor ${u.sensor_id} há ${formatarDuracao(u.idade_s)} (mais de 10 min). Verifique o sensor, o Wi-Fi, o broker e o coletor.`));
    corpo.append(h("div", { class: "grade-servicos", id: "servicos" },
      d.servicos.map((s) => h("div", { class: "servico", "data-servico": s.id },
        h("span", { class: "luz", "aria-hidden": "true" }, luz(s.ok)),
        h("div", {}, h("strong", {}, s.nome), h("span", {}, `${estado(s.ok)}`), h("br"), h("small", {}, s.detalhe))))));
    if (u) corpo.append(h("div", { class: "grade-kpis", style: "margin-top:14px" },
      cartao({ titulo: "Última mensagem recebida", valor: `há ${formatarDuracao(u.idade_s)}`, ajuda: `sensor ${u.sensor_id} · ${horarioRecife(u.ts_utc)}` })));

    corpo.append(h("h2", {}, "DAGs do Airflow"));
    if (d.dags.length) {
      corpo.append(tabela(["DAG", "Ativa", "Última execução", "Último sucesso"],
        d.dags.map((g) => [g.dag, g.pausada === null ? "—" : g.pausada ? "⏸️ pausada" : "▶️ ativa", g.ultimo_estado || "nunca rodou",
          g.idade_sucesso_s === null ? "—" : `há ${formatarDuracao(g.idade_sucesso_s)}`])));
    }
    for (const a of d.avisos) corpo.append(aviso("atencao", a));
    corpo.append(h("p", { class: "nota" }, `Estado de ${horarioRecife(d.gerado_em)}. “Coletor e sensor” aparecem juntos: sem um health do coletor não dá para distinguir um do outro.`));
  }

  return { atualizar };
}
