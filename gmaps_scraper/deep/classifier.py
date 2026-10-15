"""Clasificación de reseñas negativas en problemas, diseñada para gastar pocos tokens y respetar el cupo.

Decisiones de rendimiento (el cuello de botella en el plan gratuito de Groq son los tokens por minuto):
- Las reseñas se parten en oraciones numeradas y el modelo cita números, no texto: respuesta más corta y
  citas siempre textuales.
- Salida compacta en arrays y temas con código numérico.
- El tamaño del lote se calcula con el cupo real de la cuenta (se aprende de los encabezados de respuesta).
- `max_tokens` se ajusta al tamaño esperado: Groq lo cuenta contra el cupo aunque no se use.
- Una ventana deslizante de 60 s compartida entre hilos evita los errores 429; si igual aparece uno, se
  espera lo que indica el proveedor.
- El cupo diario (en el plan gratuito, 200.000 tokens) es otra cosa: se recarga de a poco y Groq pide
  esperar muchos minutos. Esa espera no cuenta como intento fallido (no se pierden lotes) y se informa
  como pausa, para que la interfaz no muestre "trabajando" cuando en realidad espera cupo.
- Los lotes que fallan o vuelven incompletos se parten en mitades en lugar de perderse.
"""
from __future__ import annotations

import logging
import math
import re
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from gmaps_scraper.deep.sentences import format_review, split_sentences
from gmaps_scraper.deep.taxonomy import INSTRUCTIONS, SYSTEM_PROMPT, VALID_CODES
from gmaps_scraper.llm.client import ChatClient, ChatResult, LLMError

log = logging.getLogger(__name__)

CHARS_PER_TOKEN = 4.2          # medido con reseñas en español (~4,5); un poco conservador
OUT_BASE_TOKENS = 1100         # razonamiento interno (~900 medido con gpt-oss-120b) + estructura
OUT_PER_REVIEW = 45            # ~2,5 problemas por reseña
BATCH_BUDGET_SHARE = 0.75      # fracción del cupo por minuto que puede usar un solo lote
MAX_ATTEMPTS = 5
MAX_LABEL_WORDS = 8
MAX_BATCH = 15                # reseñas por llamada: con más de ~20 el modelo se vuelve perezoso (etiquetas genéricas, citas cruzadas)
EMPTY_SUSPICIOUS = 0.6         # si este share de un lote vuelve sin problemas se repite la llamada (son reseñas de 1-3★)
EMPTY_CHECK_MIN = 4            # ...siempre que el lote tenga al menos estas reseñas
DAILY_WAIT_S = 90              # un 429 que pide esperar más que esto no es el cupo por minuto
STOP_CHECK_S = 1.0             # mientras espera cupo, cada cuánto mira si se pidió detener
_DANGLING = {"y", "o", "e", "de", "del", "a", "al", "en", "con", "por", "para", "sin", "la", "el", "los", "las", "un", "una", "que"}


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / CHARS_PER_TOKEN)


def max_tokens_for(n_reviews: int) -> int:
    return OUT_BASE_TOKENS + OUT_PER_REVIEW * n_reviews


# --------------------------------------------------------------------------- cupo de tokens

class Cancelled(Exception):
    """Se pidió detener mientras se esperaba cupo."""


