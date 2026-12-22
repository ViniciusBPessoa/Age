"""PDF com teto de texto e de tempo, não só de páginas."""

from __future__ import annotations

from app.services import pdf_recebido


class _Pagina:
    def __init__(self, texto: str) -> None:
        self._texto = texto

    def extract_text(self) -> str:
        return self._texto


def _com_paginas(monkeypatch, paginas: list[str]) -> None:
    class Leitor:
        is_encrypted = False

        def __init__(self, *_a, **_k) -> None:
            self.pages = [_Pagina(p) for p in paginas]

    monkeypatch.setattr("pypdf.PdfReader", Leitor)


def test_texto_demais_para_a_leitura_e_avisa(monkeypatch) -> None:
    _com_paginas(monkeypatch, ["palavra " * 20_000] * 10)
    r = pdf_recebido.extrair(b"%PDF-1.7")
    assert len(r.texto) <= pdf_recebido.MAXIMO_DE_CARACTERES
    assert r.paginas_lidas == 2
    assert r.truncado


def test_uma_pagina_gigante_tambem_e_cortada(monkeypatch) -> None:
    _com_paginas(monkeypatch, ["x" * 1_000_000])
    r = pdf_recebido.extrair(b"%PDF-1.7")
    assert len(r.texto) == pdf_recebido.MAXIMO_DE_CARACTERES


def test_tempo_demais_para_a_leitura(monkeypatch) -> None:
    _com_paginas(monkeypatch, ["conteúdo da página " * 10] * 40)
    agora = iter(range(0, 1000, 3))
    monkeypatch.setattr(pdf_recebido.time, "monotonic", lambda: next(agora))
    r = pdf_recebido.extrair(b"%PDF-1.7")
    assert 0 < r.paginas_lidas < 40
    assert r.truncado
