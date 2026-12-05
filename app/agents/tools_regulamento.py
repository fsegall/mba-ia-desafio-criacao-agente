"""Tool do especialista de regulamento.

Fatia dados/regulamento.md por capítulo e devolve só o(s) capítulo(s) que
batem com o tema perguntado - nunca o documento inteiro, e nunca capítulos de
outros assuntos. É a Garantia 4: o regulamento é consultado, não carregado
no histórico da sessão.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

REGULAMENTO_PATH = Path(__file__).resolve().parent.parent.parent / "dados" / "regulamento.md"


@lru_cache(maxsize=1)
def _capitulos() -> tuple[dict, ...]:
    texto = REGULAMENTO_PATH.read_text(encoding="utf-8")
    partes = re.split(r"\n(?=## )", texto)
    capitulos = []
    for parte in partes:
        parte = parte.strip()
        if not parte:
            continue
        primeira_linha = parte.splitlines()[0].lstrip("#").strip()
        capitulos.append({"titulo": primeira_linha, "texto": parte})
    return tuple(capitulos)


def consultar_regulamento(tema: str) -> dict:
    """Busca, no regulamento interno do condomínio, o(s) capítulo(s) relacionados ao tema pedido.

    Devolve só os capítulos relevantes ao tema, nunca o regulamento inteiro -
    perguntas sobre assuntos não relacionados não trazem texto de outros
    capítulos.

    Args:
        tema (str): palavras-chave do assunto perguntado (ex: "piscina horario domingo").
    Returns:
        dict: {"encontrado": bool, "capitulos": [texto dos capítulos relevantes]}.
    """
    termos = [t for t in re.split(r"\W+", tema.lower()) if len(t) > 2]
    pontuados = []
    for capitulo in _capitulos():
        texto_lower = capitulo["texto"].lower()
        pontos = sum(texto_lower.count(termo) for termo in termos)
        if pontos > 0:
            pontuados.append((pontos, capitulo["texto"]))

    if not pontuados:
        return {"encontrado": False, "capitulos": []}

    pontuados.sort(key=lambda par: par[0], reverse=True)
    return {"encontrado": True, "capitulos": [texto for _, texto in pontuados[:2]]}