class TokenLimiter:
    """Ventana deslizante de 60 s del cupo de tokens por minuto, compartida por todos los hilos."""

    def __init__(self, tpm: int = 8000, margin: float = 0.9, clock=time.monotonic, sleep=time.sleep,
                 should_stop: Optional[Callable[[], bool]] = None) -> None:
        self.tpm, self.margin = tpm, margin
        self._clock, self._sleep = clock, sleep
        self._lock = threading.Lock()
        self._events: deque[list] = deque()   # [instante, tokens] de cada reserva
        self._blocked_until = 0.0
        # si está, las esperas largas (cupo diario) se cortan apenas se pide detener
        self.should_stop = should_stop

    @property
    def capacity(self) -> int:
        return int(self.tpm * self.margin)

    def set_limit(self, tpm: int) -> None:
        if tpm > 0:
            self.tpm = tpm

    def acquire(self, tokens: int) -> list:
        """Espera hasta que `tokens` entren en la ventana y devuelve la reserva (para ajustarla después)."""
        tokens = min(tokens, self.capacity)  # un lote más grande que el cupo entero no puede esperar para siempre
        while True:
            if self.should_stop and self.should_stop():
                raise Cancelled()
            with self._lock:
                now = self._clock()
                while self._events and now - self._events[0][0] >= 60:
                    self._events.popleft()
                wait = max(0.0, self._blocked_until - now)
                if wait == 0 and sum(e[1] for e in self._events) + tokens <= self.capacity:
                    reservation = [now, tokens]
                    self._events.append(reservation)
                    return reservation
                if wait == 0:
                    wait = self._events[0][0] + 60 - now + 0.05
            wait = max(wait, 0.05)
            self._sleep(min(wait, STOP_CHECK_S) if self.should_stop else wait)

    def settle(self, reservation: list, actual_tokens: int) -> None:
        """Reemplaza la estimación por lo que realmente se gastó."""
        with self._lock:
            reservation[1] = actual_tokens

    def penalize(self, seconds: float) -> None:
        """Frena a todos los hilos (el proveedor pidió esperar)."""
        with self._lock:
            self._blocked_until = max(self._blocked_until, self._clock() + seconds)

    def used(self) -> int:
        with self._lock:
            now = self._clock()
            return sum(e[1] for e in self._events if now - e[0] < 60)


# --------------------------------------------------------------------------- tipos y parseo

@dataclass
class ReviewJob:
    review_id: str
    text: str


@dataclass
class Analysis:
    review_id: str
    problems: list[dict]            # [{"theme", "label", "gravity", "quote"}]


@dataclass
class ClassifyStats:
    reviews: int = 0
    analyzed: int = 0
    failed: int = 0
    calls: int = 0
    retries: int = 0
    json_failures: int = 0
    empty_retries: int = 0     # lotes que volvieron casi todos vacíos y se repitieron
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    elapsed_s: float = 0.0

    @property
    def tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    @property
    def tokens_per_review(self) -> float:
        return round(self.tokens / self.analyzed, 1) if self.analyzed else 0.0


def normalize_label(label: Any) -> Optional[str]:
    """Etiqueta del problema en minúsculas, sin signos y con un máximo de palabras."""
    if not isinstance(label, str):
        return None
    text = re.sub(r"[\"'“”«».,;:!¡¿?()]+", " ", label.lower())
    words = text.split()[:MAX_LABEL_WORDS]
    while words and words[-1] in _DANGLING:  # una etiqueta recortada no termina en "y" ni en "de"
        words.pop()
    return " ".join(words) if words else None


def _problem_fields(raw: Any) -> Optional[tuple]:
    """(tema, etiqueta, gravedad, oraciones) desde [t, "l", g, [s]] o {"t","l","g","s"}."""
    if isinstance(raw, dict):
        raw = [raw.get("t"), raw.get("l"), raw.get("g"), raw.get("s")]
    if not isinstance(raw, (list, tuple)) or len(raw) < 2:
        return None
    theme, label = raw[0], raw[1]
    gravity = raw[2] if len(raw) > 2 else 1
    sentence_ids = raw[3] if len(raw) > 3 else []
    return theme, label, gravity, sentence_ids


def parse_response(parsed: Any, sentences: list[list[str]]) -> dict[int, list[dict]]:
    """Valida la respuesta del modelo. Devuelve {índice de reseña: problemas}; omite las reseñas ausentes."""
    rows = parsed.get("r") if isinstance(parsed, dict) else parsed
    out: dict[int, list[dict]] = {}
    for entry in rows if isinstance(rows, list) else []:
        if isinstance(entry, dict):
            entry = [entry.get("i"), entry.get("p")]
        if not isinstance(entry, (list, tuple)) or len(entry) < 2:
            continue
        idx, raw_problems = entry[0], entry[1]
        if not isinstance(idx, int) or not 0 <= idx < len(sentences):
            continue
        seen, problems = set(), []
        for raw in raw_problems if isinstance(raw_problems, list) else []:
            fields = _problem_fields(raw)
            if fields is None:
                continue
            theme, label, gravity, sentence_ids = fields
            label = normalize_label(label)
            if not isinstance(theme, int) or theme not in VALID_CODES or not label or (theme, label) in seen:
                continue
            ids = [n for n in (sentence_ids if isinstance(sentence_ids, list) else []) if isinstance(n, int)
                   and 1 <= n <= len(sentences[idx])][:2]
            if not ids:  # sin cita no hay problema: así se descartan "comentario general sin detalle" y similares
                continue
            seen.add((theme, label))
            problems.append({
                "theme": theme, "label": label,
                "gravity": gravity if isinstance(gravity, int) and 1 <= gravity <= 3 else 1,
                "quote": " ".join(sentences[idx][n - 1] for n in sorted(set(ids))),
            })
        out[idx] = problems
    return out


