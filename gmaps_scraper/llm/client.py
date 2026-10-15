"""Cliente mínimo para APIs de chat compatibles con OpenAI (Groq, Mistral, OpenRouter, Ollama...).

Es intercambiable por configuración: cambiando `base_url`, la clave y el modelo se usa otro
proveedor sin tocar el resto. La clave nunca se registra en logs ni aparece en los errores.
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Optional

import httpx

from gmaps_scraper.settings import get_setting

log = logging.getLogger(__name__)

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
RATE_LIMIT_HEADERS = (
    "x-ratelimit-limit-requests", "x-ratelimit-remaining-requests",
    "x-ratelimit-limit-tokens", "x-ratelimit-remaining-tokens",
    "x-ratelimit-reset-requests", "x-ratelimit-reset-tokens", "retry-after",
)


class LLMError(RuntimeError):
    """Falla al llamar al proveedor. El mensaje no incluye la clave."""

    def __init__(self, message: str, status: Optional[int] = None, failed_generation: Optional[str] = None,
                 retry_after: Optional[float] = None) -> None:
        super().__init__(message)
        self.status = status
        self.failed_generation = failed_generation  # texto que el modelo generó cuando el JSON salió inválido
        self.retry_after = retry_after              # segundos que pide esperar el proveedor (encabezado retry-after)


@dataclass
class ChatResult:
    content: str
    parsed: Optional[Any]            # JSON ya interpretado (None si no se pidió o no era válido)
    model: str
    latency_s: float
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    cached_tokens: int = 0       # parte del prompt que el proveedor ya tenía en caché
    reasoning_tokens: int = 0    # tokens de razonamiento interno (cuentan como salida)
    finish_reason: Optional[str] = None   # "stop" = terminó bien; "length" = se cortó por max_tokens
    rate_limits: dict[str, str] = field(default_factory=dict)


def extract_json(text: str) -> Optional[Any]:
    """Interpreta JSON aunque venga con ```bloques``` o texto alrededor. None si no hay JSON válido."""
    text = (text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL | re.IGNORECASE)
    if fenced:
        text = fenced.group(1).strip()
    for candidate in (text, text[text.find("{"):text.rfind("}") + 1] if "{" in text else ""):
        if candidate:
            try:
                return json.loads(candidate)
            except json.JSONDecodeError:
                continue
    return None


class ChatClient:
    def __init__(
        self,
        api_key: str,
        model: Optional[str] = None,
        base_url: str = GROQ_BASE_URL,
        client: Optional[httpx.Client] = None,
        timeout: float = 60.0,
    ) -> None:
        if not api_key:
            raise LLMError("Falta la clave de API (configurala en .env)")
        self._api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self._http = client or httpx.Client(timeout=timeout)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}

    def _error(self, response: httpx.Response) -> LLMError:
        detail, failed = "", None
        try:
            error = response.json().get("error", {})
            detail, failed = error.get("message", ""), error.get("failed_generation")
        except Exception:
            detail = response.text[:200]
        detail = detail.replace(self._api_key, "***")  # nunca devolver la clave, ni por accidente
        try:
            retry_after = float(response.headers["retry-after"])
        except (KeyError, ValueError):
            retry_after = None
        return LLMError(f"{response.status_code}: {detail or 'error del proveedor'}", status=response.status_code,
                        failed_generation=failed, retry_after=retry_after)

    def list_models(self) -> list[dict]:
        try:
            response = self._http.get(f"{self.base_url}/models", headers=self._headers())
        except httpx.HTTPError as exc:
            raise LLMError(f"No se pudo conectar: {type(exc).__name__}") from exc
        if response.status_code != 200:
            raise self._error(response)
        return sorted(response.json().get("data", []), key=lambda m: m.get("id", ""))

    def chat(
        self,
        messages: list[dict],
        model: Optional[str] = None,
        json_mode: bool = False,
        max_tokens: int = 2048,
        temperature: float = 0.0,
        extra: Optional[dict] = None,
    ) -> ChatResult:
        model = model or self.model
        if not model:
            raise LLMError("Falta el modelo (GROQ_MODEL en .env)")
        body: dict[str, Any] = {"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": temperature}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        body.update(extra or {})

        started = time.monotonic()
        try:
            response = self._http.post(f"{self.base_url}/chat/completions", headers=self._headers(), json=body)
        except httpx.HTTPError as exc:
            raise LLMError(f"No se pudo conectar: {type(exc).__name__}") from exc
        latency = time.monotonic() - started
        if response.status_code != 200:
            raise self._error(response)

        data = response.json()
        content = (data["choices"][0]["message"].get("content") or "").strip()
        usage = data.get("usage") or {}
        cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        reasoning = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
        return ChatResult(
            content=content,
            parsed=extract_json(content) if json_mode else None,
            model=data.get("model", model),
            latency_s=round(latency, 2),
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
            cached_tokens=cached,
            reasoning_tokens=reasoning,
            finish_reason=data["choices"][0].get("finish_reason"),
            rate_limits={h: response.headers[h] for h in RATE_LIMIT_HEADERS if h in response.headers},
        )


def groq_client(model: Optional[str] = None) -> ChatClient:
    """Cliente de Groq con la clave y el modelo de `.env`."""
    return ChatClient(get_setting("GROQ_API_KEY") or "", model or get_setting("GROQ_MODEL"), GROQ_BASE_URL)
