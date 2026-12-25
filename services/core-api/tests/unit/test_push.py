"""A notificação cifrada, contra o exemplo do RFC 8291, e quem pode recebê-la."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from app.adapters import push
from app.adapters.push import Aparelho, Entrega, b64, cifrar, de_b64, enviar
from app.domain.lembretes import Lembrete, endereco_aceito
from tests.security.aparelho import aparelho_de_teste


def test_cifra_igual_ao_exemplo_do_rfc_8291() -> None:
    privada = int.from_bytes(de_b64("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"))
    corpo = cifrar(
        b"When I grow up, I want to be a watermelon",
        de_b64(
            "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8p"
            "ZGH6SRpkNtoIAiw4"
        ),
        de_b64("BTBZMqHH6r4Tts7J_aSIgg"),
        sal=de_b64("DGv6ra1nlYgDCS1FRnbzlw"),
        efemera=ec.derive_private_key(privada, ec.SECP256R1()),
    )
    assert b64(corpo) == (
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIg"
        "Dll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVB"
        "St2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"
    )


@pytest.mark.parametrize(
    "url",
    [
        "https://fcm.googleapis.com/fcm/send/abc",
        "https://updates.push.services.mozilla.com/wpush/v2/abc",
        "https://web.push.apple.com/abc",
        "https://wns2-bl2p.notify.windows.com/w/?token=abc",
    ],
)
def test_servicos_de_verdade_passam(url) -> None:
    assert endereco_aceito(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://fcm.googleapis.com/x",
        "https://redis:6379/x",
        "https://core-api:8000/internal",
        "https://169.254.169.254/latest",
        "https://fcm.googleapis.com.evil.com/x",
        "https://evilfcm.googleapis.com/x",
        "https://fcm.googleapis.com@evil.com/x",
        "https://evil.com/?fcm.googleapis.com",
        "https://fcm.googleapis.com:8080/x",
        "https://push.apple.com.evil.com/x",
        "https://fcm.googleapis.com:abc/x",
        "",
    ],
)
def test_o_servidor_nao_bate_em_endereco_qualquer(url) -> None:
    assert not endereco_aceito(url)


def _aparelho(**mais) -> Aparelho:
    return Aparelho(**{**aparelho_de_teste(), "chave": push.chave_publica(), **mais})


def _servico(status: int, vistos: list[httpx.Request]) -> httpx.MockTransport:
    def responde(pedido: httpx.Request) -> httpx.Response:
        vistos.append(pedido)
        return httpx.Response(status, headers={"Location": "http://redis:6379/"})

    return httpx.MockTransport(responde)


async def test_vai_assinado_e_sem_o_titulo_em_claro() -> None:
    vistos: list[httpx.Request] = []
    r = await enviar(
        _aparelho(),
        {"title": "Consulta sigilosa"},
        validade=600,
        transporte=_servico(201, vistos),
    )
    assert r == Entrega.OK
    (pedido,) = vistos
    assert b"sigilosa" not in pedido.content
    assert pedido.headers["TTL"] == "600"
    token = pedido.headers["Authorization"].split("t=")[1].split(",")[0]
    dados = jwt.decode(token, options={"verify_signature": False})
    assert dados["aud"] == "https://fcm.googleapis.com"


@pytest.mark.parametrize(
    ("status", "esperado"),
    [
        (410, Entrega.ACABOU),
        (404, Entrega.ACABOU),
        (429, Entrega.FALHOU),
        (500, Entrega.FALHOU),
        # Redirecionar levaria o pedido para onde a lista não deixa.
        (302, Entrega.FALHOU),
    ],
)
async def test_o_que_a_resposta_quer_dizer(status, esperado) -> None:
    vistos: list[httpx.Request] = []
    r = await enviar(_aparelho(), {}, validade=1, transporte=_servico(status, vistos))
    assert r == esperado and len(vistos) == 1


async def test_inscrito_com_outra_chave_nem_tenta() -> None:
    vistos: list[httpx.Request] = []
    r = await enviar(
        _aparelho(chave="outra"), {}, validade=1, transporte=_servico(201, vistos)
    )
    assert r == Entrega.ACABOU and not vistos


@pytest.mark.parametrize(
    ("falta", "texto"), [(10, "em 10 min"), (60, "em 1h"), (90, "em 1h30")]
)
def test_o_que_aparece_no_aparelho(falta, texto) -> None:
    agora = datetime(2027, 3, 1, 12, tzinfo=UTC)
    lembrete = Lembrete("e1", "Dentista", agora + timedelta(minutes=falta), "Sala 2")
    m = lembrete.mensagem(agora, ZoneInfo("America/Sao_Paulo"))
    hora = f"{(agora + timedelta(minutes=falta - 180)):%H:%M}"
    assert m["body"] == f"{hora}, {texto}. Sala 2"
    assert m["url"] == "/calendar?evento=e1"
