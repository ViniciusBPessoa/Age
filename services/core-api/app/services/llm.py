"""Chaves de provedor: catálogo, origem, salvar e verificar (§4.3)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

import httpx
from age_contracts import PROVEDORES_SO_DE_TESTE
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.crypto import cofre, llm_context
from app.core.erros import ConteudoRecusado, ErroDoAge, NaoEncontrado
from app.core.security import create_service_token
from app.models import LLMCredential
from app.repositories import llm as repo
from app.repositories import usage


class WorkerIndisponivel(ErroDoAge):
    status = 503

    def __init__(self) -> None:
        super().__init__(
            "worker_unavailable",
            "O serviço de IA está indisponível. Tente em alguns segundos.",
        )


class WorkerRecusou(ErroDoAge):
    status = 502

    def __init__(self) -> None:
        super().__init__("worker_error", "O serviço de IA recusou a requisição.")


async def _worker_call(
    path: str, payload: dict | None = None, *, user_id: UUID | None = None
) -> dict:
    """Chamada ao endpoint interno do worker, com JWT de serviço (§2.3.1)."""
    settings = get_settings()
    url = f"{settings.ai_worker_internal_url}{path}"
    token = create_service_token("ai-worker", user_id=user_id)
    headers = {"Authorization": f"Bearer {token}"}

    async with httpx.AsyncClient(timeout=30.0, follow_redirects=False) as client:
        try:
            response = (
                await client.post(url, json=payload, headers=headers)
                if payload is not None
                else await client.get(url, headers=headers)
            )
        except httpx.HTTPError as exc:
            raise WorkerIndisponivel() from exc

    if response.status_code >= 400:
        raise WorkerRecusou()
    return response.json()


def _provedores_proibidos() -> list[str]:
    return sorted(PROVEDORES_SO_DE_TESTE) if get_settings().is_production else []


async def _exigir_provedor_do_catalogo(provider_key: str) -> None:
    """Só salva chave de provedor que o worker sabe atender.

    O catálogo é do worker (§3.1), que já esconde o mock em produção.
    """
    catalogo = {p["key"] for p in await _worker_call("/internal/llm/providers")}
    if provider_key not in catalogo:
        raise ConteudoRecusado(
            "unknown_provider", "Este provedor não existe no Age."
        )


async def catalogo() -> list[dict]:
    """Os provedores que o worker sabe atender (§3.1)."""
    return await _worker_call("/internal/llm/providers")


@dataclass(frozen=True)
class OrigemDaChave:
    source: str
    provider_key: str | None = None
    model: str | None = None
    used_usd: float | None = None
    limit_usd: float | None = None


async def origem_da_chave(db: AsyncSession, user_id: UUID) -> OrigemDaChave:
    """De qual chave este usuário depende, e quanto da cota sobrou.

    A precedência replicada aqui é a MESMA de
    `ai-worker/credential_resolver.py`, e isso é uma duplicação que vale
    reconhecer: se as duas divergirem, a tela mente. Está coberta por
    teste que compara os dois caminhos — a alternativa seria o core-api
    perguntar ao worker a cada carregamento da tela, o que acrescenta um
    salto de rede a uma leitura puramente informativa.

    A cota é somada aqui, e não no worker, porque `core_api` já tem
    SELECT em `ai.turn_usage` (verificado em
    `information_schema.role_table_grants`) e porque esta é a única
    consulta que a tela precisa.
    """
    # O worker ignora o mock em produção; contar com ele aqui faria a tela
    # dizer "sua chave" num turno pago pela casa.
    if await repo.tem_chave_ativa(db, user_id, fora=_provedores_proibidos()):
        # Chave do usuário: sem cota, porque o custo é dele.
        return OrigemDaChave(source="user")

    instancia = await _worker_call("/internal/llm/instance-key")
    if not instancia.get("available"):
        return OrigemDaChave(source="none")

    return OrigemDaChave(
        source="instance",
        provider_key=instancia.get("provider_key"),
        model=instancia.get("model"),
        used_usd=await usage.gasto_da_casa_no_mes(db, user_id),
        limit_usd=await usage.cota_mensal(db, user_id),
    )


async def listar(
    db: AsyncSession, user_id: UUID
) -> list[tuple[LLMCredential, bool]]:
    """Cada chave e se ela atende.

    Uma chave mock salva no dev não atende em produção. Dizer que está
    ativa faria a tela anunciar um modelo que não vai rodar.
    """
    proibidos = _provedores_proibidos()
    return [
        (c, c.is_active and c.provider_key not in proibidos)
        for c in await repo.listar(db, user_id)
    ]


async def salvar(
    db: AsyncSession,
    user_id: UUID,
    *,
    provider_key: str,
    api_key: str,
    default_model: str | None,
    label: str | None,
) -> LLMCredential:
    """Salva (ou substitui) a chave de um provedor.

    Upsert em vez de erro no conflito: trocar uma chave que expirou é o
    caso comum, e obrigar a apagar antes seria atrito sem motivo.
    """
    await _exigir_provedor_do_catalogo(provider_key)

    cifrada = {
        "encrypted_api_key": cofre().encrypt(api_key, llm_context(user_id)),
        "key_last4": api_key[-4:],
        "label": label,
    }
    existente = await repo.buscar_por_provedor(db, user_id, provider_key)
    if existente is not None:
        credential_id = existente.id
        await repo.alterar(
            db,
            user_id,
            credential_id,
            **cifrada,
            default_model=default_model or existente.default_model,
            base_url=None,
            is_active=True,
            last_verified_at=None,  # chave nova precisa reverificar
            last_error=None,
        )
    else:
        credential_id = await repo.criar(
            db,
            user_id,
            **cifrada,
            provider_key=provider_key,
            default_model=default_model,
        )
    return await _exigir(db, user_id, credential_id)


async def verificar(db: AsyncSession, user_id: UUID, credential_id: UUID) -> dict:
    """Testa a chave contra o provedor e guarda o resultado."""
    await _exigir(db, user_id, credential_id)

    # Só o id: quem fala com o provedor lê e decifra a chave. Ela não
    # passa em claro por HTTP, nem pela memória deste serviço.
    result = await _worker_call(
        "/internal/llm/verify",
        {"credential_id": str(credential_id)},
        user_id=user_id,
    )
    await repo.alterar(
        db,
        user_id,
        credential_id,
        last_verified_at=datetime.now(UTC) if result["ok"] else None,
        last_error=None if result["ok"] else result.get("message"),
        is_active=result["ok"],
    )
    return result


async def apagar(db: AsyncSession, user_id: UUID, credential_id: UUID) -> None:
    await repo.apagar(db, user_id, credential_id)


async def _exigir(
    db: AsyncSession, user_id: UUID, credential_id: UUID
) -> LLMCredential:
    cred = await repo.buscar(db, user_id, credential_id)
    if cred is None:
        raise NaoEncontrado("credential_not_found", "Credencial não encontrada.")
    return cred
