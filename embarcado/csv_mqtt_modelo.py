"""Envia parte do CSV do dataset ao modelo de risco pelo MQTT e mostra as previsoes.

Dois papeis, cada um num processo:

  ponte   assina pluvia/modelo/entrada, chama POST /previsao/lote da API (que carrega o modelo do MLflow)
          e publica a resposta em pluvia/modelo/saida. Fica rodando (no Docker: servico ponte-modelo).
  enviar  le um recorte do CSV (linhas, bairro, periodo, so dias com alagamento), publica em lotes em
          pluvia/modelo/entrada, espera as respostas e compara a previsao com o que aconteceu (alagou_estrito).

Contrato MQTT (JSON UTF-8, QoS 1):
  pluvia/modelo/entrada  {"lote_id": "...", "cenario_modelo": "A"|"B", "linhas": [{"bairro": ..., "data": ..., <variaveis>}]}
  pluvia/modelo/saida    {"lote_id": "...", "modelo": ..., "versao": ..., "resultados": [{"bairro", "data", "probabilidade",
                          "nivel_risco"}]}  ou  {"lote_id": "...", "erro": "..."}

As colunas de rotulo (alagou_*) nunca sao enviadas: ficam so no lado de quem envia, para a comparacao.
Exemplo:
  python embarcado/csv_mqtt_modelo.py ponte --api http://127.0.0.1:8000
  python embarcado/csv_mqtt_modelo.py enviar --bairro Afogados --de 2019-06-01 --ate 2019-06-30
"""
import argparse
import csv
import json
import math
import os
import queue
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import paho.mqtt.client as mqtt

TOPICO_ENTRADA = "pluvia/modelo/entrada"
TOPICO_SAIDA = "pluvia/modelo/saida"
CSV_PADRAO = Path(__file__).resolve().parent.parent / "csv" / "dataset_ml_bairro_dia_completo.csv"
LIMITE_LOTE = 500                      # igual a LIMITE_LOTE de applications/api/main.py
# id fixo + sessao persistente: o broker guarda os lotes (QoS 1) que chegam enquanto a ponte reinicia e os entrega quando
# ela volta. Rode uma ponte so: duas com o mesmo id derrubam uma a outra.
ID_PONTE = os.environ.get("PLUVIA_ID_PONTE", "pluvia-ponte-modelo")
ROTULO = "alagou_estrito"
NOMES_NIVEL = ("Normal", "Atencao", "Alerta", "Critico")
TEXTO = {"bairro", "data"}             # o resto do CSV e numerico (ou vazio = ausente)


# ---------------------------------------------------------------- leitura do CSV

def _valor(coluna, texto):
    """Texto do CSV -> valor JSON: vazio vira None (o modelo trata ausentes), numero vira float."""
    if coluna in TEXTO:
        return texto
    texto = texto.strip()
    if texto == "" or texto.lower() in ("nan", "na", "null", "none"):
        return None
    try:
        numero = float(texto)
    except ValueError:
        return texto                   # a API recusa com 422 e diz qual coluna
    return numero if math.isfinite(numero) else None


def ler_csv(caminho, inicio=0, quantidade=20, bairro=None, de=None, ate=None, so_alagou=False):
    """Linhas do recorte pedido, ja convertidas. `inicio` pula as N primeiras que passam no filtro; quantidade 0 = todas."""
    escolhidas, pulos = [], 0
    with open(caminho, newline="", encoding="utf-8") as arquivo:
        for bruta in csv.DictReader(arquivo):
            if bairro and bruta.get("bairro", "").strip().lower() != bairro.strip().lower():
                continue
            data = bruta.get("data", "")[:10]
            if (de and data < de) or (ate and data > ate):
                continue
            if so_alagou and _valor(ROTULO, bruta.get(ROTULO, "")) != 1:
                continue
            if pulos < inicio:
                pulos += 1
                continue
            escolhidas.append({c: _valor(c, v) for c, v in bruta.items()})
            if quantidade and len(escolhidas) >= quantidade:
                break
    return escolhidas


def separar_rotulos(linha):
    """(linha sem as colunas alagou_*, valor real do rotulo ou None)."""
    entrada = {k: v for k, v in linha.items() if not k.startswith("alagou")}
    return entrada, linha.get(ROTULO)


def em_lotes(itens, tamanho):
    for i in range(0, len(itens), tamanho):
        yield itens[i:i + tamanho]


# ---------------------------------------------------------------- ponte MQTT -> API

def chamar_api(api_url, linhas, cenario_modelo, timeout=60):
    """POST /previsao/lote. Devolve o JSON da API ou levanta RuntimeError com a mensagem dela."""
    corpo = json.dumps({"cenario_modelo": cenario_modelo, "linhas": linhas}, allow_nan=False).encode("utf-8")
    pedido = urllib.request.Request(f"{api_url.rstrip('/')}/previsao/lote", data=corpo,
                                    headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(pedido, timeout=timeout) as resposta:
            return json.loads(resposta.read().decode("utf-8"))
    except urllib.error.HTTPError as erro:
        detalhe = erro.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"API respondeu {erro.code}: {detalhe}") from erro
    except (urllib.error.URLError, TimeoutError, OSError) as erro:
        raise RuntimeError(f"API fora do ar: {erro}") from erro


