"""Envio de e-mail.

Uma função, `send_email`, e dois destinos escolhidos pela configuração:

- **SMTP**, quando `SMTP_HOST` existe. `smtplib` da biblioteca padrão,
  rodando numa thread para não travar o loop: o envio é raro (só o
  reset de senha, por ora) e não justifica dependência nova.
- **Log**, quando não existe. Em desenvolvimento o corpo inteiro vai
  para o log, para dar para testar o fluxo sem servidor de e-mail. Em
  produção só o aviso de que nada saiu: o corpo do reset carrega um
  link que vale como senha, e log não é lugar de credencial.

`send_email` nunca levanta exceção. Quem chama é uma tarefa em segundo
plano, depois de a resposta já ter saído: não há a quem devolver o
erro, e uma exceção ali só sujaria o log do servidor HTTP. A falha é
registrada e engolida.
"""

from __future__ import annotations

import asyncio
import logging
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage

from age_contracts.logs import descreve

from app.core.config import get_settings

log = logging.getLogger("core-api.email")

_TIMEOUT_SECONDS = 15


@dataclass(frozen=True)
class Email:
    to: str
    subject: str
    body: str


def _send_smtp(email: Email) -> None:
    s = get_settings()
    msg = EmailMessage()
    msg["From"] = s.smtp_from
    msg["To"] = email.to
    msg["Subject"] = email.subject
    msg.set_content(email.body)

    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=_TIMEOUT_SECONDS) as smtp:
        if s.smtp_starttls:
            smtp.starttls(context=ssl.create_default_context())
        if s.smtp_user:
            smtp.login(s.smtp_user, s.smtp_password)
        smtp.send_message(msg)


async def send_email(email: Email) -> bool:
    """Envia, ou registra no log. Devolve se saiu de fato por SMTP."""
    s = get_settings()
    if not s.smtp_host:
        if s.is_production:
            log.warning(
                "e-mail NAO enviado: SMTP_HOST vazio em producao (assunto=%r)",
                email.subject,
            )
        else:
            # Nem no dev o corpo vai para o log: o link de reset é uma
            # senha temporária. O compose de dev já traz o Mailpit.
            log.warning(
                "e-mail NAO enviado: SMTP_HOST vazio (assunto=%r). Suba o "
                "Mailpit do compose para ver os e-mails do dev.",
                email.subject,
            )
        return False

    try:
        await asyncio.to_thread(_send_smtp, email)
    except (OSError, smtplib.SMTPException) as exc:
        # Sem o destinatário no log de erro: o e-mail de quem pediu reset
        # é dado pessoal, e o erro de SMTP não depende de quem é.
        log.error(
            "falha ao enviar e-mail assunto=%r: %s", email.subject, descreve(exc)
        )
        return False
    return True
