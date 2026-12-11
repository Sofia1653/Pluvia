// Testes das funcoes puras do front-end. Rodar na raiz do repositorio:  node --test tests/frontend/
import test from "node:test";
import assert from "node:assert/strict";
import * as u from "../../frontend/js/util.js";

test("rotulos dos niveis seguem os mesmos nomes do modelo e da API", () => {
  assert.deepEqual([0, 1, 2, 3].map(u.nomeNivel), ["Normal", "Atenção", "Alerta", "Crítico"]);
  assert.equal(u.rotuloNivel(2), "🟠 Alerta");
  assert.equal(u.rotuloNivel(null), "—");
  assert.equal(u.rotuloNivel(undefined), "—");
});

test("duracao legivel, igual ao painel antigo", () => {
  assert.deepEqual([0, 59, 60, 125, 3600, 7500, 86400, 100000].map(u.formatarDuracao),
    ["0 s", "59 s", "1 min 0 s", "2 min 5 s", "1 h 0 min", "2 h 5 min", "1 d 0 h", "1 d 3 h"]);
  assert.equal(u.formatarDuracao(-5), "0 s");
});

test("numeros e percentuais em pt-BR", () => {
  assert.equal(u.formatarNumero(18.12), "18,1");
  assert.equal(u.formatarNumero(0.5, 3), "0,500");
  assert.equal(u.formatarNumero(null), "—");
  assert.equal(u.formatarNumero(NaN), "—");
  assert.equal(u.formatarPercentual(0.0123), "1,23%");
  assert.equal(u.formatarPercentual(0.475, 1), "47,5%");
  assert.equal(u.formatarPercentual(undefined), "—");
});

test("escapeHtml impede que texto do banco vire marcacao", () => {
  assert.equal(u.escapeHtml('<img src=x onerror="a()"> & \''), "&lt;img src=x onerror=&quot;a()&quot;&gt; &amp; &#39;");
  assert.equal(u.escapeHtml(null), "");
});

test("paraQuery ignora valores vazios e codifica o resto", () => {
  assert.equal(u.paraQuery({ a: 1, b: null, c: "", d: undefined, e: "x y" }), "?a=1&e=x+y");
  assert.equal(u.paraQuery({}), "");
  assert.equal(u.paraQuery(null), "");
  assert.equal(u.paraQuery({ zero: 0 }), "?zero=0");
});

test("limites precisam ser crescentes e ficar entre 0 e 100", () => {
  assert.equal(u.limitesValidos(25, 50, 75), true);
  assert.equal(u.limitesValidos(50, 50, 75), false);
  assert.equal(u.limitesValidos(60, 50, 75), false);
  assert.equal(u.limitesValidos(25, 50, 101), false);
  assert.equal(u.limitesValidos(25, NaN, 75), false);
});

test("datas: hoje em Recife nao depende do fuso do navegador", () => {
  assert.equal(u.hojeEmRecife(new Date("2026-12-08T02:30:00Z")), "2026-12-07");   // 23h30 em Recife ainda e dia 7
  assert.equal(u.hojeEmRecife(new Date("2026-12-08T03:30:00Z")), "2026-12-08");
  assert.equal(u.somarDias("2026-12-01", -6), "2026-11-25");
  assert.equal(u.somarDias("2026-12-31", 1), "2027-01-01");
  assert.equal(u.diaMes("2026-12-07"), "07/12");
  assert.equal(u.horarioRecife("2026-12-07T15:30:05Z"), "07/12 12:30:05");
  assert.equal(u.horarioRecife(null), "—");
});

test("marcas do eixo sao numeros redondos dentro do intervalo", () => {
  assert.deepEqual(u.marcasDoEixo(0, 30, 3), [0, 10, 20, 30]);
  assert.deepEqual(u.marcasDoEixo(0, 1, 5), [0, 0.2, 0.4, 0.6, 0.8, 1]);
  for (const [a, b] of [[0, 18.12], [0, 0.0057], [3, 97], [0, 1500]]) {
    const m = u.marcasDoEixo(a, b, 5);
    assert.ok(m.length >= 2 && m.every((v) => v >= a - 1e-9 && v <= b + 1e-9), `${a}-${b}: ${m}`);
  }
  assert.deepEqual(u.marcasDoEixo(5, 5), [5]);
});

test("escala linear e caminho da linha, com buracos nos dados", () => {
  const f = u.escalaLinear(0, 10, 0, 100);
  assert.equal(f(5), 50);
  assert.equal(u.escalaLinear(3, 3, 0, 100)(3), 0);
  const caminho = u.caminhoLinha([{ x: 0, y: 0 }, { x: 1, y: 1 }, { x: 2, y: null }, { x: 3, y: 3 }], (x) => x * 10, (y) => 100 - y * 10);
  assert.equal(caminho, "M0.0 100.0 L10.0 90.0 M30.0 70.0");           // o buraco interrompe a linha
  assert.equal(u.caminhoLinha([], (x) => x, (y) => y), "");
});

test("ponto mais proximo ignora pontos sem valor", () => {
  const pts = [{ x: 0, y: 1 }, { x: 5, y: null }, { x: 9, y: 2 }];
  assert.deepEqual(u.pontoMaisProximo(pts, 5), { x: 9, y: 2 });
  assert.equal(u.pontoMaisProximo([], 1), null);
});

test("contagem por nivel sempre devolve os quatro niveis", () => {
  assert.deepEqual(u.contagemPorNivel({ 1: 66, 3: 2 }), [{ nivel: 0, quantidade: 0 }, { nivel: 1, quantidade: 66 }, { nivel: 2, quantidade: 0 }, { nivel: 3, quantidade: 2 }]);
  assert.equal(u.contagemPorNivel(undefined).length, 4);
  assert.deepEqual([0, 1, 2, 3].map(u.raioDoNivel), [5, 7, 10, 14]);
});
