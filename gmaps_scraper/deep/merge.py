"""Unificación de etiquetas parecidas ("demora del turno", "turno con mucha demora") por rubro y tema.

El clasificador describe cada problema con sus palabras, así que el mismo problema aparece con muchas
etiquetas. Para contar cuántos negocios lo sufren hay que agruparlas. Es incremental: los grupos ya
calculados para el rubro se guardan y se pasan como "existentes", y solo se envían las etiquetas nuevas.

Es un paso de mejor esfuerzo: si el modelo falla, cada etiqueta queda como su propio grupo y el informe
igual sale.
"""
from __future__ import annotations

import logging
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Callable, Iterable, Optional

from gmaps_scraper.deep.classifier import Cancelled, JsonFailure, TokenLimiter, call_with_limits, normalize_label
from gmaps_scraper.deep.taxonomy import THEME_BY_CODE
from gmaps_scraper.llm.client import ChatClient

log = logging.getLogger(__name__)

CHUNK = 100                  # etiquetas nuevas por llamada
MIN_CHUNK = 10               # por debajo de esto no se sigue partiendo ante un JSON inválido
OUT_BASE_TOKENS = 900        # razonamiento + estructura
OUT_PER_LABEL = 10

SYSTEM = "Unificás etiquetas de problemas que los clientes describen en reseñas negativas de negocios locales."
# Medido con etiquetas reales: sin la regla de "solo sinónimos" el modelo junta todo un tema en un grupo
# (30 etiquetas de trato, incluidas esperas, en "trato grosero"). Con reasoning_effort medium se queda sin
# tokens y el JSON falla: low alcanza.
RULES = """Agrupá SOLO las etiquetas que dicen lo mismo con otras palabras (sinónimos o variantes del mismo hecho). Si dos etiquetas describen hechos distintos, van en grupos distintos aunque sean del mismo tema: "recepcionista grosera" y "veterinario sin empatía" son grupos distintos; "personal grosero" y "trato descortés" van juntos. Una etiqueta que en realidad habla de otra cosa (por ejemplo una espera dentro del tema trato) forma su propio grupo. Preferí varios grupos chicos antes que uno grande que mezcle cosas distintas. Cada grupo lleva un nombre corto (2-6 palabras, minúsculas) que diga qué le pasa al cliente. Si una etiqueta corresponde a un grupo existente, usá ese nombre exacto.
JSON: {"g":[["nombre del grupo",[números de etiqueta]]]}"""


@dataclass
class MergeStats:
    calls: int = 0
    labels: int = 0
    groups: int = 0
    json_failures: int = 0
    fallbacks: int = 0       # etiquetas que quedaron sin agrupar porque el modelo falló


def build_messages(sector: str, theme: int, known: list[str], labels: list[tuple[str, int]]) -> list[dict]:
    listing = "\n".join(f"{i} {label} ({count})" for i, (label, count) in enumerate(labels, start=1))
    existing = " | ".join(known) if known else "ninguno"
    user = (f"Rubro: {sector}. Tema: {THEME_BY_CODE[theme].title}.\n{RULES}\n\n"
            f"Grupos existentes: {existing}\n\nEtiquetas (número, etiqueta, menciones):\n{listing}")
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


def parse_groups(parsed: object, labels: list[str]) -> dict[str, str]:
    """{etiqueta: nombre del grupo}. Cada etiqueta va a un solo grupo (el primero que la nombre); las que el
    modelo no asignó quedan como su propio grupo."""
    mapping: dict[str, str] = {}
    groups = parsed.get("g") if isinstance(parsed, dict) else None
    for entry in groups if isinstance(groups, list) else []:
        if not isinstance(entry, (list, tuple)) or len(entry) < 2 or not isinstance(entry[1], list):
            continue
        name = normalize_label(entry[0])
        if not name:
            continue
        for n in entry[1]:
            if isinstance(n, int) and 1 <= n <= len(labels) and labels[n - 1] not in mapping:
                mapping[labels[n - 1]] = name
    for label in labels:
        mapping.setdefault(label, label)
    return mapping


class LabelMerger:
    def __init__(self, client: ChatClient, limiter: TokenLimiter, chunk: int = CHUNK, reasoning_effort: Optional[str] = "low") -> None:
        self.client, self.limiter, self.chunk = client, limiter, chunk
        self.reasoning_effort = reasoning_effort
        self.stats = MergeStats()
        self.on_usage: Optional[Callable[[int], None]] = None  # tokens que contaron para el cupo de Groq

    def _merge_chunk(self, sector: str, theme: int, known: list[str], labels: list[tuple[str, int]]) -> dict[str, str]:
        names = [label for label, _ in labels]
        extra = {"reasoning_effort": self.reasoning_effort} if self.reasoning_effort else None
        try:
            res = call_with_limits(self.client, self.limiter, build_messages(sector, theme, known, labels),
                                   OUT_BASE_TOKENS + OUT_PER_LABEL * len(labels), extra=extra, on_usage=self.on_usage)
        except JsonFailure:
            self.stats.json_failures += 1
            if len(labels) > MIN_CHUNK:
                half = len(labels) // 2
                first = self._merge_chunk(sector, theme, known, labels[:half])
                return {**first, **self._merge_chunk(sector, theme, sorted(set(known) | set(first.values())), labels[half:])}
            res = None
        except Cancelled:
            raise  # detener o quedarse sin cupo no es un fallo: no se guardan grupos de una sola etiqueta
        except Exception as exc:  # noqa: BLE001 - unificar es opcional: cualquier otro error deja las etiquetas como están
            log.warning("No se pudieron unificar etiquetas (%s): %s", THEME_BY_CODE[theme].key, exc)
            res = None
        if res is None:
            self.stats.fallbacks += len(labels)
            return {label: label for label in names}
        self.stats.calls += 1
        return parse_groups(res.parsed, names)

    def merge(
        self,
        sector: str,
        problems: Iterable[dict],
        known: dict[tuple[int, str], str],
        should_stop: Optional[Callable[[], bool]] = None,
    ) -> dict[tuple[int, str], str]:
        """Agrupa las etiquetas de `problems` que todavía no están en `known` ({(tema, etiqueta): grupo}).
        Devuelve solo las asignaciones nuevas."""
        pending: dict[int, Counter] = defaultdict(Counter)
        for p in problems:
            if (p["theme"], p["label"]) not in known:
                pending[p["theme"]][p["label"]] += 1
        new: dict[tuple[int, str], str] = {}
        for theme, counts in sorted(pending.items()):
            existing = sorted({group for (t, _), group in known.items() if t == theme})
            ranked = counts.most_common()          # las más mencionadas primero: le dan nombre a los grupos
            if len(ranked) == 1 and not existing:  # una sola etiqueta y nada con qué compararla
                new[(theme, ranked[0][0])] = ranked[0][0]
                continue
            for i in range(0, len(ranked), self.chunk):
                if should_stop and should_stop():
                    return new
                mapping = self._merge_chunk(sector, theme, existing, ranked[i:i + self.chunk])
                for label, group in mapping.items():
                    new[(theme, label)] = group
                existing = sorted(set(existing) | set(mapping.values()))
            self.stats.labels += len(ranked)
        self.stats.groups = len(set(new.values()))
        return new


def apply_groups(problems: list[dict], groups: dict[tuple[int, str], str]) -> list[dict]:
    """Agrega `group` a cada problema (la etiqueta misma si no tiene grupo)."""
    return [{**p, "group": groups.get((p["theme"], p["label"]), p["label"])} for p in problems]

