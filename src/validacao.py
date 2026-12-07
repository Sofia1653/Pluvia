"""Validacao cruzada: confronta o que o modelo previu com o que o sensor e a foto mediram no mesmo dia.

O modelo estima a propensao a alagar a partir de chuva, mare e historico; o sensor mede o nivel da agua em UM ponto e a foto
mostra o mesmo ponto. Nao ha como o sensor treinar o modelo (nao ha historico), mas ele pode DESMENTI-LO: cada divergencia abaixo
e uma pista para calibrar os cortes de nivel, para investigar um sensor com defeito ou para registrar uma limitacao do modelo.

As marcas sao pistas, nao veredictos: o sensor cobre um ponto e o modelo, o bairro inteiro.
Funcoes puras, sem dependencias: rodam na DAG, no dashboard e nos testes.
"""

DIFERENCA_MINIMA = 2          # niveis de distancia para considerar que duas fontes divergem


def avaliar_dia(nivel_sensor, nivel_modelo, nivel_foto):
    """Marcas de um dia a partir do nivel maximo de cada fonte (None = fonte sem dado no dia).

    modelo_subestimou:      o sensor ficou 2 niveis (ou mais) acima do modelo.
    alarme_sem_confirmacao: o modelo previu Alerta ou Critico e o sensor ficou em Normal.
    foto_sensor_divergem:   foto e ultrassom ficaram 2 niveis (ou mais) distantes (um deles pode estar errado).
    Cada marca e None quando falta uma das duas fontes comparadas.
    """
    def diferenca(a, b):
        return None if a is None or b is None else a - b

    sensor_menos_modelo = diferenca(nivel_sensor, nivel_modelo)
    sensor_menos_foto = diferenca(nivel_sensor, nivel_foto)
    return {
        "modelo_subestimou": None if sensor_menos_modelo is None else sensor_menos_modelo >= DIFERENCA_MINIMA,
        "alarme_sem_confirmacao": None if sensor_menos_modelo is None else (nivel_modelo >= 2 and nivel_sensor == 0),
        "foto_sensor_divergem": None if sensor_menos_foto is None else abs(sensor_menos_foto) >= DIFERENCA_MINIMA,
    }


def explicar(marcas, nivel_sensor, nivel_modelo, nivel_foto):
    """Frases em portugues para cada marca ativa (o dashboard mostra essas frases)."""
    nomes = {0: "Normal", 1: "Atenção", 2: "Alerta", 3: "Crítico"}
    frases = []
    if marcas.get("modelo_subestimou"):
        frases.append(f"Modelo subestimou: previu {nomes[nivel_modelo]} e o sensor mediu {nomes[nivel_sensor]}.")
    if marcas.get("alarme_sem_confirmacao"):
        frases.append(f"Alarme sem confirmação: o modelo previu {nomes[nivel_modelo]} e o sensor ficou em Normal.")
    if marcas.get("foto_sensor_divergem"):
        frases.append(f"Foto e ultrassom divergem: a foto indica {nomes[nivel_foto]} e o sensor, {nomes[nivel_sensor]}. "
                      "Verifique o sensor (obstrução, mau posicionamento) e a câmera.")
    return frases
