"""Buscar contactos en el sitio web propio de un negocio: la página de inicio y, como mucho, unas pocas de
"Contacto" / "Nosotros" del mismo sitio. Lo pide el usuario para un prospecto; se respeta el robots.txt del sitio y
solo se leen páginas públicas.

Se toman los mails (enlaces `mailto:`, texto visible y datos estructurados), los teléfonos de enlaces `tel:`, el
WhatsApp de enlaces wa.me y los perfiles de Instagram y Facebook enlazados. Los números sueltos del texto no: en un
sitio hay precios, códigos y CUIT que se confundirían con teléfonos.
"""
from __future__ import annotations

import ipaddress
import json
import re
import socket
from html.parser import HTMLParser
from typing import Callable, Optional
from urllib.parse import parse_qs, unquote, urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx

from gmaps_scraper.pipeline.contacts import KINDS, clean_contact

# url -> (url final después de redirecciones, html). Lanza una excepción si no se pudo leer.
PageFetcher = Callable[[str], tuple[str, str]]

USER_AGENT = "LocalProspectRadar/1.3 (busca el mail de contacto publicado en el sitio)"
MAX_PAGES = 4
MAX_BYTES = 2_000_000
CONTACT_WORDS = ("contact", "nosotros", "about", "quienes", "empresa", "ubicacion", "sucursal", "donde-estamos")
SOCIAL_HOSTS = ("facebook.com", "fb.com", "instagram.com", "wa.me", "whatsapp.com", "linktr.ee", "tiktok.com",
                "twitter.com", "x.com", "youtube.com", "linkedin.com")

_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")
_AT = re.compile(r"\s*[\[\(\{]\s*(?:at|arroba)\s*[\]\)\}]\s*", re.I)
_DOT = re.compile(r"\s*[\[\(\{]\s*(?:dot|punto)\s*[\]\)\}]\s*", re.I)
# lo que parece mail pero no es de contacto: archivos (logo@2x.png), servicios del armador del sitio, ejemplos
_JUNK_EMAIL = re.compile(
    r"\.(?:png|jpe?g|gif|webp|svg|css|js)$|@(?:sentry|[\w.-]*wixpress|example|domain|email|tu-?dominio|"
    r"yourdomain|dominio|mysite|sitio)\.|^(?:user|usuario|nombre|name|tu|your|email|correo)@", re.I)
_SOCIAL_SKIP = re.compile(r"sharer|share\.php|/share|dialog/|plugins/|/tr\?|intent/|/p/|/reel/|/explore/", re.I)


class SiteError(Exception):
    """El sitio no se pudo leer; el mensaje es para el usuario."""


def _check_public(url: str) -> None:
    """Solo sitios públicos: nada de la red local ni del propio equipo."""
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise SiteError("El link no es de un sitio web (tiene que empezar con http)")
    try:
        infos = socket.getaddrinfo(parts.hostname, None)
    except socket.gaierror as exc:
        raise SiteError(f"No existe el sitio {parts.hostname}") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise SiteError("Ese link apunta a una dirección interna, no a un sitio público")


def http_page(url: str) -> tuple[str, str]:
    """Lee una página (siguiendo redirecciones, cada salto revisado) y devuelve (url final, html)."""
    _check_public(url)
    with httpx.Client(timeout=8, follow_redirects=True, headers={"User-Agent": USER_AGENT},
                      event_hooks={"request": [lambda req: _check_public(str(req.url))]}) as client:
        with client.stream("GET", url) as r:
            r.raise_for_status()
            kind = r.headers.get("content-type", "")
            if kind and "html" not in kind and "text" not in kind:
                raise SiteError("Ese link no es una página web")
            body = b""
            for chunk in r.iter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    break
            return str(r.url), body.decode(r.encoding or "utf-8", errors="replace")


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []  # (href, texto del enlace)
        self.text: list[str] = []
        self.data: list[str] = []               # JSON-LD (datos estructurados del negocio)
        self._skip = 0
        self._ld = False
        self._href: Optional[str] = None
        self._link_text: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style", "noscript"):
            self._skip += 1
            self._ld = tag == "script" and (a.get("type") or "").lower() == "application/ld+json"
        elif tag == "a" and a.get("href"):
            self._href, self._link_text = a["href"], []

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self._skip:
            self._skip -= 1
            self._ld = False
        elif tag == "a" and self._href is not None:
            self.links.append((self._href, " ".join(self._link_text)))
            self._href = None

    def handle_data(self, data):
        if self._ld:
            self.data.append(data)
        elif not self._skip:
            self.text.append(data)
            if self._href is not None:
                self._link_text.append(data)


def _emails_in(text: str) -> list[str]:
    text = _DOT.sub(".", _AT.sub("@", text))
    return [m.group(0).rstrip(".").lower() for m in _EMAIL.finditer(text)]