def retry_after_seconds(message: str, default: float = 15.0) -> float:
    """Segundos de espera que pide un error 429 ('Please try again in 1.02s', '2m3.5s' o '1h2m3.5s')."""
    m = re.search(r"try again in (?:(\d+)h)?(?:(\d+)m)?([\d.]+)s", message)
    return (int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + float(m.group(3))) if m else default


@dataclass
class RateLimitHit:
    scope: str                 # "day" (cupo diario) o "minute" (cupo por minuto)
    wait_s: float
    limit: Optional[int]       # el cupo de la cuenta, si el proveedor lo informa
    used: Optional[int] = None  # cuánto del cupo diario ya se usó, según el proveedor (calibra la cuenta propia)


def rate_limit_hit(exc: LLMError) -> RateLimitHit:
    """Qué cupo se agotó en un 429. Groq lo dice: '... on tokens per day (TPD): Limit 200000, Used ...'."""
    message = str(exc)
    wait = retry_after_seconds(message, default=exc.retry_after or 15.0)
    scope = re.search(r"per (day|minute)", message)
    limit = re.search(r"Limit (\d+)", message)
    used = re.search(r"Used (\d+)", message)
    return RateLimitHit(scope.group(1) if scope else ("day" if wait > DAILY_WAIT_S else "minute"), wait,
                        int(limit.group(1)) if limit else None, int(used.group(1)) if used else None)


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds")


class QuotaState:
    """Si Groq cortó por cupo diario, y hasta cuándo: lo muestra la interfaz (barra lateral y aviso)."""

    def __init__(self, clock=time.time) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._hit: Optional[tuple[float, float, Optional[int]]] = None  # (hasta, desde, cupo diario)

    def hit(self, wait_s: float, limit: Optional[int]) -> None:
        now = self._clock()
        with self._lock:
            # sigue siendo la misma racha si la espera anterior terminó hace poco (el cupo se recarga de a gotas)
            ongoing = self._hit and self._hit[0] > now - 15 * 60
            since = self._hit[1] if ongoing else now
            until = max(now + wait_s, self._hit[0]) if ongoing else now + wait_s
            self._hit = (until, since, limit or (self._hit[2] if ongoing else None))

    def clear(self) -> None:
        with self._lock:
            self._hit = None

    def snapshot(self) -> Optional[dict]:
        """None si hay cupo. Un minuto de margen tras la espera: el próximo pedido suele volver a cortarse."""
        with self._lock:
            if not self._hit or self._hit[0] + 60 < self._clock():
                return None
            until, since, limit = self._hit
        return {"until": _iso(until), "since": _iso(since), "daily_limit": limit}


QUOTA = QuotaState()  # uno por proceso: todas las llamadas a Groq comparten el cupo de la cuenta


# --------------------------------------------------------------------------- una llamada con cupo

class JsonFailure(Exception):
    """El modelo no pudo armar un JSON válido (casi siempre por quedarse sin tokens de salida)."""


