"""Rotas de credenciais de LLM.

ARQUITETURA.md §4.3. A regra central: depois de salva, a chave **nunca**
volta pela API. O usuário vê só os 4 últimos caracteres, para reconhecer
qual é.

Verificar a credencial exige falar com o provedor, e os adaptadores vivem
no ai-worker (§3.4). Então esta rota chama o endpoint interno do worker
com JWT de serviço — a chave em claro trafega só na rede do Compose.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, status
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.deps import CurrentUser, DbSession
from app.core.rate_limit import enforce
from app.services import llm

router = APIRouter(prefix="/llm", tags=["llm"])


class ProviderInfo(BaseModel):
    key: str
    name: str
    models: list[str]
    default_model: str
    # Os modelos deste provedor que aceitam imagem. Default vazio para
    # que um worker antigo (sem o campo) degrade para "nenhum ve", que
    # é o lado seguro: esconde o botão em vez de oferecer um anexo que
    # seria descartado.
    vision_models: list[str] = []
    # Se o provedor tem busca na web pela propria API (§5.1.3). Default
    # `False` pelo mesmo motivo do campo acima: um worker sem o campo
    # degrada para "nao tem", que esconde o botao em vez de oferecer
    # uma pesquisa que nunca acontece.
    #
    # Sem esta linha o pydantic DESCARTA o campo calado e o botao nunca
    # aparece -- foi assim que o clipe sumiu da conta real.
    web_search: bool = False


class KeySourceOut(BaseModel):
    """De onde vem a chave usada nas mensagens deste usuário (§3451).

    O que a tela de Configurações precisa para contar a verdade: se o
    uso é por conta da casa ou da chave do próprio usuário, e quanto da
    cota sobrou. Sem isto a pessoa bateria num limite invisível.
    """

    # "user" | "instance" | "none"
    source: str
    # Preenchidos só quando `source == "instance"`.
    provider_key: str | None = None
    model: str | None = None
    # Cota em USD. `limit_usd = None` significa ilimitado — o que vale
    # para quem usa a própria chave E para contas liberadas pelo
    # operador. `used_usd` é o gasto do mês corrente pago pela casa.
    used_usd: float | None = None
    limit_usd: float | None = None


class CredentialIn(BaseModel):
    """O que a pessoa manda ao salvar uma chave.

    Sem `base_url`, de propósito: o worker chama o endereço do provedor
    de dentro da rede, e um endereço escolhido pela conta era um SSRF.
    Quem precisa de outro endereço é o operador, por
    `INSTANCE_LLM_BASE_URL`.
    """

    provider_key: str = Field(min_length=1, max_length=50)
    api_key: str = Field(min_length=8, max_length=500)
    default_model: str | None = Field(default=None, max_length=100)
    label: str | None = Field(default=None, max_length=80)


class CredentialOut(BaseModel):
    """Note a ausência de `api_key`. É deliberada (§4.3)."""

    id: UUID
    provider_key: str
    key_last4: str
    default_model: str | None
    label: str | None
    is_active: bool
    last_verified_at: datetime | None
    last_error: str | None
    created_at: datetime


class VerifyResult(BaseModel):
    ok: bool
    error_code: str | None = None
    message: str | None = None
    capabilities: dict | None = None


@router.get("/providers")
async def list_providers(user: CurrentUser) -> list[ProviderInfo]:
    """Catálogo vindo do registry do worker (§3.1)."""
    return [ProviderInfo(**item) for item in await llm.catalogo()]


@router.get("/key-source")
async def key_source(user: CurrentUser, db: DbSession) -> KeySourceOut:
    """De qual chave este usuário depende, e quanto da cota sobrou."""
    origem = await llm.origem_da_chave(db, user.id)
    return KeySourceOut.model_validate(origem, from_attributes=True)


@router.get("/credentials")
async def list_credentials(user: CurrentUser, db: DbSession) -> list[CredentialOut]:
    return [
        CredentialOut.model_validate(c, from_attributes=True).model_copy(
            update={"is_active": atende}
        )
        for c, atende in await llm.listar(db, user.id)
    ]


@router.post("/credentials", status_code=status.HTTP_201_CREATED)
async def upsert_credential(
    body: CredentialIn, user: CurrentUser, db: DbSession
) -> CredentialOut:
    """Salva (ou substitui) a chave de um provedor."""
    salva = await llm.salvar(db, user.id, **body.model_dump())
    return CredentialOut.model_validate(salva, from_attributes=True)


@router.post("/credentials/{credential_id}/verify")
async def verify_credential(
    credential_id: UUID, user: CurrentUser, db: DbSession
) -> VerifyResult:
    """Testa a chave contra o provedor, gastando o mínimo de tokens.

    Chamada no onboarding antes de deixar avançar: descobrir que a chave
    está errada na primeira mensagem é pior (§8.1).

    Limitado por usuário, e mais baixo que o resto (§2219): cada
    verificação é uma chamada real ao provedor com a chave do usuário.
    Sem limite, um laço nesta rota consome a cota dele — o custo cai em
    quem não fez nada. É o tipo de rota em que o limite protege o dono
    da chave, não o servidor.
    """
    await enforce(
        "llm:verify",
        str(user.id),
        get_settings().rate_limit_llm_verify_per_user,
        "Muitas verificações de chave. Aguarde um momento.",
    )
    return VerifyResult(**await llm.verificar(db, user.id, credential_id))


@router.delete("/credentials/{credential_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_credential(
    credential_id: UUID, user: CurrentUser, db: DbSession
) -> None:
    await llm.apagar(db, user.id, credential_id)
