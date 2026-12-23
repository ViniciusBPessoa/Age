"""Da conversa ao Pomodoro, por HTTPS, como a pessoa e o aplicativo fazem.

Quem fala como navegador usa cookie e `Origin`; quem fala como aplicativo,
só o Bearer. Roda por `infra/e2e-pomodoro.sh`.
"""

from __future__ import annotations

import http.cookiejar
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

AGE = os.environ.get("AGE_URL", "https://age.localhost")
POMO = "/api/integracoes/pomodoro/v1"
# O certificado é conferido de verdade, contra a autoridade local do Caddy.
TLS = ssl.create_default_context(cafile="/caddy/caddy/pki/authorities/local/root.crt")
AGORA = datetime.now(UTC)
MES = {"start": AGORA.isoformat(), "end": (AGORA + timedelta(days=30)).isoformat()}

falhas = 0


def confere(nome: str, valor: Any, esperado: Any) -> None:
    global falhas
    certo = valor == esperado
    falhas += not certo
    print(f"  {'✓' if certo else '✗'} {nome}" + ("" if certo else f": {valor!r}"))


class Quem:
    def __init__(self, token: str | None = None) -> None:
        self.token = token
        self.abre = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=TLS),
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
        )

    def pede(self, metodo: str, rota: str, corpo: Any = None, **query: str):
        """`(status, resposta)`."""
        url = AGE + rota + (f"?{urllib.parse.urlencode(query)}" if query else "")
        cabecalhos = {"Content-Type": "application/json"}
        if self.token:
            cabecalhos["Authorization"] = f"Bearer {self.token}"
        else:
            cabecalhos["Origin"] = AGE
        pedido = urllib.request.Request(  # noqa: S310
            url,
            method=metodo,
            headers=cabecalhos,
            data=None if corpo is None else json.dumps(corpo).encode(),
        )
        try:
            with self.abre.open(pedido, timeout=60) as r:
                status, texto = r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            status, texto = e.code, e.read().decode()
        try:
            return status, json.loads(texto)
        except ValueError:
            return status, texto

    def ok(self, metodo: str, rota: str, corpo: Any = None, **query: str):
        status, resposta = self.pede(metodo, "/api" + rota, corpo, **query)
        if status >= 300:
            sys.exit(f"{metodo} {rota}: {status} {str(resposta)[:300]}")
        return resposta


def conta(nome: str) -> tuple[Quem, Quem]:
    """A pessoa no navegador e o Pomodoro dela."""
    pessoa = Quem()
    pessoa.ok(
        "POST",
        "/auth/register",
        {
            "email": f"{nome}-{uuid.uuid4().hex[:8]}@exemplo.com",
            "password": uuid.uuid4().hex,
            "name": nome,
            "timezone": "America/Sao_Paulo",
        },
    )
    return pessoa, Quem(pessoa.ok("POST", "/pomodoro/connection")["token"])


def pede_plano(pessoa: Quem) -> dict:
    conversa = pessoa.ok("POST", "/conversations", {})["id"]
    texto = {"content": "preciso estudar cálculo II"}
    turno = pessoa.ok("POST", f"/conversations/{conversa}/messages", texto)["turn_id"]
    pessoa.ok("GET", f"/turns/{turno}/stream")
    for _ in range(20):
        if planos := pessoa.ok("GET", "/plans", status="proposed"):
            return planos[0]
        time.sleep(0.5)
    sys.exit("a conversa não deixou proposta nenhuma")


def itens(pomo: Quem) -> list[dict]:
    status, dia = pomo.pede("GET", f"{POMO}/itens", inicio=MES["start"], fim=MES["end"])
    confere("GET /itens responde", status, 200)
    return dia["itens"]


def foco(pomo: Quem, item: str, segundos: int, quem: str | None = None):
    quem = quem or str(uuid.uuid4())
    corpo = {
        "item_id": item,
        "item_tipo": "sessao_estudo",
        "inicio": AGORA.isoformat(),
        "fim": (AGORA + timedelta(seconds=segundos)).isoformat(),
        "segundos": segundos,
        "completo": True,
    }
    return quem, pomo.pede("PUT", f"{POMO}/focos/{quem}", corpo)[0]


