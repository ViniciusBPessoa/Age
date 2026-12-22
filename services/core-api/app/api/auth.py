"""Rotas de autenticação.

ARQUITETURA.md §4.1. O cookie de refresh é posto e lido AQUI, não no
BFF — o Next só repassa `Set-Cookie` adiante. Isso mantém a decisão de
segurança num lugar só.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.adapters.email import Email, send_email
from app.core.config import get_settings
from app.core.db import system_session
from app.core.deps import CurrentUser, DbSession, client_ip
from app.core.rate_limit import enforce, reset
from app.core.redis import get_redis
from app.core.security import hash_password, needs_rehash
from app.models import Session as SessionModel
from app.models import User, UserPreferences
from app.services.auth import (
    AuthError,
    authenticate,
    issue_session,
    refresh_lock_key,
    revoke_session,
    rotate_refresh_token,
)
from app.services.password_reset import (
    ResetError,
    ResetRequest,
    create_reset_token,
    reset_password,
)

log = logging.getLogger("core-api.auth")
router = APIRouter(prefix="/auth", tags=["auth"])

_REFRESH_COOKIE = "age_refresh"


def _set_refresh_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        _REFRESH_COOKIE,
        token,
        max_age=settings.refresh_token_ttl_seconds,
        httponly=True,  # o JS da página nunca lê
        secure=settings.is_production,
        samesite="lax",
        path="/",
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(_REFRESH_COOKIE, path="/")


def _auth_error(exc: AuthError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"error": {"code": exc.code, "message": exc.message}},
    )


# ---------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------
class RegisterRequest(BaseModel):
    email: EmailStr
    # 10 caracteres em vez de 8: o ganho de segurança é real e o custo
    # para o usuário é desprezível.
    password: str = Field(min_length=10, max_length=200)
    name: str | None = Field(default=None, max_length=120)
    timezone: str = Field(default="America/Sao_Paulo", max_length=60)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class TokenResponse(BaseModel):
    access_token: str
    expires_in: int


class MeResponse(BaseModel):
    id: UUID
    email: str
    name: str | None
    timezone: str
    locale: str
    role: str
    email_verified: bool
    onboarding_step: int


class SessionInfo(BaseModel):
    id: UUID
    device_label: str | None
    ip: str | None
    created_at: datetime
    last_used_at: datetime | None
    is_current: bool


# ---------------------------------------------------------------
# Registro e login
# ---------------------------------------------------------------
@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(
    body: RegisterRequest, request: Request, response: Response
) -> TokenResponse:
    """Cria a conta e já entra.

    Pedir login logo após registrar é atrito sem ganho: a pessoa acabou
    de provar que sabe a senha.

    Limitado por IP: criar conta é barato para quem pede e caro para
    quem hospeda (uma linha em `users`, uma em `user_preferences`, uma
    sessão e um hash de Argon2id, que é deliberadamente lento). Sem
    limite, um laço enche o banco. Só por IP, porque aqui não existe
    conta prévia para contar contra.
    """
    settings = get_settings()
    email = body.email.lower()

    await enforce(
        "register:ip",
        client_ip(request) or "sem-ip",
        settings.rate_limit_register_per_ip,
        "Muitas contas criadas desta rede. Aguarde alguns minutos.",
    )

    # Sessão de sistema: ainda não existe usuário para o RLS.
    async with system_session() as db:
        existing = await db.execute(
            select(User.id).where(User.email == email, User.deleted_at.is_(None))
        )
        ja_existe = HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": {
                    "code": "email_taken",
                    "message": "Já existe uma conta com este e-mail.",
                }
            },
        )
        if existing.scalar_one_or_none() is not None:
            raise ja_existe

        user_id = uuid4()
        db.add(
            User(
                id=user_id,
                email=email,
                password_hash=hash_password(body.password),
                name=body.name,
                timezone=body.timezone,
                # Cota do modo de chave de instância (§3451). Gravada na
                # conta, e não lida da configuração a cada turno, porque
                # é a conta que carrega o limite: mudar o default depois
                # não deve alterar silenciosamente quem já se cadastrou,
                # e liberar uma conta é um UPDATE aqui.
                #
                # `None` quando o default é 0, porque "ilimitado" é NULL
                # na coluna — não o número zero, que leria como "nenhum
                # uso permitido".
                monthly_quota_usd=(
                    Decimal(str(settings.default_monthly_quota_usd))
                    if settings.default_monthly_quota_usd > 0
                    else None
                ),
            )
        )
        # Preferências com os defaults do esquema, criadas junto: evita
        # checar "existe?" em toda leitura depois.
        db.add(UserPreferences(user_id=user_id))
        try:
            await db.flush()
        except IntegrityError as exc:
            # Dois cadastros ao mesmo tempo passam os dois pela consulta
            # acima, e o índice único decide.
            raise ja_existe from exc

        user = (await db.execute(select(User).where(User.id == user_id))).scalar_one()
        pair = await issue_session(
            db,
            user,
            device_label=_device_label(request),
            ip=client_ip(request),
            user_agent=request.headers.get("User-Agent"),
        )

    _set_refresh_cookie(response, pair.refresh_token)
    log.info("conta criada user=%s", user_id)
    return TokenResponse(
        access_token=pair.access_token,
        expires_in=settings.access_token_ttl_seconds,
    )


@router.post("/login")
async def login(
    body: LoginRequest, request: Request, response: Response
) -> TokenResponse:
    """Autentica e abre sessão.

    **Limitado em duas dimensões** (§9.1), e as duas são necessárias por
    motivos diferentes:

    - **por e-mail**, que é o que contém força bruta contra UMA conta.
      Sem isto, uma lista de senhas comuns roda contra o e-mail à
      vontade. O Argon2id torna cada tentativa lenta, mas lento vezes
      ilimitado ainda é ilimitado;
    - **por IP**, mais folgado, que contém a varredura de MUITAS contas
      a partir de uma origem — o caso que o limite por e-mail não vê,
      porque cada e-mail tem só uma ou duas tentativas.

    O limite por IP é maior de propósito: NAT doméstico e rede de
    faculdade compartilham IP entre pessoas, e bloquear a rede inteira
    porque alguém errou a senha seria pior que o ataque.

    A contagem é anterior à verificação da senha, porque é a tentativa
    que precisa ser contada — contar só o erro deixaria passar o ataque
    que acerta.
    """
    settings = get_settings()
    email = body.email.lower()
    ip = client_ip(request) or "sem-ip"

    await enforce(
        "login:email",
        email,
        settings.rate_limit_login_per_email,
        "Muitas tentativas de entrada nesta conta. Aguarde alguns "
        "minutos e tente de novo.",
    )
    await enforce(
        "login:ip",
        ip,
        settings.rate_limit_login_per_ip,
        "Muitas tentativas de entrada desta rede. Aguarde alguns "
        "minutos e tente de novo.",
    )

    async with system_session() as db:
        try:
            user = await authenticate(db, email, body.password)
        except AuthError as exc:
            raise _auth_error(exc) from exc

        # Parâmetros de hash evoluem; o login é o momento natural de
        # reescrever com os atuais.
        if user.password_hash and needs_rehash(user.password_hash):
            user.password_hash = hash_password(body.password)

        user.last_login_at = datetime.now(UTC)
        pair = await issue_session(
            db,
            user,
            device_label=_device_label(request),
            ip=client_ip(request),
            user_agent=request.headers.get("User-Agent"),
        )

    # Acertou a senha: a contagem do e-mail zera. Quem está testando
    # senhas não chega aqui, e sem isto alguém que erra quatro vezes e
    # acerta na quinta continuaria a um erro do bloqueio.
    #
    # O limite por IP NÃO é zerado: um login certo não prova nada sobre
    # a origem, e zerar daria a quem tem uma conta válida um jeito de
    # limpar o contador entre rajadas contra outras contas.
    await reset("login:email", email)

    _set_refresh_cookie(response, pair.refresh_token)
    return TokenResponse(
        access_token=pair.access_token,
        expires_in=settings.access_token_ttl_seconds,
    )


@router.post("/refresh")
async def refresh(request: Request, response: Response) -> TokenResponse:
    """Renova o access token. Chamado pelo BFF, não pelo browser.

    O lock no Redis resolve a corrida de §4.1.2: várias chamadas
    paralelas recebendo 401 juntas tentariam rotacionar ao mesmo tempo
    e, com rotação estrita, invalidariam a sessão legítima.

    O limite aqui é largo (§9.1) e existe contra outra coisa: esta rota
    é o caminho de quem tem um refresh token roubado e quer descobrir se
    ainda vale. Apertar demais quebraria o uso legítimo, porque o BFF
    chama isto a cada access token expirado — várias abas renovando ao
    mesmo tempo é normal.
    """
    settings = get_settings()

    await enforce(
        "refresh:ip",
        client_ip(request) or "sem-ip",
        settings.rate_limit_refresh_per_ip,
        "Muitas renovações de sessão. Aguarde um momento.",
    )

    token = request.cookies.get(_REFRESH_COOKIE)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "error": {
                    "code": "no_refresh_token",
                    "message": "Sessão não encontrada. Entre novamente.",
                }
            },
        )

    from app.core.security import hash_token

    redis = get_redis()
    lock_key = refresh_lock_key(hash_token(token))
    got_lock = await redis.set(lock_key, "1", nx=True, ex=5)

    if not got_lock:
        # Outra requisição está rotacionando. Esperar o resultado dela é
        # melhor que competir.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": {
                    "code": "refresh_in_progress",
                    "message": "Renovação em andamento. Tente novamente.",
                }
            },
            headers={"Retry-After": "1"},
        )

    try:
        async with system_session() as db:
            pair = await rotate_refresh_token(
                db,
                redis,
                token,
                ip=client_ip(request),
                user_agent=request.headers.get("User-Agent"),
            )
    except AuthError as exc:
        _clear_refresh_cookie(response)
        raise _auth_error(exc) from exc
    finally:
        await redis.delete(lock_key)

    # Vazio quando a corrida foi resolvida devolvendo o par vigente: o
    # cookie já está correto, não reescrever.
    if pair.refresh_token:
        _set_refresh_cookie(response, pair.refresh_token)

    return TokenResponse(
        access_token=pair.access_token,
        expires_in=settings.access_token_ttl_seconds,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(user: CurrentUser, db: DbSession, response: Response) -> None:
    await revoke_session(db, user.session_id, reason="logout")
    _clear_refresh_cookie(response)


# ---------------------------------------------------------------
# Reset de senha
# ---------------------------------------------------------------
class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    # A mesma regra do cadastro: o reset não pode ser o atalho para uma
    # senha mais fraca do que a conta aceitaria na criação.
    new_password: str = Field(min_length=10, max_length=200)


_FORGOT_OK = {
    "ok": True,
    "message": "Se existir uma conta com este e-mail, enviamos um link "
    "para criar uma senha nova. Ele vale por 30 minutos.",
}


async def _send_reset_email(req: ResetRequest) -> None:
    settings = get_settings()
    link = f"{settings.public_base_url.rstrip('/')}/redefinir-senha?token={req.token}"
    saudacao = f"Olá, {req.name}." if req.name else "Olá."
    await send_email(
        Email(
            to=req.email,
            subject="Age: criar uma senha nova",
            body=(
                f"{saudacao}\n\n"
                "Alguém pediu para redefinir a senha da sua conta no Age. "
                "Para criar uma senha nova, abra o link abaixo:\n\n"
                f"{link}\n\n"
                "O link vale por 30 minutos e funciona uma vez só. Ao trocar "
                "a senha, todos os dispositivos conectados à sua conta saem.\n\n"
                "Se não foi você, ignore este e-mail: sua senha continua a "
                "mesma.\n"
            ),
        )
    )


async def _reset_flow(email: str) -> None:
    """Gera o link e manda o e-mail, fora do tempo da resposta.

    Roda depois de a resposta sair, sem ninguém para receber um erro:
    falha aqui é registrada e só.
    """
    try:
        req = await create_reset_token(email)
        if req is not None:
            await _send_reset_email(req)
    except Exception:
        log.exception("falha no fluxo de reset de senha")


@router.post("/password/forgot", status_code=status.HTTP_202_ACCEPTED)
async def forgot_password(
    body: ForgotPasswordRequest, request: Request, background: BackgroundTasks
) -> dict:
    """Manda o link de reset, se a conta existir.

    **A resposta é a mesma exista a conta ou não**, no corpo, no status e
    no tempo: o e-mail sai numa tarefa depois da resposta. Responder 404,
    ou demorar mais quando há SMTP para falar, diria a quem pergunta
    quais e-mails têm conta no Age.

    O limite é contado antes de saber se a conta existe, pelo mesmo
    motivo: contar só os e-mails reais também vazaria a informação.
    """
    settings = get_settings()
    email = body.email.lower()

    await enforce(
        "reset:email",
        email,
        settings.rate_limit_reset_request_per_email,
        "Muitos pedidos para este e-mail. Confira a caixa de entrada (e o "
        "spam) ou tente de novo mais tarde.",
    )
    await enforce(
        "reset:ip",
        client_ip(request) or "sem-ip",
        settings.rate_limit_reset_request_per_ip,
        "Muitos pedidos desta rede. Aguarde alguns minutos.",
    )

    # Tudo que depende de a conta existir (buscar, gravar o token, falar
    # com o SMTP) vai para depois da resposta. Aqui dentro o caminho é o
    # mesmo para e-mail real e inventado.
    background.add_task(_reset_flow, email)
    return _FORGOT_OK


@router.post("/password/reset", status_code=status.HTTP_204_NO_CONTENT)
async def confirm_password_reset(
    body: ResetPasswordRequest, request: Request, response: Response
) -> None:
    """Troca a senha com o link do e-mail e derruba todas as sessões.

    Não entra na conta automaticamente: a pessoa faz login com a senha
    nova. Assim o link sozinho (que pode ter sido encaminhado ou ficado
    aberto num computador alheio) nunca vira uma sessão.
    """
    settings = get_settings()
    await enforce(
        "reset-confirm:ip",
        client_ip(request) or "sem-ip",
        settings.rate_limit_reset_confirm_per_ip,
        "Muitas tentativas. Aguarde alguns minutos.",
    )

    try:
        await reset_password(body.token, body.new_password)
    except ResetError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": {
                    "code": "invalid_reset_token",
                    "message": "Este link é inválido, já foi usado ou "
                    "expirou. Peça um novo.",
                }
            },
        ) from exc

    # O navegador que trocou a senha também sai: a sessão dele, se havia,
    # acabou de ser revogada junto com as outras.
    _clear_refresh_cookie(response)


# ---------------------------------------------------------------
# Perfil e sessões
# ---------------------------------------------------------------
@router.get("/me")
async def me(user: CurrentUser, db: DbSession) -> MeResponse:
    row = (
        await db.execute(select(User).where(User.id == user.id))
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error": {
                    "code": "user_not_found",
                    "message": "Conta não encontrada.",
                }
            },
        )
    return MeResponse(
        id=row.id,
        email=row.email,
        name=row.name,
        timezone=row.timezone,
        locale=row.locale,
        role=row.role,
        email_verified=row.email_verified,
        onboarding_step=row.onboarding_step,
    )


class UpdateMeRequest(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    timezone: str | None = Field(default=None, max_length=60)
    onboarding_step: int | None = Field(default=None, ge=0, le=3)


@router.patch("/me")
async def update_me(
    body: UpdateMeRequest, user: CurrentUser, db: DbSession
) -> MeResponse:
    values = {k: v for k, v in body.model_dump(exclude_none=True).items()}
    if values:
        await db.execute(update(User).where(User.id == user.id).values(**values))
    return await me(user, db)


@router.get("/sessions")
async def list_sessions(user: CurrentUser, db: DbSession) -> list[SessionInfo]:
    rows = await db.execute(
        select(SessionModel)
        .where(SessionModel.user_id == user.id, SessionModel.revoked_at.is_(None))
        .order_by(SessionModel.created_at.desc())
    )
    return [
        SessionInfo(
            id=s.id,
            device_label=s.device_label,
            ip=s.ip,
            created_at=s.created_at,
            last_used_at=s.last_used_at,
            is_current=(s.id == user.session_id),
        )
        for s in rows.scalars()
    ]


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_one(
    session_id: UUID, user: CurrentUser, db: DbSession, response: Response
) -> None:
    await revoke_session(db, session_id, reason="revoked_by_user")
    if session_id == user.session_id:
        _clear_refresh_cookie(response)


# ---------------------------------------------------------------
def _device_label(request: Request) -> str:
    """Rótulo legível para a lista de dispositivos.

    Heurística simples e suficiente: o objetivo é a pessoa reconhecer
    "foi este aparelho", não identificar o navegador com precisão.
    """
    ua = request.headers.get("User-Agent", "")
    if not ua:
        return "Dispositivo desconhecido"

    system = "Windows" if "Windows" in ua else (
        "macOS" if "Mac OS" in ua else (
            "Android" if "Android" in ua else (
                "iOS" if ("iPhone" in ua or "iPad" in ua) else (
                    "Linux" if "Linux" in ua else "Sistema desconhecido"
                )
            )
        )
    )
    browser = "Edge" if "Edg/" in ua else (
        "Chrome" if "Chrome" in ua else (
            "Firefox" if "Firefox" in ua else (
                "Safari" if "Safari" in ua else "Navegador"
            )
        )
    )
    return f"{browser} no {system}"
