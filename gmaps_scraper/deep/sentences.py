"""Corte de reseñas en oraciones numeradas.

El modelo no copia citas: devuelve los números de las oraciones que evidencian cada problema y la cita
se arma después con el texto exacto. Así no hay citas inventadas y la respuesta gasta menos tokens.
"""
from __future__ import annotations

import re
import textwrap

MAX_CHARS = 450        # tope de texto por reseña que se envía al modelo (cuida los tokens)
MIN_SENTENCE = 12      # los fragmentos más cortos se pegan a la oración anterior
MAX_SENTENCES = 12
LONG_SENTENCE = 160    # las oraciones más largas se cortan en sus comas: si no, el modelo cita oraciones que no existen

_SPLIT = re.compile(r"(?<=[.!?…])\s+|\n+")
_CLAUSE = re.compile(r"(?<=[,;:])\s+")


def _clauses(sentence: str) -> list[str]:
    """Una oración larga en tramos de hasta LONG_SENTENCE caracteres: corta después de una coma y, si un
    tramo no tiene comas, entre palabras."""
    if len(sentence) <= LONG_SENTENCE:
        return [sentence]
    chunks = [piece for clause in _CLAUSE.split(sentence)
              for piece in textwrap.wrap(clause, LONG_SENTENCE, break_long_words=False, break_on_hyphens=False)]
    pieces, current = [], ""
    for chunk in chunks:
        if current and len(current) + 1 + len(chunk) > LONG_SENTENCE:
            pieces.append(current)
            current = chunk
        else:
            current = f"{current} {chunk}" if current else chunk
    return pieces + [current] if current else pieces


def split_sentences(text: str) -> list[str]:
    """Oraciones de la reseña, con los fragmentos muy cortos unidos y un tope de largo total."""
    sentences: list[str] = []
    total = 0
    parts = (re.sub(r"\s+", " ", raw).strip() for raw in _SPLIT.split((text or "").strip()))
    for part in (clause for p in parts if p for clause in _clauses(p)):
        if sentences and len(part) < MIN_SENTENCE:
            sentences[-1] += " " + part
        else:
            sentences.append(part)
        total += len(part)
        if total >= MAX_CHARS or len(sentences) >= MAX_SENTENCES:
            break
    if len(sentences) >= 2 and len(sentences[0]) < MIN_SENTENCE:  # fragmento inicial corto: se une a la siguiente
        sentences[1] = sentences[0] + " " + sentences[1]
        sentences.pop(0)
    return [s[:MAX_CHARS] for s in sentences]


def format_review(index: int, sentences: list[str]) -> str:
    """Bloque de la reseña para el prompt: '#3' y una línea por oración, numeradas desde 1."""
    return f"#{index}\n" + "\n".join(f"{n} {s}" for n, s in enumerate(sentences, start=1))
