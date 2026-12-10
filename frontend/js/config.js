// Configuracao do ponto (altura do sensor e limites de nivel), guardada no navegador.
import { limitesValidos } from "./util.js";

const CHAVE = "pluvia.config.v1";
export const PADRAO = { altura: null, atencao: 25, alerta: 50, critico: 75, sensor: null };

export function lerConfig() {
  try {
    const salvo = JSON.parse(localStorage.getItem(CHAVE) || "{}");
    const cfg = { ...PADRAO, ...salvo };
    return limitesValidos(cfg.atencao, cfg.alerta, cfg.critico) ? cfg : { ...cfg, atencao: PADRAO.atencao, alerta: PADRAO.alerta, critico: PADRAO.critico };
  } catch (_) {
    return { ...PADRAO };
  }
}

export function salvarConfig(parcial) {
  const cfg = { ...lerConfig(), ...parcial };
  try {
    localStorage.setItem(CHAVE, JSON.stringify(cfg));
  } catch (_) { /* armazenamento bloqueado: a configuracao vale so ate recarregar */ }
  return cfg;
}

/** Parametros de consulta que a API entende: altura em branco = usar a cadastrada para o sensor. */
export function parametrosDeLimites(cfg) {
  return { altura_cm: cfg.altura, atencao_pct: cfg.atencao, alerta_pct: cfg.alerta, critico_pct: cfg.critico };
}
