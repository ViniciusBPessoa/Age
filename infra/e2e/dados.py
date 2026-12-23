"""Uma conta fictícia com um dia cheio, para o Pomodoro de verdade ler.

Roda por `infra/e2e-pomodoro.sh ligar`. Tudo entra pela API, como a pessoa
faria, e o acesso fica em arquivo: nada de token na tela.
"""

from __future__ import annotations

import os
import secrets
import shutil
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from pomodoro import POMO, Quem, pede_plano

SAIDA = Path("/saida")
SP = ZoneInfo("America/Sao_Paulo")
AGORA = datetime.now(SP).replace(second=0, microsecond=0)
HOJE = datetime.combine(AGORA.date(), time(), tzinfo=SP)
DIA = timedelta(days=1)


def principal() -> None:
    ana = Quem()
    acesso = {
        "email": f"ana-{secrets.token_hex(4)}@exemplo.com",
        "password": secrets.token_urlsafe(18),
    }
    ana.ok(
        "POST",
        "/auth/register",
        {**acesso, "name": "Ana (teste)", "timezone": SP.key},
    )

    def evento(titulo: str, de: datetime, ate: datetime, **mais: object) -> None:
        corpo = {"title": titulo, "start": de.isoformat(), "end": ate.isoformat()}
        ana.ok("POST", "/calendar/events", {**corpo, **mais})

    # As sessões vêm da conversa, como na vida real. A primeira passa para
    # daqui a pouco, para haver o que focar agora.
    plano = pede_plano(ana)
    ana.ok("POST", f"/plans/{plano['id']}/apply", {})
    blocos = ana.ok(
        "GET",
        "/calendar/events",
        start=HOJE.isoformat(),
        end=(HOJE + 30 * DIA).isoformat(),
    )["events"]
    primeiro = min(blocos, key=lambda b: b["start"])
    em_breve = AGORA + timedelta(minutes=10)
    ana.ok(
        "PATCH",
        f"/calendar/events/{primeiro['id']}",
        {
            "start": em_breve.isoformat(),
            "end": (em_breve + timedelta(hours=1)).isoformat(),
        },
    )

    evento("Dentista", HOJE + timedelta(hours=10), HOJE + timedelta(hours=10.5))
    evento("Aniversário da Bia", HOJE, HOJE + DIA, all_day=True)
    evento("Semana acadêmica", HOJE - DIA, HOJE + 2 * DIA, all_day=True)

    hoje = HOJE.date()
    for tarefa in (
        {"title": "Entregar a lista 3", "due_date": hoje.isoformat()},
        {
            "title": "Enviar o relatório",
            "due_at": (HOJE + timedelta(hours=18)).isoformat(),
            "estimated_min": 40,
        },
        {
            "title": "Renovar o livro (atrasada)",
            "due_date": (hoje - 3 * DIA).isoformat(),
        },
        {"title": "Sem prazo, não aparece no Pomodoro"},
    ):
        ana.ok("POST", "/tasks", tarefa)

    token = ana.ok("POST", "/pomodoro/connection")["token"]
    status, dia = Quem(token).pede(
        "GET",
        f"{POMO}/itens",
        inicio=HOJE.isoformat(),
        fim=(HOJE + DIA).isoformat(),
    )
    if status != 200:
        raise SystemExit(f"GET /itens: {status}")

    (SAIDA / "token.txt").write_text(token, encoding="ascii")
    shutil.copyfile(
        "/caddy/caddy/pki/authorities/local/root.crt", SAIDA / "autoridade.crt"
    )
    (SAIDA / "acesso.txt").write_text(
        f"{os.environ['AGE_POR_FORA']}\n{acesso['email']}\n{acesso['password']}\n",
        encoding="utf-8",
    )
    print(f"  conta fictícia pronta, com {len(dia['itens'])} itens hoje")


if __name__ == "__main__":
    principal()
