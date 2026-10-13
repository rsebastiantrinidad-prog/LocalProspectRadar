"""Cliente de Apify para correr un Actor y recuperar sus resultados.

Se usa para leer reseñas completas de una lista corta de negocios (análisis profundo del sector).
Apify absorbe el trabajo de acceso a Google; nosotros solo pasamos URLs y recibimos reseñas.
El token va en la cabecera Authorization (no en la URL) y nunca se registra ni aparece en errores.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Optional

import httpx

from gmaps_scraper.settings import get_setting

log = logging.getLogger(__name__)

APIFY_BASE_URL = "https://api.apify.com/v2"
REVIEWS_ACTOR = "compass~google-maps-reviews-scraper"  # Google Maps Reviews Scraper (mantenido por Apify)
TERMINAL_STATES = {"SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"}


class ApifyError(RuntimeError):
    def __init__(self, message: str, status: Optional[int] = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class ApifyRun:
    run_id: str
    status: str
    items: list[dict] = field(default_factory=list)
    cost_usd: Optional[float] = None
    duration_s: Optional[float] = None
    dataset_id: Optional[str] = None


class ApifyClient:
    def __init__(
        self,
        token: str,
        base_url: str = APIFY_BASE_URL,
        client: Optional[httpx.Client] = None,
        poll_wait_s: int = 20,
        timeout: float = 60.0,
        settle_wait_s: float = 2.0,
    ) -> None:
        if not token:
            raise ApifyError("Falta el token de Apify (APIFY_TOKEN en .env)")
        self._token = token
        self.base_url = base_url.rstrip("/")
        self._http = client or httpx.Client(timeout=timeout)
        self.poll_wait_s = poll_wait_s
        self.settle_wait_s = settle_wait_s

    # ------------------------------------------------------------------ HTTP

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = self._http.request(
                method, f"{self.base_url}{path}", headers={"Authorization": f"Bearer {self._token}"}, **kwargs
            )
        except httpx.HTTPError as exc:
            raise ApifyError(f"No se pudo conectar con Apify: {type(exc).__name__}") from exc
        if response.status_code >= 400:
            raise self._error(response)
        return response.json()

    def _error(self, response: httpx.Response) -> ApifyError:
        try:
            detail = response.json().get("error", {}).get("message", "")
        except Exception:
            detail = response.text[:200]
        detail = detail.replace(self._token, "***")
        hints = {
            401: "token inválido o vencido",
            402: "sin crédito suficiente en la cuenta de Apify",
            403: "sin permiso para esta operación",
            404: "no encontrado",
        }
        return ApifyError(f"{response.status_code}: {hints.get(response.status_code, '')} {detail}".strip(), response.status_code)

    # ------------------------------------------------------------------ operaciones

    def whoami(self) -> dict:
        data = self._request("GET", "/users/me")["data"]
        return {"username": data.get("username"), "plan": (data.get("plan") or {}).get("id")}

    def input_schema(self, actor_id: str = REVIEWS_ACTOR) -> dict:
        """Esquema de entrada del Actor (qué campos y valores acepta)."""
        build = self._request("GET", f"/acts/{actor_id}/builds/default")["data"]
        schema = build.get("inputSchema")
        return json.loads(schema) if isinstance(schema, str) else (schema or {})

    def run_actor(
        self,
        actor_id: str,
        run_input: dict,
        max_cost_usd: Optional[float] = None,
        timeout_s: int = 900,
    ) -> ApifyRun:
        """Lanza el Actor, espera a que termine y devuelve los resultados. `max_cost_usd` es un tope duro."""
        params: dict[str, Any] = {}
        if max_cost_usd is not None:
            params["maxTotalChargeUsd"] = max_cost_usd
        run = self._request("POST", f"/acts/{actor_id}/runs", params=params, json=run_input)["data"]
        run_id = run["id"]
        log.info("Apify: corrida %s iniciada (%s)", run_id, actor_id)

        deadline = time.monotonic() + timeout_s
        while run.get("status") not in TERMINAL_STATES:
            if time.monotonic() > deadline:
                self._request("POST", f"/actor-runs/{run_id}/abort")
                raise ApifyError(f"La corrida {run_id} superó el tiempo máximo ({timeout_s} s) y se abortó")
            run = self._request("GET", f"/actor-runs/{run_id}", params={"waitForFinish": self.poll_wait_s})["data"]

        stats = run.get("stats") or {}
        result = ApifyRun(
            run_id=run_id, status=run["status"], dataset_id=run.get("defaultDatasetId"),
            cost_usd=self._settled_cost(run_id, run.get("usageTotalUsd")), duration_s=stats.get("runTimeSecs"),
        )
        if result.status != "SUCCEEDED":
            raise ApifyError(f"La corrida {run_id} terminó con estado {result.status}: {run.get('statusMessage') or ''}".strip())
        result.items = self.dataset_items(result.dataset_id)
        return result

    def _settled_cost(self, run_id: str, first: Optional[float]) -> Optional[float]:
        """El costo final se asienta unos segundos después de terminar la corrida (la primera lectura da
        solo el cargo de inicio): se vuelve a leer hasta que el valor deje de cambiar."""
        last = first
        for _ in range(6):
            time.sleep(self.settle_wait_s)
            current = self._request("GET", f"/actor-runs/{run_id}")["data"].get("usageTotalUsd")
            if current == last:
                return current
            last = current
        return last

    def dataset_items(self, dataset_id: Optional[str], page_size: int = 1000) -> list[dict]:
        if not dataset_id:
            return []
        items: list[dict] = []
        while True:
            chunk = self._request(
                "GET", f"/datasets/{dataset_id}/items",
                params={"format": "json", "clean": "true", "limit": page_size, "offset": len(items)},
            )
            items.extend(chunk)
            if len(chunk) < page_size:
                return items


def apify_client() -> ApifyClient:
    return ApifyClient(get_setting("APIFY_TOKEN") or "")
