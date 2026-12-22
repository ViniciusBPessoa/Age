"""Jobs de manutenção: título de conversa e expurgo.

ARQUITETURA.md §6.2.2 e §6.2.4.
"""

from __future__ import annotations

import logging
from uuid import UUID

from age_contracts.logs import descreve

from app import tracing
from app.adapters.llm.registry import build_llm
from app.config import get_settings
from app.credential_resolver import provedores_proibidos
from app.crypto import ILEGIVEL, cofre, decifrar_texto, llm_context
from app.db import user_session
from app.ports.llm import LLMError, Message
from app.prompts import build_title_prompt
from app.repositories import credenciais, titulos

log = logging.getLogger("ai-worker.maintenance")


async def title_conversation(ctx: dict, payload: dict) -> dict:
    """Gera o título depois da primeira resposta completa (§6.2.2).

    Chamada curta e separada, máximo 8 tokens de saída. Falhar não afeta
    a conversa: o fallback é truncar a primeira mensagem do usuário.
    """
    conversation_id = UUID(payload["conversation_id"])
    user_id = UUID(payload["user_id"])
    # Mesmo trace do turno que originou a conversa: o `core-api`
    # enfileira os dois jobs com o `trace_id` da mesma requisição, então
    # o título aparece agrupado com o turno que o provocou — e não como
    # uma chamada de LLM solta, sem causa aparente.
    tracing.bind(payload, user_id=str(user_id))
    settings = get_settings()

    async with user_session(user_id) as db:
        row = await titulos.titulo_atual(db, conversation_id)
        if row is None:
            return {"status": "gone"}
        existing_title, is_auto = row

        # Renomeada pelo usuário: nunca sobrescreve escolha humana.
        if not is_auto:
            return {"status": "skipped", "reason": "renamed_by_user"}
        if existing_title:
            return {"status": "skipped", "reason": "already_titled"}

        first = await titulos.primeira_mensagem(db, conversation_id)

        # Cifrada em repouso (migration 0016 do core-api). Ilegível não
        # vira título: o modelo resumiria o aviso "[conteúdo ilegível]".
        first_message = decifrar_texto(user_id, first)
        if not first_message or first_message == ILEGIVEL:
            return {"status": "skipped", "reason": "no_user_message"}

        cred = await credenciais.mais_recente(
            db, user_id, proibidos=provedores_proibidos()
        )

    title = _fallback_title(first_message)
    source = "fallback"

    # Credencial do usuário se houver; senão a da instância (§3451), que
    # é o que faz o título gerado valer para quem nunca colou chave.
    #
    # **Sem descontar da cota, de propósito**, e por duas razões. A
    # primeira: o
    # usuário não pediu este turno — ele é efeito colateral de mandar a
    # primeira mensagem, e cobrar cota por algo que a pessoa não escolheu
    # seria gastar o limite dela sem aviso. Segunda: é barato e limitado
    # a `max_tokens=16`, uma vez por conversa.
    #
    # O gasto É registrado em `ai.turn_usage`, com `turn_id` nulo (não
    # existe turno aqui), e por isso aparece no relatório de custo sem
    # descontar da cota. Até out/2026 este comentário afirmava esse
    # registro sem que ele existisse: o `completion.usage` era
    # descartado e o custo do título era invisível.
    escolhida: tuple[str, str, str | None, str | None] | None = None
    if cred is not None:
        provider_key, blob, model = cred
        try:
            escolhida = (
                provider_key,
                cofre().decrypt(bytes(blob), llm_context(user_id)),
                model,
                None,  # endereço é do operador, nunca da linha salva
            )
        except Exception as exc:
            log.warning(
                "falha ao decifrar credencial de %s: %s", user_id, descreve(exc)
            )
    elif settings.has_instance_key:
        escolhida = (
            settings.instance_llm_provider,
            settings.instance_llm_api_key.strip(),
            settings.instance_llm_model.strip() or None,
            settings.instance_llm_base_url.strip() or None,
        )

    gasto: tuple[str, str, int, int, int | None, float | None] | None = None

    if escolhida is not None:
        provider_key, api_key, model, base_url = escolhida
        try:
            provider = build_llm(
                provider_key, api_key=api_key, model=model, base_url=base_url
            )
            try:
                completion = await provider.complete(
                    [Message(role="user", content=build_title_prompt(first_message))],
                    temperature=0.0,
                    max_tokens=16,
                )
                # O gasto é capturado ANTES de qualquer tratamento do
                # texto: a chamada já foi cobrada, e o título ter saído
                # bom ou ruim não muda a fatura.
                caps = provider.capabilities
                gasto = (
                    provider_key,
                    model or "?",
                    completion.usage.prompt_tokens,
                    completion.usage.completion_tokens,
                    completion.usage.cached_prompt_tokens,
                    caps.estimate_cost_usd(completion.usage),
                )
                texto = completion.message.content
                generated = (texto if isinstance(texto, str) else "").strip().strip('"')
                # Primeira linha só: modelo às vezes devolve explicação
                # depois do título, apesar do prompt pedir o contrário.
                generated = generated.splitlines()[0].strip() if generated else ""
                # 60 caracteres cabem na sidebar sem truncar na UI.
                if generated and len(generated) <= 60:
                    title = generated
                    source = "llm"
                elif generated:
                    title = generated[:57] + "…"
                    source = "llm"
            finally:
                await provider.aclose()
        except (LLMError, Exception) as exc:  # noqa: BLE001
            log.info("título gerado por fallback (%s)", type(exc).__name__)

    # Grava como SUGESTAO no schema do worker. Aplicar em
    # `core.conversations` e do core-api, que e o dono daquele schema
    # (secao 2.3.2) - o worker so tem SELECT ali.
    async with user_session(user_id) as db:
        await titulos.sugerir(db, user_id, conversation_id, title=title, source=source)

        if gasto is not None:
            # `turn_id` nulo: este gasto não vem de um turno de conversa
            # (ver migration 0006). `used_instance_key` fica `false`
            # porque a cota não é descontada — se fosse `true`, a soma
            # da cota passaria a incluir o que ela de propósito não
            # cobra, e o usuário veria o limite andar sozinho.
            await titulos.registrar_gasto(db, user_id, gasto)

    return {"status": "done", "title": title, "source": source}


def _fallback_title(message: str, limit: int = 40) -> str:
    clean = " ".join(message.split())
    return clean if len(clean) <= limit else clean[: limit - 1] + "…"


async def purge_conversations(ctx: dict, payload: dict | None = None) -> dict:
    """Nao faz mais o expurgo: ele mora no core-api.

    O worker so tem SELECT em `core` (secao 2.3.2), e DELETE em
    `core.conversations` e escrita. Mantido como no-op para que o cron
    registrado continue valido; a limpeza real roda em
    `core-api/app/jobs/purge.py`.

    A regra de ouro do expurgo segue valendo onde ele acontece: apaga
    DIALOGO, nunca evento, tarefa, sessao de estudo ou rotina - o
    usuario aprovou aquilo (secao 6.2.3).
    """
    log.debug("purge_conversations e no-op no worker; ver core-api")
    return {"purged": 0, "delegated_to": "core-api"}
