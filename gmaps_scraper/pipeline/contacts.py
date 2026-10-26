"""Contactos de un prospecto (mails, teléfonos, WhatsApp, redes) y lectura de los que aparecen en un texto pegado.

El texto lo pega el usuario desde la página pública del negocio (Facebook, un directorio, un mensaje): acá solo se
interpreta lo que ya tiene, no se visita ninguna página.
"""
from __future__ import annotations

import re
from typing import Optional

KINDS = ("email", "phone", "whatsapp", "instagram", "facebook", "web", "other")
MAX_VALUE = 200
MAX_LABEL = 40

_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")
_EMAIL_FULL = re.compile(_EMAIL.pattern + r"$")
_URL = re.compile(
    r"(?:https?://|www\.)[^\s<>\"')]+|(?:instagram\.com|facebook\.com|fb\.com|wa\.me|linktr\.ee)/[^\s<>\"')]+", re.I)
_HANDLE = re.compile(r"(?<![\w@.])@([A-Za-z0-9._]{2,30})(?![\w@])")
_HANDLE_FULL = re.compile(r"[a-z0-9._]{1,30}$")
# un número: dígitos con, a lo sumo, un par de separadores entre ellos ("(0351) 555-1678")
_NUMBER = re.compile(r"\+?\d(?:[ .\-()]{0,2}\d)+")
_CUIT = re.compile(r"\d{2}-\d{8}-\d$")
_WHATSAPP_WORD = re.compile(r"whats\s*app|wsp|wpp|\bwa\b", re.I)
_IG_SKIP = {"p", "reel", "reels", "explore", "stories", "tv", "accounts", "about"}


def _tidy(text: str) -> str:
    return " ".join(text.split())


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def _site_key(url: str) -> str:
    return re.sub(r"^(?:https?://)?(?:www\.)?", "", url.strip().lower()).rstrip("/")


def clean_contact(kind: str, value: str) -> tuple[str, str]:
    """El valor ordenado y su clave de comparación (dos formas de escribir lo mismo tienen la misma clave).
    Lanza ValueError con un mensaje para el usuario si no sirve."""
    if kind not in KINDS:
        raise ValueError(f"Tipo de contacto desconocido: '{kind}'")
    text = _tidy(str(value or ""))[:MAX_VALUE]
    if not text:
        raise ValueError("Falta el dato")
    if kind == "email":
        text = text.lower()
        if not _EMAIL_FULL.match(text):
            raise ValueError(f"'{text}' no parece un mail")
        return text, f"mail:{text}"
    if kind in ("phone", "whatsapp"):
        digits = _digits(text)
        if not 6 <= len(digits) <= 15:
            raise ValueError(f"'{text}' no parece un teléfono (de 6 a 15 dígitos)")
        return text, f"tel:{digits[-10:]}"  # 0351 202-8082 y +54 9 351 202-8082 son el mismo número
    if kind == "instagram":
        handle = re.sub(r"^(?:https?://)?(?:www\.)?instagram\.com/", "", text.lower()).lstrip("@").split("/")[0].split("?")[0]
        if not _HANDLE_FULL.match(handle):
            raise ValueError(f"'{text}' no parece un usuario de Instagram")
        return f"@{handle}", f"ig:{handle}"
    if kind in ("facebook", "web"):
        if "." not in text or " " in text:
            raise ValueError(f"'{text}' no parece un link")
        return text, f"{'fb' if kind == 'facebook' else 'web'}:{_site_key(text)}"
    return text, f"otro:{text.lower()}"


def clean_label(label: Optional[str]) -> Optional[str]:
    return _tidy(label or "")[:MAX_LABEL] or None


def extract_contacts(text: str, known_phone: Optional[str] = None) -> list[dict]:
    """Los contactos que aparecen en un texto, sin repetir: {"kind", "value", "label"}. Reconoce mails, teléfonos
    (un celular con +54 9 o que dice WhatsApp es "whatsapp"), links de Instagram, Facebook y WhatsApp, @usuarios y
    otros links. Ignora lo que no es un contacto (direcciones, precios, CUIT, fechas). `known_phone`: el teléfono
    que el prospecto ya tiene, para no volver a sumarlo (salvo que el texto diga que además es WhatsApp)."""
    found: dict[str, dict] = {}

    def add(kind: str, value: str) -> None:
        try:
            clean, key = clean_contact(kind, value)
        except ValueError:
            return
        have = found.get(key)
        if have is None:
            found[key] = {"kind": kind, "value": clean, "label": None}
        elif kind == "whatsapp" and have["kind"] == "phone":
            found[key] = {"kind": "whatsapp", "value": clean, "label": None}  # el mismo número, y también es WhatsApp

    rest = text or ""
    for m in _EMAIL.finditer(rest):
        add("email", m.group(0).rstrip("."))
    rest = _EMAIL.sub(" ", rest)

    for m in _URL.finditer(rest):
        url = m.group(0).rstrip(".,;:!?")
        low = url.lower()
        if "wa.me/" in low:
            number = _digits(low.split("wa.me/", 1)[1].split("?")[0])
            if number:
                add("whatsapp", number)
        elif "instagram.com/" in low:
            user = low.split("instagram.com/", 1)[1].split("?")[0].strip("/").split("/")[0]
            if user and user not in _IG_SKIP:
                add("instagram", user)
        elif "facebook.com/" in low or "fb.com/" in low:
            add("facebook", url)
        else:
            add("web", url)
    rest = _URL.sub(" ", rest)

    for m in _HANDLE.finditer(rest):
        add("instagram", m.group(1))
    rest = _HANDLE.sub(" ", rest)

    own = _digits(known_phone or "")[-10:] if known_phone else ""
    for m in _NUMBER.finditer(rest):
        raw = m.group(0)
        digits = _digits(raw)
        if not 8 <= len(digits) <= 13 or _CUIT.match(raw.strip()):
            continue
        before = rest[max(0, m.start() - 24):m.start()]
        is_whatsapp = bool(re.fullmatch(r"549\d{10}", digits)) or bool(_WHATSAPP_WORD.search(before))
        if own and digits[-10:] == own and not is_whatsapp:
            continue
        add("whatsapp" if is_whatsapp else "phone", raw)

    order = {k: i for i, k in enumerate(KINDS)}
    return sorted(found.values(), key=lambda c: order[c["kind"]])