def _ld_emails(chunks: list[str]) -> list[str]:
    out: list[str] = []

    def walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k.lower() == "email" and isinstance(v, str):
                    out.extend(_emails_in(v.replace("mailto:", "")))
                else:
                    walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    for chunk in chunks:
        try:
            walk(json.loads(chunk))
        except ValueError:
            continue
    return out


def _host(url: str) -> str:
    return (urlparse(url).hostname or "").lower().removeprefix("www.")


def is_social(url: str) -> bool:
    host = _host(url)
    return any(host == s or host.endswith("." + s) for s in SOCIAL_HOSTS)


def _contacts_in(page: _Page, base: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for href, _ in page.links:
        href = href.strip()
        low = href.lower()
        if low.startswith("mailto:"):
            found += [("email", e) for e in _emails_in(unquote(href[7:].split("?")[0]))]
        elif low.startswith("tel:"):
            number = unquote(href[4:])
            digits = re.sub(r"\D", "", number)
            found.append(("whatsapp" if re.fullmatch(r"549\d{10}", digits) else "phone", number))
        elif "wa.me/" in low:
            found.append(("whatsapp", re.sub(r"\D", "", low.split("wa.me/", 1)[1].split("?")[0])))
        elif "whatsapp.com/send" in low:
            phone = parse_qs(urlparse(href).query).get("phone", [""])[0]
            if phone:
                found.append(("whatsapp", phone))
        elif low.startswith("http") and not _SOCIAL_SKIP.search(low):
            host = _host(href)
            if host.endswith("instagram.com"):
                user = urlparse(href).path.strip("/").split("/")[0]
                if user:
                    found.append(("instagram", user))
            elif host.endswith("facebook.com") or host.endswith("fb.com"):
                if urlparse(href).path.strip("/"):
                    found.append(("facebook", href.split("?")[0]))
    found += [("email", e) for e in _emails_in(" ".join(page.text))]
    found += [("email", e) for e in _ld_emails(page.data)]
    return found


def _contact_links(page: _Page, base: str) -> list[str]:
    """Páginas del mismo sitio que suelen tener los datos de contacto."""
    out: list[str] = []
    for href, text in page.links:
        url = urljoin(base, href.strip()).split("#")[0]
        if not url.startswith("http") or _host(url) != _host(base) or url.rstrip("/") == base.rstrip("/"):
            continue
        where = f"{urlparse(url).path} {text}".lower()
        if any(w in where for w in CONTACT_WORDS) and url not in out:
            out.append(url)
    return out


def _allowed(fetch: PageFetcher, url: str) -> bool:
    """Lo que dice el robots.txt del sitio para nosotros. Si no tiene (o no se puede leer), se puede."""
    parts = urlparse(url)
    robots = RobotFileParser()
    try:
        _, text = fetch(f"{parts.scheme}://{parts.netloc}/robots.txt")
    except Exception:
        return True
    robots.parse(text.splitlines())
    return robots.can_fetch(USER_AGENT, url)


def find_site_contacts(url: str, fetch: PageFetcher = http_page) -> dict:
    """Lee el sitio y devuelve {"url", "pages", "contacts": [{"kind", "value", "label"}]} sin repetidos."""
    url = url.strip()
    if not re.match(r"https?://", url, re.I):
        url = f"https://{url}"
    if is_social(url):
        raise SiteError("Es una red social, no un sitio propio: abrí la página y usá «Pegar datos de su página»")
    if not _allowed(fetch, url):
        raise SiteError("El sitio pide que no lo lean programas automáticos (robots.txt): miralo a mano")
    try:
        final, html = fetch(url)
    except SiteError:
        raise
    except httpx.HTTPStatusError as exc:
        raise SiteError(f"El sitio respondió con un error ({exc.response.status_code})") from exc
    except Exception as exc:
        raise SiteError("No pude abrir el sitio (no responde o tardó demasiado)") from exc

    pages, raw = 1, []
    first = _Page()
    first.feed(html)
    raw += _contacts_in(first, final)
    for link in _contact_links(first, final)[:MAX_PAGES - 1]:
        if not _allowed(fetch, link):
            continue
        try:
            got, body = fetch(link)
        except Exception:
            continue
        page = _Page()
        page.feed(body)
        raw += _contacts_in(page, got)
        pages += 1

    found: dict[str, dict] = {}
    for kind, value in raw:
        if kind == "email" and _JUNK_EMAIL.search(value):
            continue
        try:
            clean, key = clean_contact(kind, value)
        except ValueError:
            continue
        have = found.get(key)
        if have is None:
            found[key] = {"kind": kind, "value": clean, "label": None}
        elif kind == "whatsapp" and have["kind"] == "phone":
            found[key] = {"kind": "whatsapp", "value": clean, "label": None}
    order = {k: i for i, k in enumerate(KINDS)}
    return {"url": final, "pages": pages,
            "contacts": sorted(found.values(), key=lambda c: order[c["kind"]])}
