// Mapa (Leaflet, servido localmente em vendor/leaflet). Os azulejos do mapa vem do OpenStreetMap e precisam de internet;
// sem internet o fundo fica liso e os pontos continuam aparecendo.
import { NIVEIS, formatarPercentual, raioDoNivel } from "./util.js";

const RECIFE = [-8.0476, -34.877];

export function criarMapa(elemento, { centro = RECIFE, zoom = 11 } = {}) {
  if (typeof L === "undefined") {
    elemento.textContent = "A biblioteca do mapa não carregou.";
    return null;
  }
  const mapa = L.map(elemento, { scrollWheelZoom: false }).setView(centro, zoom);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 18, attribution: "© OpenStreetMap" }).addTo(mapa);
  mapa.camada = L.layerGroup().addTo(mapa);
  return mapa;
}

/** bairros: [{bairro, nivel, probabilidade, lat, lon}] -> um circulo por bairro, na cor e no tamanho do nivel. */
export function desenharBairros(mapa, bairros, aoClicar) {
  if (!mapa) return 0;
  mapa.camada.clearLayers();
  const pontos = [];
  for (const b of bairros) {
    if (b.lat === null || b.lat === undefined || b.lon === null || b.lon === undefined) continue;
    const cor = NIVEIS[b.nivel].cor;
    const c = L.circleMarker([b.lat, b.lon], { radius: raioDoNivel(b.nivel), color: "#ffffff", weight: 1.5, fillColor: cor, fillOpacity: 0.85 });
    c.bindTooltip(`${b.bairro}: ${NIVEIS[b.nivel].nome} (${formatarPercentual(b.probabilidade, 3)})`);
    if (aoClicar) c.on("click", () => aoClicar(b.bairro));
    c.addTo(mapa.camada);
    pontos.push([b.lat, b.lon]);
  }
  if (pontos.length) mapa.fitBounds(pontos, { padding: [20, 20], maxZoom: 13 });
  return pontos.length;
}

export function marcarPonto(mapa, ponto, rotulo) {
  if (!mapa) return;
  mapa.camada.clearLayers();
  if (!ponto) return;
  L.circleMarker([ponto.lat, ponto.lon], { radius: 10, color: "#ffffff", weight: 2, fillColor: "#2f6fb0", fillOpacity: 0.95 }).bindTooltip(rotulo, { permanent: true, direction: "top" }).addTo(mapa.camada);
  mapa.setView([ponto.lat, ponto.lon], 13);
}

/** O mapa criado dentro de uma aba escondida fica com tamanho zero: avisa o Leaflet quando a aba aparece. */
export function reajustar(mapa) {
  if (mapa) setTimeout(() => mapa.invalidateSize(), 50);
}
