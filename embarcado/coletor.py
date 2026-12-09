import json
import logging
import math
import os
import time
from datetime import datetime
from pathlib import Path

import paho.mqtt.client as mqtt
import psycopg

from alerta_email import AlertaEmail

TOPICO = "pluvia/+/leituras"
TOPICO_CAMERA = "pluvia/+/camera"
PASTA_IMAGENS = Path(__file__).resolve().parent.parent / "data" / "imagens"
DB_URL = os.environ.get("PLUVIA_DB_URL")
# IP do computador que roda o Mosquitto no Docker (o mesmo MQTT_BROKER do secrets.h).
# Nao use 127.0.0.1/localhost: num PC com Mosquitto instalado no Windows,
# o coletor conecta nesse outro broker e nao recebe nada da ESP.
# Para trocar sem editar o arquivo: defina a variavel de ambiente PLUVIA_BROKER.
BROKER = os.environ.get("PLUVIA_BROKER", "192.168.100.10")
PORTA = int(os.environ.get("PLUVIA_BROKER_PORTA", "1883"))
ALERTA = AlertaEmail.do_ambiente()


def _altura_padrao_cm():
    """Altura de montagem usada quando o sensor nao tem altura propria em `sensores`."""
    try:
        altura = float(os.environ["PLUVIA_ALTURA_CM"])
    except (KeyError, ValueError):
        return None
    return altura if altura > 0 else None


# Alturas cadastradas em `sensores`, para o alerta por e-mail usar a mesma altura do banco e da API. O alerta roda antes
# do banco (ver on_message), entao a tabela e lida no maximo a cada ALTURAS_TTL_S e, se o banco cair, vale a ultima lida.
ALTURAS_TTL_S = 300
_alturas = {"por_id": {}, "por_alias": {}, "lido_em": None}


def altura_do_sensor(sensor_id, agora=None):
    """Altura de montagem cadastrada do sensor (pelo sensor_id ou pelo alias do topico), ou None se nao houver."""
    agora = time.monotonic() if agora is None else agora
    if _alturas["lido_em"] is None or agora - _alturas["lido_em"] >= ALTURAS_TTL_S:
        _alturas["lido_em"] = agora                      # mesmo se falhar: nao tentar o banco a cada leitura
        try:
            with psycopg.connect(DB_URL, connect_timeout=3) as conn:
                linhas = conn.execute(
                    "SELECT sensor_id, alias_topico, altura_montagem_cm FROM sensores WHERE altura_montagem_cm > 0"
                ).fetchall()
            _alturas["por_id"] = {s: a for s, _, a in linhas}
            _alturas["por_alias"] = {al: a for _, al, a in linhas if al}
        except psycopg.Error as erro:
            logging.warning("Nao foi possivel ler as alturas dos sensores (vale a ultima lida): %s", erro)
    altura = _alturas["por_id"].get(sensor_id, _alturas["por_alias"].get(sensor_id))
    return float(altura) if altura is not None else None


# O JSON usa PLUVIA_01 e o topico usa sensor01: a tabela `sensores` casa os dois (sensor_id ou alias_topico)
# e o id canonico (sensor_id) e o que fica gravado. Sensor nao cadastrado continua sendo gravado, com o id
# recebido, sem bairro. nivel_agua_cm = altura - distancia (minimo 0); NULL se a altura nao for conhecida.
SQL_LEITURA = """
    INSERT INTO leituras_sensor (sensor_id, distancia_cm, unidade_id, nivel_agua_cm)
    SELECT COALESCE(s.sensor_id, %(sensor)s), %(distancia)s, s.unidade_id,
           CASE WHEN COALESCE(s.altura_montagem_cm, %(altura)s::real) IS NULL THEN NULL
                ELSE GREATEST(COALESCE(s.altura_montagem_cm, %(altura)s::real) - %(distancia)s, 0) END
    FROM (SELECT 1) AS base
    LEFT JOIN sensores s ON s.sensor_id = %(sensor)s OR s.alias_topico = %(sensor)s
    ORDER BY (s.sensor_id = %(sensor)s) DESC NULLS LAST
    LIMIT 1
"""
SQL_FOTO = """
    INSERT INTO fotos_sensor (sensor_id, caminho, bytes)
    SELECT COALESCE(s.sensor_id, %(sensor)s), %(caminho)s, %(bytes)s
    FROM (SELECT 1) AS base
    LEFT JOIN sensores s ON s.sensor_id = %(sensor)s OR s.alias_topico = %(sensor)s
    ORDER BY (s.sensor_id = %(sensor)s) DESC NULLS LAST
    LIMIT 1
"""