def processar_lote(payload, prever):
    """Mensagem de entrada (bytes) -> resposta (dict). `prever(linhas, cenario)` chama o modelo. Nunca levanta."""
    lote_id = None
    try:
        pedido = json.loads(payload.decode("utf-8"))
        if not isinstance(pedido, dict):
            raise ValueError("o payload deve ser um objeto JSON")
        lote_id = pedido.get("lote_id")
        linhas = pedido.get("linhas")
        cenario = pedido.get("cenario_modelo", "B")
        if cenario not in ("A", "B"):
            raise ValueError("cenario_modelo deve ser A ou B")
        if not isinstance(linhas, list) or not linhas or not all(isinstance(l, dict) for l in linhas):
            raise ValueError("linhas deve ser uma lista nao vazia de objetos")
        if len(linhas) > LIMITE_LOTE:
            raise ValueError(f"no maximo {LIMITE_LOTE} linhas por lote")
        resposta = prever(linhas, cenario)
        resultados = resposta["resultados"]
        if len(resultados) != len(linhas):
            raise RuntimeError(f"modelo devolveu {len(resultados)} resultados para {len(linhas)} linhas")
        for linha, resultado in zip(linhas, resultados):
            resultado["data"] = linha.get("data")
        return {"lote_id": lote_id, "cenario_modelo": cenario, "modelo": resposta.get("modelo"),
                "versao": resposta.get("versao"), "resultados": resultados}
    except Exception as erro:          # a ponte nao pode cair por causa de um lote ruim
        return {"lote_id": lote_id, "erro": f"{erro.__class__.__name__}: {erro}"}


def criar_cliente_ponte(client_id=ID_PONTE):
    return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id, clean_session=False)


def rodar_ponte(args):
    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code != 0:
            print("Conexao MQTT recusada:", reason_code, flush=True)
            return
        client.subscribe(TOPICO_ENTRADA, qos=1)
        print(f"Ponte pronta: {TOPICO_ENTRADA} -> {args.api}/previsao/lote -> {TOPICO_SAIDA}", flush=True)

    # a chamada a API pode demorar (carregar o modelo): roda fora da thread de rede do paho
    pendentes = queue.Queue()

    def on_message(client, userdata, msg):
        pendentes.put(msg.payload)

    client = criar_cliente_ponte()
    client.on_connect = on_connect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.connect_async(args.broker, args.porta)
    client.loop_start()
    try:
        while True:
            payload = pendentes.get()
            resposta = processar_lote(payload, lambda linhas, cenario: chamar_api(args.api, linhas, cenario))
            client.publish(TOPICO_SAIDA, json.dumps(resposta, allow_nan=False), qos=1)
            if "erro" in resposta:
                print(f"Lote {resposta['lote_id']}: erro - {resposta['erro']}", flush=True)
            else:
                print(f"Lote {resposta['lote_id']}: {len(resposta['resultados'])} previsoes "
                      f"({resposta['modelo']} v{resposta['versao']})", flush=True)
    except KeyboardInterrupt:
        print("\nPonte encerrada.")
    finally:
        client.loop_stop()
        client.disconnect()


# ---------------------------------------------------------------- envio do CSV

def resumo(pares):
    """pares = [(nivel_previsto, alagou_real)]. Conta acertos tratando nivel >= 1 como 'previu alagamento'."""
    validos = [(n, r) for n, r in pares if r is not None]
    vp = sum(1 for n, r in validos if n >= 1 and r == 1)
    fp = sum(1 for n, r in validos if n >= 1 and r == 0)
    fn = sum(1 for n, r in validos if n == 0 and r == 1)
    vn = sum(1 for n, r in validos if n == 0 and r == 0)
    return {"comparadas": len(validos), "vp": vp, "fp": fp, "fn": fn, "vn": vn}


