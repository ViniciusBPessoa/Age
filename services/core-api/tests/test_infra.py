"""O que o Compose promete, conferido no arquivo.

São decisões de segurança que nenhum teste de código enxerga: em qual
endereço uma porta é publicada e quem recebe a credencial do dono das
tabelas. As duas já estiveram erradas (`SEGURANCA.md`, rodada 3).
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

# Na CI a pasta é a do repositório; no `test-core` ela vem montada.
_CANDIDATAS = (*(p / "infra" for p in Path(__file__).parents), Path("/infra"))
INFRA = next((p for p in _CANDIDATAS if (p / "docker-compose.yml").exists()), None)
pytestmark = pytest.mark.skipif(INFRA is None, reason="pasta infra/ não disponível")

DEV, PROD = "docker-compose.yml", "docker-compose.prod.yml"


def servicos(arquivo: str) -> dict[str, dict]:
    assert INFRA is not None
    texto = (INFRA / arquivo).read_text(encoding="utf-8")
    return yaml.safe_load(texto)["services"]


def test_toda_porta_do_dev_fica_na_propria_maquina() -> None:
    """Sem o endereço, o Docker publica em 0.0.0.0, para a rede inteira."""
    soltas = [
        f"{nome}: {porta}"
        for nome, s in servicos(DEV).items()
        for porta in s.get("ports", [])
        if not str(porta).startswith("127.0.0.1:")
    ]
    assert soltas == []


def test_producao_so_publica_o_caddy() -> None:
    assert [n for n, s in servicos(PROD).items() if s.get("ports")] == ["caddy"]


@pytest.mark.parametrize("arquivo", [DEV, PROD])
def test_credencial_do_dono_so_existe_em_servico_que_termina(arquivo) -> None:
    """`age_owner` ignora o RLS: fora de `profiles`, ficaria sempre no ar."""
    for nome, s in servicos(arquivo).items():
        if nome == "postgres":  # cria a role na primeira subida
            continue
        if "AGE_OWNER_PASSWORD" in str(s.get("environment", {})):
            assert s.get("profiles"), f"{nome} fica no ar com a credencial do dono"
