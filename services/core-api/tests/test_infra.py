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


def test_cada_ambiente_tem_o_seu_projeto() -> None:
    """Com o mesmo nome, os dois dividiam o banco: os testes criavam conta no
    de uso, e o `reset` do desenvolvimento o apagaria."""
    assert INFRA is not None
    nomes = {
        arquivo: yaml.safe_load((INFRA / arquivo).read_text(encoding="utf-8"))["name"]
        for arquivo in (DEV, PROD)
    }
    assert nomes == {DEV: "age-dev", PROD: "age"}


def test_todo_smoke_passa_pela_trava() -> None:
    """Antes de qualquer comando: o que cria conta só roda no `age-smoke`."""
    assert INFRA is not None
    smokes = sorted(INFRA.glob("smoke*.sh"))
    assert len(smokes) == 7
    for smoke in smokes:
        linhas = [
            linha
            for linha in smoke.read_text(encoding="utf-8").splitlines()
            if linha.strip() and not linha.startswith("#")
        ]
        assert linhas[:2] == [
            "set -uo pipefail",
            'source "$(dirname "$0")/so-no-smoke.sh"',
        ], smoke.name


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


# Quem precisa falar com quem. Rede é nos dois sentidos, então o par
# aparece uma vez só.
_CONVERSAS = {
    ("caddy", "web"),
    ("core-api", "web"),
    ("ai-worker", "core-api"),
    ("ai-worker-api", "core-api"),
    ("ai-worker", "ai-worker-api"),
    ("ai-worker", "postgres"),
    ("ai-worker-api", "postgres"),
    ("core-api", "postgres"),
    ("ai-worker", "redis"),
    ("ai-worker-api", "redis"),
    ("core-api", "redis"),
    ("core-api", "mailpit"),
    ("core-worker", "postgres"),
    ("core-worker", "redis"),
    # Dividem a rede do banco e a da fila. O core-worker não abre porta.
    ("core-api", "core-worker"),
    ("ai-worker", "core-worker"),
    ("ai-worker-api", "core-worker"),
}


@pytest.mark.parametrize("arquivo", [DEV, PROD])
def test_cada_servico_so_alcanca_o_que_precisa(arquivo) -> None:
    """Quem invadir o web não chega ao banco nem à API interna do worker."""
    no_ar = {n: s for n, s in servicos(arquivo).items() if not s.get("profiles")}
    # Sem `networks`, o serviço cai na rede padrão, que alcança tudo.
    assert [n for n, s in no_ar.items() if not s.get("networks")] == []
    pares = {
        tuple(sorted((a, b)))
        for a, sa in no_ar.items()
        for b, sb in no_ar.items()
        if a != b and set(sa["networks"]) & set(sb["networks"])
    }
    esperados = {p for p in _CONVERSAS if set(p) <= set(no_ar)}
    assert pares == esperados


def test_em_producao_web_banco_e_fila_nao_tem_internet() -> None:
    assert INFRA is not None
    dados = yaml.safe_load((INFRA / PROD).read_text(encoding="utf-8"))
    abertas = {n for n, r in dados["networks"].items() if not (r or {}).get("internal")}
    com_saida = {
        n for n, s in dados["services"].items() if set(s["networks"]) & abertas
    }
    assert com_saida == {
        "caddy",
        "core-api",
        "core-worker",
        "ai-worker",
        "ai-worker-api",
    }