def call_with_limits(
    client: ChatClient,
    limiter: TokenLimiter,
    messages: list[dict],
    max_tokens: int,
    *,
    extra: Optional[dict] = None,
    on_retry: Optional[Callable[[], None]] = None,
    attempts: int = MAX_ATTEMPTS,
    on_wait: Optional[Callable[[RateLimitHit], None]] = None,
    quota: Optional[QuotaState] = None,
    on_usage: Optional[Callable[[int], None]] = None,
) -> Optional[ChatResult]:
    """Una llamada en modo JSON respetando el cupo: reserva tokens, reintenta ante 429 y errores del
    proveedor, y ajusta el cupo a lo realmente gastado y al límite que informa la cuenta.

    Sin cupo diario espera lo que haga falta (sin gastar intentos) y avisa por `on_wait`; se corta con
    Cancelled si el limitador tiene `should_stop`. Devuelve None si el proveedor siguió fallando; lanza
    JsonFailure si el modelo armó un JSON inválido."""
    quota = quota or QUOTA
    estimate = estimate_tokens("".join(m["content"] for m in messages)) + max_tokens
    attempt = 0
    while attempt < attempts:
        reservation = limiter.acquire(estimate)
        try:
            res = client.chat(messages, json_mode=True, max_tokens=max_tokens, extra=extra)
        except LLMError as exc:
            limiter.settle(reservation, 0)
            if on_retry:
                on_retry()
            if exc.status == 400 and ("Failed to generate JSON" in str(exc) or "Failed to validate JSON" in str(exc)):
                raise JsonFailure(str(exc)) from exc
            if exc.status == 429:
                hit = rate_limit_hit(exc)
                wait = hit.wait_s + 0.5
                if hit.scope == "day":
                    # el cupo diario se recarga de a poco: esperarlo no es un intento fallido
                    quota.hit(wait, hit.limit)
                    log.warning("Sin cupo diario de Groq%s: se reintenta en %.0f s",
                                f" ({hit.limit} tokens por día)" if hit.limit else "", wait)
                else:
                    attempt += 1
                    log.info("Límite de tokens: se espera %.1f s", wait)
                limiter.penalize(wait)
                if on_wait:
                    on_wait(RateLimitHit(hit.scope, wait, hit.limit, hit.used))
            elif exc.status is None or exc.status >= 500:
                attempt += 1
                limiter.penalize(1.5 * attempt)
            else:
                raise
            continue
        limiter.settle(reservation, (res.prompt_tokens or 0) + (res.completion_tokens or 0))
        if on_usage:
            # Groq descuenta del cupo diario lo pedido (prompt + max_tokens), no solo lo usado: su mensaje al cortar
            # dice "Requested 4322" para un lote de 15, y con eso cuadra el corte medido el 14/10
            on_usage((res.prompt_tokens or 0) + max(max_tokens, res.completion_tokens or 0))
        if limit := res.rate_limits.get("x-ratelimit-limit-tokens"):
            limiter.set_limit(int(limit))
        return res
    return None


# --------------------------------------------------------------------------- clasificador

