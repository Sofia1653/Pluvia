"""Alerta por e-mail quando o nivel da agua passa do limite configurado.

Usa SMTP com STARTTLS (Gmail por padrao, com senha de app). Sem ALERTA_EMAIL_USUARIO,
ALERTA_EMAIL_SENHA e ALERTA_EMAIL_DESTINO definidos, o alerta fica desligado e o coletor
funciona normalmente.
"""
import logging
import os
import smtplib
import threading
import time
from datetime import datetime
from email.message import EmailMessage

NOMES_NIVEL = ["Normal", "Atenção", "Alerta", "Crítico"]


def nivel_risco(distancia_cm, altura_cm, limites_pct=(25, 50, 75)):
    """Mesma regra do dashboard: 0 Normal, 1 Atencao, 2 Alerta, 3 Critico."""
    nivel_cm = max(0.0, altura_cm - distancia_cm)
    pct = 100 * nivel_cm / altura_cm if altura_cm > 0 else 0
    return sum(pct >= limite for limite in limites_pct), nivel_cm, pct


class AlertaEmail:
    def __init__(self, usuario=None, senha=None, destinos=(), altura_cm=30.0, nivel_minimo=2,
                 confirmacoes=2, confirmacoes_normal=5, intervalo_s=600, servidor="smtp.gmail.com", porta=587,
                 link_dashboard="", enviar=None, relogio=time.monotonic):
        self.usuario = usuario
        self.senha = senha
        self.destinos = [d.strip() for d in destinos if d.strip()]
        self.altura_cm = altura_cm
        self.nivel_minimo = nivel_minimo
        self.confirmacoes = max(1, confirmacoes)
        self.confirmacoes_normal = max(1, confirmacoes_normal)
        self.intervalo_s = intervalo_s
        self.servidor = servidor
        self.porta = porta
        self.link_dashboard = link_dashboard
        self.enviar = enviar or self._enviar_em_segundo_plano
        self.relogio = relogio
        self.ativo = bool(usuario and senha and self.destinos)
        # Estado por sensor: leituras seguidas acima do limite, ultimo nivel avisado e horario do envio.
        self._seguidas = {}
        self._abaixo = {}
        self._avisado = {}
        self._ultimo_envio = {}

    @classmethod
    def do_ambiente(cls):
        return cls(
            usuario=os.environ.get("ALERTA_EMAIL_USUARIO"),
            # A senha de app do Google aparece em blocos ("abcd efgh ..."); os espacos nao fazem parte dela.
            senha=os.environ.get("ALERTA_EMAIL_SENHA", "").replace(" ", ""),
            destinos=os.environ.get("ALERTA_EMAIL_DESTINO", "").split(","),
            altura_cm=float(os.environ.get("PLUVIA_ALTURA_CM", "30")),
            nivel_minimo=int(os.environ.get("ALERTA_NIVEL_MINIMO", "2")),
            confirmacoes=int(os.environ.get("ALERTA_CONFIRMACOES", "2")),
            confirmacoes_normal=int(os.environ.get("ALERTA_CONFIRMACOES_NORMAL", "5")),
            intervalo_s=int(os.environ.get("ALERTA_INTERVALO_S", "600")),
            servidor=os.environ.get("ALERTA_SMTP_SERVIDOR", "smtp.gmail.com"),
            porta=int(os.environ.get("ALERTA_SMTP_PORTA", "587")),
            link_dashboard=os.environ.get("PLUVIA_DASHBOARD_URL", ""),
        )

    def processar(self, sensor_id, distancia_cm, altura_cm=None):
        """Avalia uma leitura valida e envia e-mail quando o nivel sobe ou volta ao normal.
        `altura_cm` e a altura cadastrada do sensor (tabela sensores); sem ela vale a do ambiente (PLUVIA_ALTURA_CM)."""
        if not self.ativo:
            return
        altura = altura_cm if altura_cm and altura_cm > 0 else self.altura_cm
        nivel, nivel_cm, pct = nivel_risco(distancia_cm, altura)
        avisado = self._avisado.get(sensor_id, 0)

        if nivel < self.nivel_minimo:
            self._seguidas[sensor_id] = 0
            self._abaixo[sensor_id] = self._abaixo.get(sensor_id, 0) + 1
            # Com a leitura oscilando perto do limite, so avisa a normalizacao depois de varias leituras
            # seguidas abaixo dele (5 x 2 s por padrao); assim nao chegam e-mails de alerta e normal alternados.
            if avisado and self._abaixo[sensor_id] >= self.confirmacoes_normal:
                self._avisado[sensor_id] = 0
                self._ultimo_envio.pop(sensor_id, None)
                self.enviar(*self._mensagem(sensor_id, nivel, nivel_cm, pct, altura, normalizou=True))
            return

        self._abaixo[sensor_id] = 0
        # Uma leitura isolada (eco falso, mao na frente do sensor) nao dispara o alerta.
        self._seguidas[sensor_id] = self._seguidas.get(sensor_id, 0) + 1
        if self._seguidas[sensor_id] < self.confirmacoes:
            return
        agora = self.relogio()
        repetir = agora - self._ultimo_envio.get(sensor_id, float("-inf")) >= self.intervalo_s
        # Avisa quando o nivel sobe de faixa; enquanto continuar alto, repete a cada intervalo_s.
        if nivel > avisado or repetir:
            self._avisado[sensor_id] = max(nivel, avisado)
            self._ultimo_envio[sensor_id] = agora
            self.enviar(*self._mensagem(sensor_id, nivel, nivel_cm, pct, altura))

    def _mensagem(self, sensor_id, nivel, nivel_cm, pct, altura_cm, normalizou=False):
        horario = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        if normalizou:
            assunto = f"[PLUVIA] {sensor_id}: nível voltou para {NOMES_NIVEL[nivel]}"
            abertura = f"O nível da água no ponto {sensor_id} baixou e saiu da faixa de alerta."
        else:
            assunto = f"[PLUVIA] {NOMES_NIVEL[nivel]}: nível da água subiu em {sensor_id}"
            abertura = f"O ponto {sensor_id} entrou na faixa {NOMES_NIVEL[nivel]}."
        corpo = (
            f"{abertura}\n\n"
            f"Nível da água: {nivel_cm:.1f} cm ({pct:.0f}% da altura de {altura_cm:.0f} cm)\n"
            f"Situação: {NOMES_NIVEL[nivel]}\n"
            f"Horário da leitura: {horario}\n"
        )
        if self.link_dashboard:
            corpo += f"\nDashboard: {self.link_dashboard}\n"
        corpo += "\nMensagem automática do PLUVIA."
        return assunto, corpo

    def _enviar_em_segundo_plano(self, assunto, corpo):
        # O SMTP pode levar alguns segundos; em outra thread o coletor continua recebendo leituras.
        threading.Thread(target=self._enviar_smtp, args=(assunto, corpo), daemon=True).start()

    def _enviar_smtp(self, assunto, corpo):
        msg = EmailMessage()
        msg["Subject"] = assunto
        msg["From"] = self.usuario
        msg["To"] = ", ".join(self.destinos)
        msg.set_content(corpo)
        try:
            with smtplib.SMTP(self.servidor, self.porta, timeout=15) as smtp:
                smtp.starttls()
                smtp.login(self.usuario, self.senha)
                smtp.send_message(msg)
            print(f"Alerta enviado por e-mail: {assunto}")
        except (OSError, smtplib.SMTPException) as erro:
            logging.warning("Falha ao enviar alerta por e-mail: %s", erro)