def principal() -> None:
    ana, pomo = conta("ana")

    print("\nPedir na conversa")
    plano = pede_plano(ana)
    confere("a proposta tem 3 blocos", len(plano["items"]), 3)
    confere("nada em Estudo antes de aprovar", ana.ok("GET", "/study/subjects"), [])
    confere("nada no Pomodoro antes de aprovar", itens(pomo), [])

    print("\nAprovar")
    versoes = {i["id"]: i["versao"] for i in plano["items"]}
    feito = ana.ok("POST", f"/plans/{plano['id']}/apply", {"versoes": versoes})
    confere("os 3 entraram na agenda", feito["applied_count"], 3)
    status, _ = ana.pede("POST", f"/api/plans/{plano['id']}/apply", {})
    confere("aprovar de novo é recusado", status, 409)
    dia = itens(pomo)
    confere(
        "vêm como sessão, uma vez cada", [i["tipo"] for i in dia], ["sessao_estudo"] * 3
    )
    confere("nenhuma concluída", {i["concluido"] for i in dia}, {False})

    print("\nFocar e concluir")
    sessao = dia[0]["id"]
    primeiro, status = foco(pomo, sessao, 1500)
    confere("primeiro foco", status, 200)
    confere("segundo foco", foco(pomo, sessao, 1200)[1], 200)
    confere("o primeiro, repetido", foco(pomo, sessao, 1500, primeiro)[1], 200)
    concluir = f"{POMO}/itens/sessao_estudo/{sessao}/concluir"
    for vez in ("concluir", "concluir de novo"):
        confere(vez, pomo.pede("POST", concluir, {"segundos_reais": 2400})[0], 200)
    confere("aparece concluída", [i["concluido"] for i in itens(pomo)].count(True), 1)

    print("\nO tempo, sem contar em dobro (25 + 20 = 45 min)")
    (assunto,) = ana.ok("GET", "/study/subjects")
    estudo = ana.ok("GET", f"/study/subjects/{assunto['id']}")
    confere("Estudo: tempo focado", estudo["focused_min"], 45)
    confere("Estudo: tempo registrado", estudo["total_done_min"], 45)
    confere(
        "Estudo: 1 de 3 sessões",
        (estudo["sessions_done"], estudo["sessions_planned"]),
        (1, 3),
    )
    periodo = {**MES, "start": (AGORA - timedelta(days=1)).isoformat()}
    relatorio = ana.ok("GET", "/reports/period", **periodo)
    confere("Relatório: tempo focado", relatorio["focus_minutes"], 45)
    confere("Relatório: tempo de estudo", relatorio["study_done_minutes"], 45)

    print("\nConta B")
    bia, pomo_b = conta("bia")
    plano_b = pede_plano(bia)
    bia.ok("POST", f"/plans/{plano_b['id']}/apply", {})
    dela = itens(pomo_b)[0]["id"]
    confere(
        "a sessão dela não está no meu dia",
        dela in {i["id"] for i in itens(pomo)},
        False,
    )
    confere("focar na sessão dela", foco(pomo, dela, 60)[1], 404)
    status, _ = pomo.pede("POST", f"{POMO}/itens/sessao_estudo/{dela}/concluir", {})
    confere("concluir a sessão dela", status, 404)
    confere("a dela continua por fazer", itens(pomo_b)[0]["concluido"], False)

    print("\nDesfazer")
    ana.ok("POST", f"/plans/{plano['id']}/undo")
    confere(
        "nada mais a fazer no Pomodoro",
        [i for i in itens(pomo) if not i["concluido"]],
        [],
    )
    estudo = ana.ok("GET", f"/study/subjects/{assunto['id']}")
    confere("o foco registrado ficou", estudo["focused_min"], 45)

    print(f"\n{falhas} falharam" if falhas else "\nTudo certo.")
    sys.exit(1 if falhas else 0)


if __name__ == "__main__":
    principal()
