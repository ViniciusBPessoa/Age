"""Job `run_turn`: executa um turno de conversa.

ARQUITETURA.md §5.1 e §2.3.1. Este arquivo é a cola entre o núcleo
(orquestrador, puro) e a infraestrutura (banco, Redis, provedor).

Responsabilidades, em ordem:
  1. guarda de idempotência — a fila é at-least-once (§5.1)
  2. resolve a credencial (do usuário ou da instância) e checa a cota
  3. monta o histórico canônico do banco
  4. roda o laço, publicando no stream
  5. persiste mensagens, uso e estado do turno
"""

from __future__ import annotations

import asyncio
import logging
from uuid import UUID

from age_contracts import (
    DoneEvent,
    ErrorEvent,
    Fonte,
    PlanEvent,
    TokenEvent,
    ToolEndEvent,
    ToolStartEvent,
    TurnStatus,
    UsageEvent,
)

from app import tracing
from app.adapters.llm.registry import build_llm, model_sees_images
from app.calendar_client import CalendarClient
from app.config import get_settings
from app.credential_resolver import NoCredential, QuotaExceeded
from app.credential_resolver import resolve as resolve_credential
from app.db import user_session
from app.domain.erros_llm import mensagem_amigavel
from app.domain.orcamento import Orcamento
from app.domain.orchestrator import TurnCancelled, run_conversation_turn
from app.domain.tools import (
    ToolContext,
    build_tool_specs,
    # Importar estes módulos REGISTRA as ferramentas no registry (§5.2),
    # e os `noqa: F401` são obrigatórios: sem eles o lint remove o
    # import e as tools somem do prompt — silenciosamente, porque o
    # orquestrador continua funcionando com menos ferramentas.
    #
    # Foi exatamente isso que aconteceu com `study_tools` no M3: o
    # módulo foi escrito, testado e documentado, mas nunca importado
    # aqui. Nenhuma das suas ferramentas chegou ao modelo, e o smoke do
    # M3 não pegou porque ele exercita a API direto, não o caminho
    # conversacional.
    #
    # Toda tool nova precisa de uma linha aqui, e
    # `tests/unit/test_tool_registration.py` quebra se faltar.
    calendar_tools,  # noqa: F401
    execute_tool,
    faculdade_tools,  # noqa: F401
    routine_tools,  # noqa: F401
    study_tools,  # noqa: F401
    task_tools,  # noqa: F401
    web_tools,  # noqa: F401
)
from app.ports.llm import LLMError, Message
from app.prompts import build_system_prompt
from app.publishers import TurnPublisher
from app.repositories import turnos
from app.staging import StagingBuilder
from app.tasks.historico import carregar_anexos, para_o_modelo
from app.web_client import WebClient

log = logging.getLogger("ai-worker.run_turn")


