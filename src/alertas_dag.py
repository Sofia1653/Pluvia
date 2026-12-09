"""Aviso de falha das DAGs do Airflow (on_failure_callback): registra no log e, se houver e-mail configurado, envia.

Usa as mesmas variaveis do alerta de nivel do coletor (embarcado/alerta_email.py): ALERTA_EMAIL_USUARIO, ALERTA_EMAIL_SENHA,
ALERTA_EMAIL_DESTINO, ALERTA_SMTP_SERVIDOR e ALERTA_SMTP_PORTA. Sem elas, o aviso fica so no log.

O callback roda quando a tarefa falha de vez, depois de todas as retentativas. Uma API fora do ar derrubaria a ingestao a cada
15 min, entao ha um limite: no maximo um e-mail por DAG a cada ALERTA_DAG_INTERVALO_S (padrao 1 h).
Nunca levanta excecao: um erro ao avisar nao pode esconder a falha original.
"""
import json
import logging
import os
import smtplib
import time
from email.message import EmailMessage
from pathlib import Path

LOG = logging.getLogger("pluvia.alertas_dag")
ESTADO_PADRAO = "/opt/airflow/logs/alertas_dag_estado.json"


def _configuracao():
    return {
        "usuario": os.environ.get("ALERTA_EMAIL_USUARIO", ""),
        "senha": os.environ.get("ALERTA_EMAIL_SENHA", "").replace(" ", ""),     # a senha de app do Google vem em blocos
        "destinos": [d.strip() for d in os.environ.get("ALERTA_EMAIL_DESTINO", "").split(",") if d.strip()],
        "servidor": os.environ.get("ALERTA_SMTP_SERVIDOR", "smtp.gmail.com"),
        "porta": int(os.environ.get("ALERTA_SMTP_PORTA", "587")),
        "intervalo_s": int(os.environ.get("ALERTA_DAG_INTERVALO_S", "3600")),
        "estado": os.environ.get("ALERTA_DAG_ESTADO", ESTADO_PADRAO),
    }


def email_ligado(cfg=None):
    cfg = cfg or _configuracao()
    return bool(cfg["usuario"] and cfg["senha"] and cfg["destinos"])


def descrever(contexto):
    """(dag_id, task_id, run_id, tentativas, erro, link_do_log) de um contexto do Airflow, tolerante a campos ausentes."""
    ti = contexto.get("task_instance")
    dag = contexto.get("dag")
    return {
        "dag": getattr(dag, "dag_id", None) or getattr(ti, "dag_id", None) or "desconhecida",
        "tarefa": getattr(ti, "task_id", None) or "desconhecida",
        "execucao": contexto.get("run_id") or "desconhecida",
        "tentativas": getattr(ti, "try_number", None),
        "erro": str(contexto.get("exception") or "sem detalhe")[:600],
        "log": getattr(ti, "log_url", None),
    }


def montar_mensagem(contexto, link_dashboard=""):
    d = descrever(contexto)
    assunto = f"[PLUVIA] Falha na DAG {d['dag']} (tarefa {d['tarefa']})"
    linhas = [f"A tarefa {d['tarefa']} da DAG {d['dag']} falhou depois de todas as tentativas.", "",
              f"Execução: {d['execucao']}", f"Tentativas: {d['tentativas']}", f"Erro: {d['erro']}"]
    if d["log"]:
        linhas.append(f"Log: {d['log']}")
    if link_dashboard:
        linhas.append(f"Painel: {link_dashboard}")
    linhas += ["", "Enquanto a falha durar, as previsões e os dados de campo deixam de ser atualizados."]
    return assunto, "\n".join(linhas)


def _ler_estado(cfg):
    caminho = Path(cfg["estado"])
    try:
        return json.loads(caminho.read_text(encoding="utf-8")) if caminho.exists() else {}
    except (OSError, ValueError):
        return {}


def _pode_enviar(dag, cfg, agora):
    """True se esta DAG nao avisou dentro do intervalo. So consulta: o envio e registrado depois, se der certo."""
    ultimo = _ler_estado(cfg).get(dag)                   # None = esta DAG nunca avisou
    return ultimo is None or agora - ultimo >= cfg["intervalo_s"]


def _registrar_envio(dag, cfg, agora):
    """Grava o horario do aviso enviado. Chamado so depois do envio: um SMTP que falhou nao bloqueia o proximo aviso."""
    caminho = Path(cfg["estado"])
    ultimos = _ler_estado(cfg)
    ultimos[dag] = agora
    try:
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(json.dumps(ultimos), encoding="utf-8")
    except OSError:
        LOG.warning("nao foi possivel gravar o estado dos avisos em %s", caminho)


def _enviar_smtp(cfg, assunto, corpo):
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = assunto, cfg["usuario"], ", ".join(cfg["destinos"])
    msg.set_content(corpo)
    with smtplib.SMTP(cfg["servidor"], cfg["porta"], timeout=15) as smtp:
        smtp.starttls()
        smtp.login(cfg["usuario"], cfg["senha"])
        smtp.send_message(msg)


def notificar_falha(contexto, enviar=None, agora=None):
    """on_failure_callback. Devolve 'enviado', 'limitado' (ja avisou ha pouco), 'sem_email' ou 'erro'."""
    try:
        cfg = _configuracao()
        assunto, corpo = montar_mensagem(contexto, os.environ.get("PLUVIA_DASHBOARD_URL", ""))
        LOG.error("%s | %s", assunto, corpo.replace("\n", " | "))
        if not email_ligado(cfg):
            return "sem_email"
        dag = descrever(contexto)["dag"]
        agora = agora if agora is not None else time.time()
        if not _pode_enviar(dag, cfg, agora):
            return "limitado"
        (enviar or (lambda a, c: _enviar_smtp(cfg, a, c)))(assunto, corpo)
        _registrar_envio(dag, cfg, agora)
        return "enviado"
    except Exception:                                    # nunca esconder a falha original
        LOG.exception("falha ao avisar sobre a falha da DAG")
        return "erro"