def rodar_envio(args):
    try:
        linhas = ler_csv(args.csv, args.inicio, args.quantidade, args.bairro, args.de, args.ate, args.so_alagou)
    except FileNotFoundError:
        sys.exit(f"CSV nao encontrado: {args.csv} (coloque o dataset em csv/ ou use --csv)")
    if not linhas:
        sys.exit("Nenhuma linha do CSV passou no filtro.")

    entradas, reais = zip(*(separar_rotulos(l) for l in linhas))
    lotes = {}
    for lote in em_lotes(list(range(len(entradas))), args.lote):
        lotes[uuid.uuid4().hex[:12]] = lote

    respostas, inscrito = {}, threading.Event()
    tudo_chegou = threading.Event()

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code == 0:
            client.subscribe(TOPICO_SAIDA, qos=1)

    def on_subscribe(client, userdata, mid, reasons, properties):
        if all(not r.is_failure for r in reasons):
            inscrito.set()

    def on_message(client, userdata, msg):
        try:
            resposta = json.loads(msg.payload.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return
        if isinstance(resposta, dict) and resposta.get("lote_id") in lotes:
            respostas[resposta["lote_id"]] = resposta
            if len(respostas) == len(lotes):
                tudo_chegou.set()

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_message = on_message
    try:
        client.connect(args.broker, args.porta, 60)
    except OSError as erro:
        sys.exit(f"Nao foi possivel conectar ao broker {args.broker}:{args.porta}: {erro}")
    client.loop_start()
    try:
        if not inscrito.wait(10):
            sys.exit(f"O broker nao confirmou a assinatura de {TOPICO_SAIDA}")
        for lote_id, indices in lotes.items():
            corpo = {"lote_id": lote_id, "cenario_modelo": args.cenario, "linhas": [entradas[i] for i in indices]}
            info = client.publish(TOPICO_ENTRADA, json.dumps(corpo, allow_nan=False), qos=1)
            info.wait_for_publish(timeout=10)
            if not info.is_published():
                sys.exit("Nao foi possivel publicar o lote no broker")
            print(f"Lote {lote_id} publicado: {len(indices)} linhas", flush=True)
        if not tudo_chegou.wait(args.espera):
            print(f"Aviso: {len(lotes) - len(respostas)} lote(s) sem resposta em {args.espera:.0f}s "
                  "(a ponte esta rodando? veja `csv_mqtt_modelo.py ponte`).", file=sys.stderr)
    finally:
        client.loop_stop()
        client.disconnect()

    pares, erros = [], 0
    print(f"\n{'bairro':<28} {'data':<10} {'prob':>7}  {'nivel previsto':<14} alagou?")
    for lote_id, indices in lotes.items():
        resposta = respostas.get(lote_id)
        if resposta is None or "erro" in resposta:
            erros += 1
            if resposta is not None:
                print(f"Lote {lote_id}: {resposta['erro']}", file=sys.stderr)
            continue
        for i, resultado in zip(indices, resposta["resultados"]):
            real = reais[i]
            nivel = resultado["nivel_risco"]
            pares.append((nivel, None if real is None else int(real)))
            real_txt = "-" if real is None else ("sim" if real == 1 else "nao")
            print(f"{resultado['bairro'][:28]:<28} {str(resultado.get('data'))[:10]:<10} "
                  f"{resultado['probabilidade']:>7.4f}  {nivel} {NOMES_NIVEL[nivel]:<12} {real_txt}")

    r = resumo(pares)
    print(f"\n{len(pares)} previsoes recebidas; {erros} lote(s) com erro ou sem resposta.")
    if r["comparadas"]:
        print(f"Comparando nivel >= 1 com {ROTULO}: {r['vp']} alagamentos previstos, {r['fn']} perdidos, "
              f"{r['fp']} alarmes sem alagamento, {r['vn']} dias normais acertados.")
    return 0 if erros == 0 else 1


# ---------------------------------------------------------------- linha de comando

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--broker", default=os.environ.get("PLUVIA_BROKER", "127.0.0.1"))
    parser.add_argument("--porta", type=int, default=int(os.environ.get("PLUVIA_BROKER_PORTA", "1883")))
    sub = parser.add_subparsers(dest="papel", required=True)

    ponte = sub.add_parser("ponte", help="Assina a entrada, chama o modelo pela API e publica a saida")
    ponte.add_argument("--api", default=os.environ.get("PLUVIA_API_URL", "http://127.0.0.1:8000"))

    enviar = sub.add_parser("enviar", help="Publica um recorte do CSV e mostra as previsoes")
    enviar.add_argument("--csv", type=Path, default=Path(os.environ.get("PLUVIA_CSV", CSV_PADRAO)))
    enviar.add_argument("--inicio", type=int, default=0, help="Pula as N primeiras linhas que passam no filtro")
    enviar.add_argument("--quantidade", type=int, default=20, help="Linhas a enviar; 0 = todas do filtro")
    enviar.add_argument("--bairro", help="So este bairro (sem diferenciar maiusculas)")
    enviar.add_argument("--de", help="Data inicial AAAA-MM-DD")
    enviar.add_argument("--ate", help="Data final AAAA-MM-DD")
    enviar.add_argument("--so-alagou", action="store_true", help=f"So dias com {ROTULO} = 1")
    enviar.add_argument("--cenario", choices=("A", "B"), default="A",
                        help="A usa a chuva do dia (o CSV historico tem); B so os acumulados")
    enviar.add_argument("--lote", type=int, default=100, help=f"Linhas por mensagem MQTT (1 a {LIMITE_LOTE})")
    enviar.add_argument("--espera", type=float, default=60.0, help="Segundos esperando as respostas")

    args = parser.parse_args(argv)
    if args.papel == "ponte":
        return rodar_ponte(args)
    if args.inicio < 0 or args.quantidade < 0 or not 1 <= args.lote <= LIMITE_LOTE or args.espera <= 0:
        parser.error(f"inicio e quantidade >= 0, lote entre 1 e {LIMITE_LOTE}, espera positiva")
    return rodar_envio(args)


if __name__ == "__main__":
    sys.exit(main())
