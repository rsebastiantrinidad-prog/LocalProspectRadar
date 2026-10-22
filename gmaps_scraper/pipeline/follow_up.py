"""Seguimiento de prospectos: cuándo un prospecto pide que lo vuelvas a contactar.

Dos avisos, sobre los prospectos que están en una columna abierta (las de siempre: pendiente, contactado,
propuesta enviada; cada lista elige cuáles de las suyas lo son):

- **due** ("volver a contactar"): llegó la fecha que agendaste y todavía no anotaste nada desde ese día.
- **stale** ("sin novedades"): pasaron más de 48 h desde la última nota (o desde el último cambio de columna, si
  ya no está en la de entrada) y no hay una fecha agendada a futuro. Agendar una fecha es la forma de decir "lo tengo
  presente, avisame ese día": mientras tanto, el aviso de 48 h no molesta.

Las fechas agendadas son días locales (lo que se elige en el calendario); las notas y los cambios se guardan en UTC.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional

FOLLOW_UP_HOURS = 48
OPEN_STATUSES = ("pendiente", "contactado", "propuesta")
PRIORITIES = ("alta", "media", "baja")
MAX_TAGS = 8
MAX_TAG_LENGTH = 30


def _parse(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def follow_up(status: str, status_updated_at: Optional[str], note_at: Optional[str], next_contact: Optional[str],
              now: Optional[datetime] = None, *, is_open: Optional[bool] = None,
              is_entry: Optional[bool] = None) -> Optional[dict]:
    """El aviso de seguimiento de un prospecto, o None si no hace falta hacer nada todavía. `is_open` / `is_entry`
    dicen cómo es su columna (sin decirlo, se toman las de siempre)."""
    if not (is_open if is_open is not None else status in OPEN_STATUSES):
        return None
    if is_entry is None:
        is_entry = status == "pendiente"
    now = now or datetime.now(timezone.utc)
    today = now.astimezone().date()
    last_note = _parse(note_at)

    if next_contact:
        try:
            day = date.fromisoformat(next_contact)
        except ValueError:
            day = None
        if day is not None:
            contacted_since = last_note is not None and last_note.astimezone().date() >= day
            if not contacted_since:
                if day <= today:
                    return {"kind": "due", "date": day.isoformat(), "days_late": (today - day).days}
                return None  # agendado a futuro: no avisar antes de tiempo

    moved = _parse(status_updated_at) if not is_entry else None
    activity = [t for t in (last_note, moved) if t is not None]
    if not activity:
        return None  # en la de entrada y sin notas: todavía no empezó el seguimiento
    last = max(activity)
    hours = (now - last).total_seconds() / 3600
    if hours >= FOLLOW_UP_HOURS:
        return {"kind": "stale", "since": last.isoformat(), "hours": int(hours)}
    return None


def clean_tags(tags: list[str]) -> list[str]:
    """Tags como los escribió el usuario, sin espacios de más ni repetidos (sin distinguir mayúsculas)."""
    out: list[str] = []
    seen: set[str] = set()
    for tag in tags:
        text = " ".join(str(tag).split())[:MAX_TAG_LENGTH].strip()
        if text and text.casefold() not in seen:
            seen.add(text.casefold())
            out.append(text)
    if len(out) > MAX_TAGS:
        raise ValueError(f"Hasta {MAX_TAGS} tags por prospecto")
    return out


def clean_date(value: Optional[str]) -> Optional[str]:
    """Fecha agendada (AAAA-MM-DD). Vacío = sin fecha."""
    if not value:
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise ValueError(f"Fecha inválida: '{value}' (usá AAAA-MM-DD)") from exc