class Classifier:
    def __init__(
        self,
        client: ChatClient,
        limiter: Optional[TokenLimiter] = None,
        workers: int = 3,
        max_batch: int = MAX_BATCH,
        reasoning_effort: Optional[str] = "low",
    ) -> None:
        self.client = client
        self.limiter = limiter or TokenLimiter()
        self.workers = workers
        self.max_batch = max_batch
        self.reasoning_effort = reasoning_effort
        self._static_tokens = estimate_tokens(SYSTEM_PROMPT + INSTRUCTIONS) + 40
        self._lock = threading.Lock()
        self.stats = ClassifyStats()
        self._on_wait: Optional[Callable[[RateLimitHit], None]] = None
        self._on_usage: Optional[Callable[[int, int], None]] = None

    # -- armado de lotes

    def build_messages(self, sentences: list[list[str]]) -> list[dict]:
        body = "\n".join(format_review(i, s) for i, s in enumerate(sentences))
        return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": f"{INSTRUCTIONS}\n\nReseñas:\n{body}"}]

    def _take_batch(self, queue: deque) -> list[tuple[ReviewJob, list[str]]]:
        """Toma reseñas de la cola mientras el lote entre en la fracción del cupo que le corresponde."""
        budget = self.limiter.capacity * BATCH_BUDGET_SHARE
        batch, used = [], self._static_tokens
        with self._lock:
            while queue and len(batch) < self.max_batch:
                job = queue[0]
                sentences = split_sentences(job.text)
                cost = estimate_tokens(format_review(len(batch), sentences)) + OUT_PER_REVIEW
                if batch and used + cost + OUT_BASE_TOKENS > budget:
                    break
                queue.popleft()
                batch.append((job, sentences))
                used += cost
        return batch

    # -- una llamada (con reintentos)

    def _call(self, sentences: list[list[str]]) -> Optional[dict[int, list[dict]]]:
        extra = {"reasoning_effort": self.reasoning_effort} if self.reasoning_effort else None
        try:
            res = call_with_limits(self.client, self.limiter, self.build_messages(sentences), max_tokens_for(len(sentences)),
                                   extra=extra, on_retry=self._count_retry, on_wait=self._on_wait,
                                   on_usage=(lambda t: self._on_usage(t, len(sentences))) if self._on_usage else None)
        except JsonFailure:
            # el modelo armó un JSON inválido (más probable en lotes grandes): el lote se parte y se reintenta
            with self._lock:
                self.stats.json_failures += 1
            return {}
        if res is None:
            return None
        with self._lock:
            self.stats.calls += 1
            self.stats.prompt_tokens += res.prompt_tokens or 0
            self.stats.completion_tokens += res.completion_tokens or 0
            self.stats.reasoning_tokens += res.reasoning_tokens
        return parse_response(res.parsed, sentences)

    def _count_retry(self) -> None:
        with self._lock:
            self.stats.retries += 1

    def _process(self, items: list[tuple[ReviewJob, list[str]]], recheck: bool = True) -> list[Analysis]:
        """Clasifica un lote; lo que vuelve incompleto o inválido se reintenta partiendo el lote."""
        if not items:
            return []
        results: list[Analysis] = []
        parsed = self._call([s for _, s in items])
        if parsed is None:  # el proveedor siguió fallando tras los reintentos: partir el lote no ayudaría
            with self._lock:
                self.stats.failed += len(items)
            log.warning("Lote de %d reseñas sin respuesta del proveedor", len(items))
            return results
        empty = sum(1 for problems in parsed.values() if not problems)
        if recheck and len(items) >= EMPTY_CHECK_MIN and empty >= EMPTY_SUSPICIOUS * len(items):
            # a veces el modelo devuelve [] para todo el lote aunque las reseñas tengan quejas claras
            with self._lock:
                self.stats.empty_retries += 1
            log.info("Lote de %d reseñas con %d vacías: se repite una vez", len(items), empty)
            return self._process(items, recheck=False)
        done = parsed
        for i, (job, _) in enumerate(items):
            if i in done:
                results.append(Analysis(job.review_id, done[i]))
        missing = [item for i, item in enumerate(items) if i not in done]
        if not missing:
            return results
        if len(missing) == 1 and len(items) == 1:
            with self._lock:
                self.stats.failed += 1
            log.warning("No se pudo clasificar la reseña %s", missing[0][0].review_id)
            return results
        # incompleto: el mismo lote entero falló -> mitades; si solo faltaron algunas -> se reintentan solas
        parts = [missing] if len(missing) < len(items) else [missing[: len(missing) // 2], missing[len(missing) // 2:]]
        for part in parts:
            results += self._process(part)
        return results

    # -- API pública

    def classify(
        self,
        reviews: list[ReviewJob],
        on_progress: Optional[Callable[[int, int, ClassifyStats], None]] = None,
        should_stop: Optional[Callable[[], bool]] = None,
        on_batch: Optional[Callable[[list[Analysis]], None]] = None,
        on_wait: Optional[Callable[[RateLimitHit], None]] = None,
        on_usage: Optional[Callable[[int, int], None]] = None,
    ) -> list[Analysis]:
        """Clasifica todas las reseñas con varios hilos. Las ya clasificadas hasta una detención se devuelven igual.

        `on_batch` recibe cada lote apenas termina (desde el hilo que lo procesó): sirve para guardarlo enseguida
        y que una caída no pierda lo ya pagado. `on_wait` avisa cada vez que el proveedor pide esperar cupo."""
        started = time.monotonic()
        queue: deque[ReviewJob] = deque(reviews)
        results: list[Analysis] = []
        self.stats = ClassifyStats(reviews=len(reviews))
        self._on_wait = on_wait
        self._on_usage = on_usage  # (tokens que contaron para el cupo, reseñas de la llamada)
        if should_stop and not self.limiter.should_stop:
            self.limiter.should_stop = should_stop  # detener corta también una espera larga de cupo

        def worker() -> None:
            while not (should_stop and should_stop()):
                batch = self._take_batch(queue)
                if not batch:
                    return
                try:
                    done = self._process(batch)
                except Cancelled:
                    return  # el lote en espera queda pendiente: se clasifica la próxima vez
                if on_batch and done:
                    on_batch(done)
                with self._lock:
                    results.extend(done)
                    self.stats.analyzed = len(results)
                    self.stats.elapsed_s = round(time.monotonic() - started, 1)
                    snapshot = (len(results), len(reviews), self.stats)
                if on_progress:
                    on_progress(*snapshot)

        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            for future in [pool.submit(worker) for _ in range(self.workers)]:
                future.result()
        self.stats.elapsed_s = round(time.monotonic() - started, 1)
        return results