async def run_turn(ctx: dict, payload: dict) -> dict:
    turn_id = payload["turn_id"]
    user_id = UUID(payload["user_id"])
    conversation_id = UUID(payload["conversation_id"])
    # Botao do composer (secao 5.1.3). `.get` e nao `[...]`: job
    # enfileirado antes deste campo existir nao o traz.
    deep_search = bool(payload.get("deep_search", False))

    # Primeira linha do job, de propósito: daqui para baixo toda linha de
    # log — deste arquivo, do orquestrador, de cada tool, e também de
    # `httpx` e `sqlalchemy` — sai com o trace que começou no clique do
    # usuário (§12). É o ponto onde o trace deixava de existir: o
    # payload trazia `trace_id` desde o M0 e ninguém o lia.
    trace = tracing.bind(payload, user_id=str(user_id))

    pub = TurnPublisher(ctx["redis"], turn_id)
    settings = get_settings()

    # Um registro por turno com o id correlacionável, antes de qualquer
    # trabalho: se o turno pendurar e nunca mais logar, esta linha é a
    # única prova de que ele começou — e §12 lista "turnos em `running`
    # há mais de 5 min" como métrica justamente desse caso.
    log.info("turno %s iniciado (trace=%s)", turn_id, trace)

    try:
        # --- 1. Idempotência: job reentregue não refaz o turno ---
        # A fila garante at-least-once, não exactly-once: um job pode ser
        # reentregue se o worker morrer após pegar e antes de confirmar.
        # Sem esta guarda, o turno é refeito e os tokens cobrados de novo
        # (§5.1).
        #
        # O INSERT ... ON CONFLICT resolve criação e guarda numa ida só.
        # É o worker que cria a linha porque ele é o dono do schema `ai`;
        # o core-api só tem SELECT ali (§2.3.2).
        async with user_session(user_id) as db:
            if not await turnos.reivindicar(db, turn_id, user_id, conversation_id):
                # Outro worker já pegou, ou o turno terminou. Descarta sem
                # refazer.
                previous = await turnos.estado(db, turn_id)
                log.info("turno %s já em %s, descartando duplicata", turn_id, previous)
                return {"status": "duplicate", "previous": previous}

        if not await _mensagem_gravada(user_id, payload.get("message_id")):
            # O envio foi desfeito depois de enfileirar. Responder seria
            # cobrar por uma pergunta que não existe na conversa.
            async with user_session(user_id) as db:
                await _fail(
                    pub,
                    db,
                    turn_id,
                    "message_not_saved",
                    "Sua mensagem não chegou a ser salva. Envie de novo.",
                )
            return {"status": "failed", "reason": "message_not_saved"}

        # --- 2. Credencial e provedor ---
        async with user_session(user_id) as db:
            # Chave do usuário se ele colou uma; senão a da instância,
            # com cota (§3451). A decisão inteira vive em
            # `credential_resolver`, inclusive a checagem de cota, para
            # que este arquivo continue sendo cola e não política.
            try:
                credencial = await resolve_credential(db, user_id, conversation_id)
            except NoCredential:
                await _fail(
                    pub,
                    db,
                    turn_id,
                    "no_credential",
                    "Você ainda não configurou uma chave de API. "
                    "Vá em Configurações → Modelos.",
                )
                return {"status": "failed", "reason": "no_credential"}
            except QuotaExceeded as cota:
                # Mensagem com os números: §5.9.13 pede degradação
                # acionável, e "cota excedida" sem dizer quanto nem o
                # que fazer não é acionável. A saída existe e é dita.
                await _fail(
                    pub,
                    db,
                    turn_id,
                    "quota_exceeded",
                    f"Você usou os US$ {cota.limit_usd:.2f} de uso "
                    "incluído deste mês. Para continuar agora, cole sua "
                    "própria chave de API em Configurações → Modelos — "
                    "aí não há limite. Senão, a cota volta no dia 1º.",
                )
                return {"status": "failed", "reason": "quota_exceeded"}

            provider_key = credencial.provider_key
            default_model = credencial.model
            base_url = credencial.base_url

            conv = await turnos.modelo_da_conversa(db, conversation_id)
            # O modelo escolhido na conversa só vale para o provedor
            # escolhido junto com ele. Se o turno caiu em outro (a chave
            # foi apagada, ou o mock não atende em produção), pedir
            # "mock-chat" ao DeepSeek seria um 400 em toda mensagem.
            modelo_da_conversa = (
                conv[0] if conv and conv[1] in (None, provider_key) else None
            )
            model = modelo_da_conversa or default_model

            # --- 3. Histórico canônico ---
            linhas_do_historico = await turnos.mensagens(db, conversation_id)

            # Os anexos de TODAS as mensagens da conversa, numa consulta
            # so: uma por mensagem seria N+1 num laco que cresce com o
            # tamanho da conversa.
            #
            # So busca se o modelo ve imagem. Para modelo sem visao a
            # consulta seria trabalho jogado fora -- e pior, os bytes
            # viriam do banco para serem descartados.
            #
            # PDF nao depende de visao: ele chega como TEXTO extraido
            # (migration 0014), entao funciona em qualquer modelo. Por
            # isso os anexos sao sempre carregados, e e o filtro abaixo
            # que descarta a imagem quando o modelo nao a ve.
            ve_imagem = model_sees_images(provider_key, model)
            anexos_por_mensagem = await carregar_anexos(
                db,
                user_id=user_id,
                conversation_id=conversation_id,
                incluir_imagens=ve_imagem,
            )

            if not ve_imagem:
                # Descarte CALADO e o que faz o modelo afirmar o que nao
                # fez: a pessoa manda a foto, a resposta vem sem ela, e
                # nada no caminho reclama. Se ha IMAGEM e o modelo nao
                # ve, isso vira linha de log -- e a tela so oferece o
                # botao quando o modelo aceita imagem, entao chegar aqui
                # com imagem significa que alguma ponta esta errada.
                if await turnos.tem_imagem(db, conversation_id):
                    log.warning(
                        "turno %s: imagem ignorada, modelo %s/%s nao ve imagem",
                        turn_id,
                        provider_key,
                        model,
                    )

            history = [
                para_o_modelo(user_id, r, anexos_por_mensagem)
                for r in linhas_do_historico
            ]

            summary = await turnos.resumo(db, conversation_id)
            tz = await turnos.fuso(db, user_id)

            # Preferencias para `get_user_preferences` (secao 5.2).
            prefs_dict = await turnos.preferencias(db, user_id)

        # A chave já vem decifrada do resolver — seja a do usuário (que
        # ele decifrou de `llm_credentials`) ou a da instância (que vem
        # do ambiente, sem cifra, porque não é dado de usuário).
        provider = build_llm(
            provider_key,
            api_key=credencial.api_key,
            model=model,
            base_url=base_url,
        )

        messages = [
            Message(role="system", content=build_system_prompt(timezone=tz)),
            *history,
        ]

        # --- 4. Ferramentas e o laço ---
        # O staging acumula propostas sem tocar a agenda (§5.2). As
        # tools de escrita só conhecem este objeto; é estruturalmente
        # impossível uma delas aplicar algo.
        # Consulta por atributo, nunca `if provider_key == "deepseek"`
        # (§3.1.2). `getattr` porque um adaptador pode não herdar da base
        # — o mock não herda, e acessar direto derrubava o turno inteiro
        # quando a visão entrou.
        tem_busca = bool(getattr(provider, "supports_web_search", False))

        staging = StagingBuilder(user_id=user_id, conversation_id=conversation_id)
        tool_ctx = ToolContext(
            user_id=user_id,
            conversation_id=conversation_id,
            timezone=tz,
            read_calendar=CalendarClient(user_id),
            plan_builder=staging,
            preferences=prefs_dict,
            # A busca usa a MESMA chave do chat, já decifrada pelo
            # resolver. Nenhuma credencial nova, nenhuma conta a mais
            # para o usuário administrar (§5.1.3).
            search_web=(WebClient(credencial.api_key) if tem_busca else None),
            deep_search=deep_search,
            # Anexo de qualquer mensagem da conversa: o histórico inteiro
            # vai ao modelo, então o PDF de ontem ainda está no contexto.
            leu_conteudo_externo=bool(anexos_por_mensagem),
        )

        # As fontes de TODAS as buscas do turno, para gravar na
        # mensagem. Sem isto elas vivem só no estado do navegador e um
        # F5 apaga a lista — a pessoa volta a não saber de onde veio.
        fontes_do_turno: list[dict] = []

        caps = provider.capabilities
        tools = build_tool_specs(include_web=tem_busca) if caps.supports_tools else None

        tool_ctx.oferecidas = frozenset(t.name for t in tools or ())

        async def _run_tool(name: str, arguments: dict) -> str:
            return await execute_tool(name, arguments, tool_ctx)

        async def _ferramenta_terminou(
            nome: str, ok: bool, resumo: str | None, fontes: list[dict] | None = None
        ) -> None:
            await _emitir_fim(pub, fontes_do_turno, nome, ok, resumo, fontes)

        try:
            async with asyncio.timeout(settings.turn_hard_deadline_seconds):
                result = await run_conversation_turn(
                    provider=provider,
                    messages=messages,
                    tools=tools,
                    execute_tool=_run_tool,
                    emit_text=lambda d: pub.publish(TokenEvent(delta=d)),
                    emit_tool_start=lambda n: pub.publish(ToolStartEvent(name=n)),
                    emit_tool_end=_ferramenta_terminou,
                    is_cancelled=pub.is_cancelled,
                    max_iterations=settings.max_tool_iterations,
                    summary=summary,
                    orcamento=Orcamento(
                        tokens=settings.turn_max_tokens,
                        custo_usd=settings.turn_max_cost_usd,
                        chamadas_de_ferramenta=settings.turn_max_tool_calls,
                        segundos=settings.turn_soft_deadline_seconds,
                    ),
                )
        finally:
            await provider.aclose()

        # --- 5. Persistência ---
        # O custo vem do orquestrador, somado POR CHAMADA. Recalcular
        # aqui sobre `result.usage` (o total do turno) aplicaria um
        # preço só a chamadas que podem ter acontecido em faixas de
        # preço diferentes — ver o comentário no laço do orquestrador.
        cost = result.cost_usd

        async with user_session(user_id) as db:
            # Rascunho de plano, se o modelo propos algo. A promocao
            # para `core.plans` e a validacao de conflito sao do
            # core-api, que e o dono da agenda (secao 2.3.2).
            if not staging.is_empty:
                await turnos.guardar_rascunho(
                    db,
                    turn_id,
                    user_id,
                    conversation_id,
                    resumo=staging.summary(),
                    itens=staging.to_json(),
                )

            message_id = await turnos.gravar_resposta(
                db,
                turn_id=turn_id,
                user_id=user_id,
                conversation_id=conversation_id,
                text_content=result.text,
                provider_key=provider_key,
                model=model,
                usage=result.usage,
                cost_usd=cost,
                used_instance_key=credencial.is_instance,
                fontes=fontes_do_turno,
            )
            await turnos.concluir(
                db, turn_id, provider_key=provider_key, model=model, usage=result.usage
            )

        await pub.publish(
            UsageEvent(
                prompt_tokens=result.usage.prompt_tokens,
                completion_tokens=result.usage.completion_tokens,
                model=model or "?",
                provider_key=provider_key,
                cost_usd=cost,
                cached_prompt_tokens=result.usage.cached_prompt_tokens,
            )
        )
        if not staging.is_empty:
            # O front abre a UI de revisao ao receber isto (secao 8.1).
            await pub.publish(
                PlanEvent(
                    plan_id=turn_id,  # resolvido na promocao
                    item_count=len(staging.items),
                )
            )

        await pub.publish(DoneEvent(message_id=str(message_id), status=TurnStatus.DONE))
        return {
            "status": "done",
            "iterations": result.iterations,
            "cost_usd": cost,
        }

    except TurnCancelled:
        log.info("turno %s cancelado pelo usuário", turn_id)
        async with user_session(user_id) as db:
            await turnos.cancelar(db, turn_id)
        await pub.publish(DoneEvent(message_id="", status=TurnStatus.CANCELLED))
        return {"status": "cancelled"}

    except LLMError as exc:
        log.warning("turno %s falhou no provedor: %s", turn_id, exc.code)
        async with user_session(user_id) as db:
            await _fail(pub, db, turn_id, exc.code, mensagem_amigavel(exc))
        return {"status": "failed", "reason": exc.code}

    except TimeoutError:
        log.warning("turno %s passou do tempo máximo", turn_id)
        async with user_session(user_id) as db:
            await _fail(
                pub,
                db,
                turn_id,
                "turn_timeout",
                "Esta resposta demorou demais e foi interrompida. "
                "Tente de novo, ou peça uma parte por vez.",
            )
        return {"status": "failed", "reason": "turn_timeout"}

    except Exception:  # noqa: BLE001
        log.exception("turno %s falhou inesperadamente", turn_id)
        async with user_session(user_id) as db:
            await _fail(
                pub,
                db,
                turn_id,
                "internal_error",
                "Algo falhou do nosso lado. Tente novamente.",
            )
        return {"status": "failed", "reason": "internal_error"}

    finally:
        # TTL sempre, inclusive em falha: stream órfão sem expiração
        # vaza memória no Redis.
        await pub.finish()
        # Devolve a vaga de turno simultâneo que o core-api reservou.
        await pub.liberar_vaga(user_id)