def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code != 0:
        print("Conexao MQTT recusada:", reason_code)
        return
    print("Conectado ao broker:", reason_code)
    resultado, _ = client.subscribe([(TOPICO, 0), (TOPICO_CAMERA, 0)])
    if resultado != mqtt.MQTT_ERR_SUCCESS:
        print("Falha ao solicitar assinatura:", mqtt.error_string(resultado))
    else:
        print(f"Assinaturas solicitadas: {TOPICO} e {TOPICO_CAMERA}.")


def on_connect_fail(client, userdata):
    print(f"Nao foi possivel conectar a {BROKER}:{PORTA}. Tentando novamente.")


def on_disconnect(client, userdata, disconnect_flags, reason_code, properties):
    if reason_code != 0:
        logging.warning("Conexao MQTT interrompida (%s); tentando reconectar", reason_code)


def on_message(client, userdata, msg):
    if mqtt.topic_matches_sub(TOPICO_CAMERA, msg.topic):
        salvar_imagem(msg)
        return
    try:
        dados = json.loads(msg.payload.decode("utf-8"))
        if not isinstance(dados, dict):
            raise ValueError("o payload deve ser um objeto JSON")
        sensor_id = dados.get("sensor_id")
        distancia = dados.get("distancia_cm")
        if not isinstance(sensor_id, str) or not sensor_id.strip():
            raise ValueError("sensor_id deve ser um texto nao vazio")
        if (
            isinstance(distancia, bool)
            or not isinstance(distancia, (int, float))
            or not 2 <= distancia <= 400
            or not math.isfinite(distancia)
        ):
            raise ValueError("distancia_cm deve ser um numero entre 2 e 400")
    except (UnicodeDecodeError, ValueError) as erro:
        print(f"Mensagem ignorada em {msg.topic}: {erro}")
        return

    # O alerta vem antes do banco: se o PostgreSQL cair, o aviso por e-mail continua saindo.
    if ALERTA.ativo:
        ALERTA.processar(sensor_id, distancia, altura_do_sensor(sensor_id))

    try:
        with psycopg.connect(DB_URL, connect_timeout=3) as conn:
            conn.execute(
                SQL_LEITURA,
                {"sensor": sensor_id, "distancia": distancia, "altura": _altura_padrao_cm()},
            )
    except psycopg.Error as erro:
        logging.error("Erro ao salvar leitura no PostgreSQL: %s", erro)
        return
    print(datetime.now().isoformat(timespec="seconds"), dados)


def salvar_imagem(msg):
    # JPEG binario em topico proprio; nao tentar decodificar como JSON.
    if not msg.payload.startswith(b"\xff\xd8") or not msg.payload.endswith(b"\xff\xd9"):
        print(f"Imagem JPEG invalida em {msg.topic}")
        return
    if len(msg.payload) > 2 * 1024 * 1024:
        print("Imagem ignorada: limite de 2 MB excedido.")
        return
    sensor = msg.topic.split("/")[1]
    if not sensor or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for c in sensor):
        print("Identificador invalido no topico da camera.")
        return
    try:
        pasta = PASTA_IMAGENS / sensor
        pasta.mkdir(parents=True, exist_ok=True)
        destino = pasta / (datetime.now().strftime("%Y%m%d_%H%M%S_%f") + ".jpg")
        destino.write_bytes(msg.payload)
        print(f"Foto salva: {destino} ({len(msg.payload)} bytes)")
    except OSError as erro:
        print(f"Erro ao salvar foto: {erro}")
        return
    registrar_foto(sensor, destino, len(msg.payload))


def registrar_foto(sensor, destino, tamanho):
    """Registra a foto em fotos_sensor. O caminho e relativo a data/ para valer em qualquer container."""
    caminho = destino.relative_to(PASTA_IMAGENS.parent).as_posix()
    try:
        with psycopg.connect(DB_URL, connect_timeout=3) as conn:
            conn.execute(SQL_FOTO, {"sensor": sensor, "caminho": caminho, "bytes": tamanho})
    except psycopg.Error as erro:
        logging.error("Erro ao registrar foto no PostgreSQL (o arquivo foi salvo): %s", erro)


def main():
    logging.basicConfig(level=logging.WARNING)
    if not DB_URL:
        raise RuntimeError("Configure PLUVIA_DB_URL para conectar ao PostgreSQL")
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.enable_logger()
    client.on_connect = on_connect
    client.on_connect_fail = on_connect_fail
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    try:
        print(f"Conectando a {BROKER}:{PORTA}. Armazenamento: PostgreSQL")
        print("Alerta por e-mail:", f"ligado para {', '.join(ALERTA.destinos)}" if ALERTA.ativo else "desligado (configure ALERTA_EMAIL_* no .env)")
        client.connect_async(BROKER, PORTA)
        client.loop_forever(retry_first_connection=True)
    except KeyboardInterrupt:
        print("\nColetor encerrado.")
    finally:
        client.disconnect()


if __name__ == "__main__":
    main()
