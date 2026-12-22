"""O cofre lê com duas chaves e grava dizendo qual usou."""

from __future__ import annotations

import pytest
from age_cofre import DecryptionError, SecretBox, id_da_chave

VELHA, NOVA, OUTRA = "v" * 40, "n" * 40, "o" * 40
CTX = "conv:1"

# Gerado uma vez, com VELHA como atual. Nunca regenere: representa o que
# está no banco de quem já trocou de chave.
V2_FIXO = bytes.fromhex(
    "02521389ccfe6ef919be3241f645c62073a67479f918efb4d64f712341197fb9529bc1a0"
    "8129d6f940f2973ded332445bc11306241d172e58ce091e0e76b65cb0ebfa8487f"
)


def test_sem_troca_em_curso_grava_o_formato_antigo() -> None:
    """Quem volta para a versão anterior do Age continua lendo tudo."""
    assert SecretBox(VELHA).encrypt("oi", CTX)[:1] == b"\x01"


def test_durante_a_troca_le_as_duas_e_grava_na_nova() -> None:
    antigo = SecretBox(VELHA).encrypt("oi", CTX)
    troca = SecretBox(NOVA, VELHA)
    assert troca.decrypt(antigo, CTX) == "oi"

    novo = troca.encrypt("oi", CTX)
    assert novo.startswith(b"\x02" + id_da_chave(NOVA))
    assert novo.startswith(troca.prefixo_atual)
    # Terminada a troca, a nova basta; a antiga não abre.
    assert SecretBox(NOVA).decrypt(novo, CTX) == "oi"
    with pytest.raises(DecryptionError):
        SecretBox(VELHA).decrypt(novo, CTX)


def test_recifrar_troca_a_chave_e_nao_o_conteudo() -> None:
    antigo = SecretBox(VELHA).encrypt_bytes(b"\x00bytes\xff", CTX)
    novo = SecretBox(NOVA, VELHA).recifrar(antigo, CTX)
    assert SecretBox(NOVA).decrypt_bytes(novo, CTX) == b"\x00bytes\xff"
    with pytest.raises(DecryptionError):
        SecretBox(NOVA, OUTRA).recifrar(antigo, CTX)


def test_v2_continua_preso_ao_contexto_e_ao_cabecalho() -> None:
    troca = SecretBox(NOVA, VELHA)
    blob = troca.encrypt("oi", CTX)
    with pytest.raises(DecryptionError):
        troca.decrypt(blob, "conv:2")
    trocado = b"\x02" + id_da_chave(VELHA) + blob[9:]
    with pytest.raises(DecryptionError):
        troca.decrypt(trocado, CTX)


@pytest.mark.parametrize("blob", [b"", b"\x01", b"\x02", b"\x02" * 20, b"\x03" * 60])
def test_blob_estragado_e_erro_conhecido(blob: bytes) -> None:
    with pytest.raises(DecryptionError):
        SecretBox(NOVA, VELHA).decrypt(blob, CTX)


def test_o_id_nao_revela_a_chave() -> None:
    assert len(id_da_chave(NOVA)) == 8
    assert id_da_chave(NOVA) != id_da_chave(VELHA)
    assert id_da_chave(NOVA) not in NOVA.encode()


def test_vetor_fixo_do_v2() -> None:
    assert SecretBox(VELHA).decrypt(V2_FIXO, CTX) == "Olá, chave nova"
