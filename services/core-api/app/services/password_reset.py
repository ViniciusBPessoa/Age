"""Reset de senha por link de uso único.

## Formato do token: `<user_id>.<segredo>`

`core.auth_tokens` é tabela ESTRITA no RLS (migration 0004): sem
`app.user_id` nenhuma linha aparece, nem para a sessão de sistema. O
link do e-mail chega sem ninguém logado, então só o hash não basta para
achar a linha: faltaria dizer ao banco de quem ela é.

Em vez de abrir uma exceção na política (que valeria para qualquer
código que use `system_session`), o link carrega o id da conta. A
confirmação abre `user_session(user_id)` e procura o hash ali dentro. O
id não é segredo (é um UUID, aparece em URL de API); o segredo continua
sendo os 256 bits depois do ponto, e só o hash do token inteiro vai para
o banco.

## O que o reset garante

- vale uma vez só: o `used_at` é marcado com `UPDATE ... WHERE used_at
  IS NULL`, e quem não mudar linha nenhuma perdeu a corrida;
- expira em `password_reset_ttl_seconds` (30 min);
- pedir de novo invalida os links anteriores ainda não usados;
- usado, derruba TODAS as sessões da conta. Quem pede reset costuma
  suspeitar que alguém entrou, e trocar a senha sem expulsar esse
  alguém não resolveria nada.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import delete, select, update

from app.core.config import get_settings
from app.core.db import system_session, user_session
from app.core.security import hash_password, hash_token, new_opaque_token
from app.models import AuthToken, User
from app.models import Session as SessionModel

log = logging.getLogger("core-api.auth")

PURPOSE = "reset_password"  # o CHECK de 0002 aceita só este nome


class ResetError(Exception):
    """Link inválido, usado ou expirado. Uma mensagem só para os três."""


@dataclass(frozen=True)
class ResetRequest:
    email: str
    name: str | None
    token: str


def _parse(token: str) -> UUID | None:
    user_part, sep, secret = token.partition(".")
    if not sep or len(secret) < 32 or len(token) > 200:
        return None
    try:
        return UUID(user_part)
    except ValueError:
        return None


async def create_reset_token(email: str) -> ResetRequest | None:
    """Gera o link para a conta com este e-mail, se ela existir.

    `None` quando não existe conta ativa. Quem chama NÃO pode tratar os
    dois casos de forma diferente na resposta, senão a rota vira um jeito
    de descobrir quem tem conta.
    """
    settings = get_settings()

    # `core.users` aceita busca por e-mail exato sem usuário (é o que o
    # login faz). `auth_tokens` não, daí as duas sessões.
    async with system_session() as db:
        user = (
            await db.execute(
                select(User.id, User.email, User.name).where(
                    User.email == email,
                    User.deleted_at.is_(None),
                    User.password_hash.is_not(None),
                )
            )
        ).one_or_none()
    if user is None:
        return None

    token = f"{user.id}.{new_opaque_token()}"
    now = datetime.now(UTC)
    async with user_session(user.id) as db:
        # Um link vivo por conta: o pedido novo apaga os anteriores ainda
        # não usados. Os usados ficam, como registro de quando houve reset.
        await db.execute(
            delete(AuthToken).where(
                AuthToken.user_id == user.id,
                AuthToken.purpose == PURPOSE,
                AuthToken.used_at.is_(None),
            )
        )
        db.add(
            AuthToken(
                id=uuid4(),
                user_id=user.id,
                token_hash=hash_token(token),
                purpose=PURPOSE,
                expires_at=now
                + timedelta(seconds=settings.password_reset_ttl_seconds),
            )
        )

    log.info("reset de senha pedido user=%s", user.id)
    return ResetRequest(email=user.email, name=user.name, token=token)


async def reset_password(token: str, new_password: str) -> UUID:
    """Troca a senha e derruba todas as sessões. Devolve o id da conta."""
    user_id = _parse(token)
    if user_id is None:
        raise ResetError

    now = datetime.now(UTC)
    async with user_session(user_id) as db:
        # Marca como usado ANTES de trocar a senha, condicionado a ainda
        # não ter sido usado. Duas abas com o mesmo link: uma muda a
        # linha, a outra recebe zero linhas e sai com erro. Ler e depois
        # gravar deixaria as duas passarem.
        used = await db.execute(
            update(AuthToken)
            .where(
                AuthToken.user_id == user_id,
                AuthToken.token_hash == hash_token(token),
                AuthToken.purpose == PURPOSE,
                AuthToken.used_at.is_(None),
                AuthToken.expires_at > now,
            )
            .values(used_at=now)
            .returning(AuthToken.id)
        )
        if used.scalar_one_or_none() is None:
            raise ResetError

        changed = await db.execute(
            update(User)
            .where(User.id == user_id, User.deleted_at.is_(None))
            .values(password_hash=hash_password(new_password))
            .returning(User.id)
        )
        if changed.scalar_one_or_none() is None:
            # Conta apagada depois do pedido. O `raise` desfaz o `used_at`.
            raise ResetError

        await db.execute(
            update(SessionModel)
            .where(SessionModel.user_id == user_id, SessionModel.revoked_at.is_(None))
            .values(revoked_at=now, revoked_reason="password_reset")
        )

    log.info("senha redefinida por link user=%s, sessoes revogadas", user_id)
    return user_id