# ---------------------------------------------------------------
# Auxiliares
# ---------------------------------------------------------------
async def _mensagem_gravada(user_id: UUID, message_id: str | None) -> bool:
    """Espera o commit do envio, por até 2 s.

    O core-api enfileira dentro da transação e só confirma ao terminar o
    pedido. Num worker ocioso o job começa antes disso, e o modelo
    recebia a conversa sem a última pergunta.
    """
    if message_id is None:  # job enfileirado antes de o campo existir
        return True
    for _ in range(20):
        # Sessão nova a cada volta: é outra transação que precisa aparecer.
        async with user_session(user_id) as db:
            if await turnos.mensagem_existe(db, message_id):
                return True
        await asyncio.sleep(0.1)
    return False


def _emitir_fim(pub, acumulador: list[dict], nome, ok, resumo, fontes):
    """Publica o `tool_end` e guarda as fontes para a persistência.

    As duas coisas juntas porque são o mesmo dado com dois destinos: a
    tela agora (evento) e a tela depois do F5 (mensagem gravada).
    """
    if fontes:
        for f in fontes:
            if f not in acumulador:
                acumulador.append(f)
    return pub.publish(
        ToolEndEvent(
            name=nome,
            ok=ok,
            summary=resumo,
            fontes=tuple(Fonte(**x) for x in fontes) if fontes else None,
        )
    )


async def _fail(pub, db, turn_id: str, code: str, message: str) -> None:
    await turnos.falhar(db, turn_id, code)
    # `retryable` diz ao front se oferecer "tentar de novo", e para
    # estes dois a resposta é não: repetir não cria uma credencial nem
    # devolve cota, e um botão que não resolve nada é pior que nenhum.
    #
    # Era `code != "no_credential"` — uma lista de exceções com um item
    # só, então `quota_exceeded` entrou como repetível por omissão
    # quando passou a existir. Agora é um conjunto nomeado, que é o que
    # faz o próximo código deste tipo ser uma decisão e não um descuido.
    NAO_RESOLVE_REPETINDO = {"no_credential", "quota_exceeded"}
    await pub.publish(
        ErrorEvent(
            code=code,
            message=message,
            retryable=code not in NAO_RESOLVE_REPETINDO,
        )
    )
