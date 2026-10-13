"""Clasificación del sitio web declarado en Maps (website_type)."""
from __future__ import annotations

from typing import Optional
from urllib.parse import parse_qs, urlparse

import tldextract

from gmaps_scraper.config import AGGREGATOR_BRANDS, PLATFORM_HOSTS, PLATFORM_PATH_HOSTS, SOCIAL_DOMAINS
from gmaps_scraper.models import WebsiteType

# Usa la lista de sufijos embebida en el paquete: sin requests de red ni caché en disco.
_extract = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None)


def normalize_url(raw: Optional[str]) -> Optional[str]:
    """Limpia la URL, agrega esquema si falta y desenvuelve redirecciones de Google (/url?q=...)."""
    if not raw or not raw.strip():
        return None
    url = raw.strip()
    if "://" not in url:
        url = "http://" + url.lstrip("/")

    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if host.endswith("google.com") and parsed.path == "/url":
        target = parse_qs(parsed.query).get("q") or parse_qs(parsed.query).get("url")
        if target:
            return normalize_url(target[0])
    return url


def extract_hostname(raw: Optional[str]) -> Optional[str]:
    url = normalize_url(raw)
    if url is None:
        return None
    host = (urlparse(url).hostname or "").lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    return host or None


def _matches_domain(host: str, domains: frozenset[str]) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def is_platform_subdomain(host: str) -> bool:
    """True si el sitio vive dentro de una plataforma (minegocio.wixsite.com), no en un dominio propio."""
    return host in PLATFORM_PATH_HOSTS or any(host.endswith("." + d) for d in PLATFORM_HOSTS)


def classify_website(raw_website: Optional[str]) -> WebsiteType:
    host = extract_hostname(raw_website)
    if host is None:
        return WebsiteType.NONE
    if _matches_domain(host, SOCIAL_DOMAINS):
        return WebsiteType.SOCIAL_MEDIA
    if _extract(host).domain in AGGREGATOR_BRANDS or is_platform_subdomain(host):
        return WebsiteType.AGGREGATOR
    return WebsiteType.CUSTOM_DOMAIN
