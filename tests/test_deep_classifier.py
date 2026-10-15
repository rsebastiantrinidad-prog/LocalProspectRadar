import re

import pytest

from gmaps_scraper.deep.classifier import (
    QUOTA,
    Cancelled,
    Classifier,
    QuotaState,
    ReviewJob,
    TokenLimiter,
    call_with_limits,
    max_tokens_for,
    normalize_label,
    parse_response,
    rate_limit_hit,
    retry_after_seconds,
)
from gmaps_scraper.deep.sentences import format_review, split_sentences
from gmaps_scraper.llm.client import ChatResult, LLMError


class FakeClock:
    """Reloj controlable: `sleep` avanza el tiempo sin esperar de verdad."""

    def __init__(self) -> None:
        self.t = 1000.0
        self.slept: list[float] = []

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.t += seconds


def make_limiter(tpm=8000, margin=1.0) -> tuple[TokenLimiter, FakeClock]:
    clock = FakeClock()
    return TokenLimiter(tpm, margin, clock=clock.now, sleep=clock.sleep), clock


# --------------------------------------------------------------------------- oraciones

def test_split_sentences_merges_short_fragments_and_caps_length():
    assert split_sentences("Fui hoy a esta sucursal. Ni siquiera respondió… Mala atención!\nNo vuelvo.") == [
        "Fui hoy a esta sucursal.", "Ni siquiera respondió…", "Mala atención! No vuelvo."]
    assert split_sentences("") == [] and split_sentences("   \n ") == []
    long = split_sentences(" ".join(f"Oración número {i} con bastante texto de relleno." for i in range(60)))
    assert len(long) <= 12 and sum(len(s) for s in long) <= 800


def test_long_sentences_are_cut_at_commas_or_between_words():
    sentence = ("Llegué temprano con turno a las 14, me atendieron a las 15:15, después me ofrecieron un corte que "
                "venía incluido, al final me lo cobraron aparte y encima me dejaron el pelo mucho más corto de lo pedido")
    parts = split_sentences(sentence)
    assert len(parts) > 1 and all(len(p) <= 160 for p in parts)
    assert " ".join(parts) == sentence, "no se pierde ni se cambia texto"
    assert all(p.endswith(",") for p in parts[:-1]), "con comas, corta después de una coma"
    no_commas = "palabra " * 50
    assert all(len(p) <= 160 for p in split_sentences(no_commas)), "sin comas, corta entre palabras"


def test_format_review_numbers_sentences_from_one():
    assert format_review(3, ["Hola mundo.", "Chau."]) == "#3\n1 Hola mundo.\n2 Chau."


# --------------------------------------------------------------------------- parseo

def test_normalize_label():
    assert normalize_label('  "Turno NO respetado." ') == "turno no respetado"
    assert normalize_label("uno dos tres cuatro cinco seis siete ocho nueve") == "uno dos tres cuatro cinco seis siete ocho"
    assert normalize_label("corte de cabello no solicitado y mal hecho") == "corte de cabello no solicitado y mal hecho"
    trimmed = normalize_label("cierre sin aviso y rechazo de clientes que llegan tarde")
    assert trimmed == "cierre sin aviso y rechazo de clientes", "recortada, no termina en conector"
    assert normalize_label("...") is None and normalize_label(None) is None and normalize_label(5) is None


def test_parse_response_validates_everything_the_model_returns():
    sentences = [["Esperé una hora.", "Nadie me avisó."], ["Todo bien."], ["Me cobraron de más."]]
    parsed = {"r": [
        [0, [[2, "Espera Larga!", 2, [1]], [7, "no avisan", 5, [2, 9]], [2, "espera larga", 1, [1]],  # repetido y fuera de rango
             [0, "comentario general", 1, []], [3, "sin evidencia", 2, [7]]]],  # sin oración válida: no es un problema
        {"i": 1, "p": []},
        [2, [{"t": 4, "l": "cobro de más", "g": 3, "s": [1]}, [99, "tema inválido", 1, [1]], "basura"]],
        [7, [[1, "índice inexistente", 1, [1]]]],
    ]}
    out = parse_response(parsed, sentences)
    assert sorted(out) == [0, 1, 2], "las reseñas con índice inválido se descartan"
    assert out[0] == [
        {"theme": 2, "label": "espera larga", "gravity": 2, "quote": "Esperé una hora."},
        {"theme": 7, "label": "no avisan", "gravity": 1, "quote": "Nadie me avisó."},  # gravedad 5 -> 1; oración 9 inexistente
    ]
    assert out[1] == []
    assert out[2] == [{"theme": 4, "label": "cobro de más", "gravity": 3, "quote": "Me cobraron de más."}]
    assert parse_response("no es json", sentences) == {} and parse_response(None, sentences) == {}


def test_retry_after_seconds():
    assert retry_after_seconds("Please try again in 1.02s. Need more tokens?") == pytest.approx(1.02)
    assert retry_after_seconds("try again in 2m3.5s") == pytest.approx(123.5)
    assert retry_after_seconds("sin dato") == 15.0


# --------------------------------------------------------------------------- límite de tokens

def test_limiter_lets_budget_through_then_waits_for_the_window():
    limiter, clock = make_limiter(tpm=1000)
    limiter.acquire(400)
    limiter.acquire(400)
    assert clock.slept == [] and limiter.used() == 800
    limiter.acquire(400)  # no entra: hay que esperar a que venza la primera reserva (60 s)
    assert len(clock.slept) == 1 and clock.slept[0] == pytest.approx(60.05, abs=0.1)


def test_limiter_settle_frees_unused_budget_and_penalize_blocks():
    limiter, clock = make_limiter(tpm=1000)
    reservation = limiter.acquire(900)
    limiter.settle(reservation, 100)  # se gastó mucho menos de lo estimado
    limiter.acquire(800)
    assert clock.slept == []
    limiter.penalize(5)
    limiter.acquire(50)
    assert clock.slept and clock.slept[0] == pytest.approx(5, abs=0.1)


def test_limiter_never_blocks_forever_on_an_oversized_request():
    limiter, clock = make_limiter(tpm=1000)
    limiter.acquire(50_000)  # más que todo el cupo: se limita al cupo en vez de esperar eternamente
    assert clock.slept == [] and limiter.used() == 1000


# --------------------------------------------------------------------------- clasificador

class FakeChat:
    """Modelo falso: lee las reseñas del prompt y responde según palabras clave."""

    def __init__(self, tpm=8000, fail_first=0, drop_every=0, status=429, always_fail=False, empty_calls=(),
                 message="Rate limit reached. Please try again in 0.5s."):
        self.calls, self.batch_sizes, self.seen = 0, [], []
        self.tpm, self.fail_first, self.drop_every, self.status, self.always_fail = tpm, fail_first, drop_every, status, always_fail
        self.empty_calls = set(empty_calls)  # números de llamada en las que el modelo devuelve [] para todo
        self.message = message

    def chat(self, messages, json_mode=False, max_tokens=0, extra=None, **_):
        self.calls += 1
        if self.always_fail or self.calls <= self.fail_first:
            raise LLMError(self.message, status=self.status)
        body = messages[1]["content"].split("Reseñas:\n", 1)[1]
        blocks = re.split(r"(?m)^#(\d+)\n", body)[1:]
        entries = []
        for i in range(0, len(blocks), 2):
            idx, text = int(blocks[i]), blocks[i + 1]
            self.seen.append(text)
            if self.drop_every and idx % self.drop_every == 1:
                continue  # el modelo "se olvida" de algunas reseñas
            problems = []
            if self.calls in self.empty_calls:
                entries.append([idx, problems])
                continue
            if "espera" in text.lower():
                problems.append([2, "espera larga", 2, [1]])
            if "trato" in text.lower():
                problems.append([1, "mal trato", 1, [1]])
            entries.append([idx, problems])
        self.batch_sizes.append(len(blocks) // 2)
        return ChatResult(content="", parsed={"r": entries}, model="fake", latency_s=0.0,
                          prompt_tokens=len(body) // 3, completion_tokens=20,
                          rate_limits={"x-ratelimit-limit-tokens": str(self.tpm)})


def jobs(n, text="Mala espera en el local. Un horror."):
    return [ReviewJob(f"r{i}", text if i % 2 == 0 else "El trato fue pésimo. No vuelvo.") for i in range(n)]


def make_classifier(chat, **kwargs):
    limiter, clock = make_limiter()
    return Classifier(chat, limiter, workers=kwargs.pop("workers", 1), **kwargs), clock


def test_classifier_analyzes_everything_with_literal_quotes():
    chat = FakeChat()
    clf, _ = make_classifier(chat)
    results = {a.review_id: a for a in clf.classify(jobs(30))}
    assert len(results) == 30 and clf.stats.analyzed == 30 and clf.stats.failed == 0
    assert results["r0"].problems == [{"theme": 2, "label": "espera larga", "gravity": 2, "quote": "Mala espera en el local. Un horror."}]
    assert results["r1"].problems[0]["theme"] == 1 and results["r1"].problems[0]["quote"] == "El trato fue pésimo. No vuelvo."
    assert clf.stats.calls == len(chat.batch_sizes) and clf.stats.tokens > 0


def test_batch_size_adapts_to_the_account_limit():
    small, big = FakeChat(tpm=8000), FakeChat(tpm=250_000)
    small_clf, _ = make_classifier(small, max_batch=40)
    big_clf, _ = make_classifier(big, max_batch=40)
    big_clf.limiter.set_limit(250_000)
    realistic = "La espera fue larguísima y nadie me explicó nada de nada. " * 8  # ~450 caracteres, como una reseña real
    small_clf.classify([ReviewJob(f"r{i}", realistic) for i in range(120)])
    big_clf.classify([ReviewJob(f"r{i}", realistic) for i in range(120)])
    assert max(small.batch_sizes) < 40, "con 8.000 tokens por minuto los lotes tienen que ser chicos"
    assert max(big.batch_sizes) == 40, "con mucho cupo se usa el tamaño máximo"
    assert big.calls < small.calls


def test_batch_that_comes_back_almost_all_empty_is_repeated_once():
    chat = FakeChat(empty_calls={1})
    clf, _ = make_classifier(chat)
    results = {a.review_id: a for a in clf.classify(jobs(10))}
    assert chat.calls == 2 and clf.stats.empty_retries == 1
    assert all(a.problems for a in results.values()), "la repetición trae los problemas que faltaban"

    stubborn = FakeChat(empty_calls={1, 2})
    clf, _ = make_classifier(stubborn)
    results = clf.classify(jobs(10))
    assert stubborn.calls == 2 and len(results) == 10, "si vuelve a salir vacío se acepta: no se reintenta sin fin"

    few = FakeChat(empty_calls={1})
    clf, _ = make_classifier(few)
    clf.classify(jobs(3))
    assert few.calls == 1, "con muy pocas reseñas, que vengan vacías puede ser legítimo"


def test_rate_limit_error_waits_and_retries_without_losing_reviews():
    chat = FakeChat(fail_first=2)
    clf, clock = make_classifier(chat)
    results = clf.classify(jobs(10))
    assert len(results) == 10 and clf.stats.retries == 2 and clf.stats.failed == 0
    assert any(s >= 1.0 for s in clock.slept), "tras un 429 espera lo que pide el proveedor"


def test_incomplete_responses_are_retried_instead_of_lost():
    chat = FakeChat(drop_every=3)  # se olvida de 1 de cada 3 reseñas
    clf, _ = make_classifier(chat)
    results = clf.classify(jobs(12))
    assert len(results) == 12 and clf.stats.failed == 0 and clf.stats.calls > 1


def test_persistent_provider_failure_marks_failed_without_endless_splitting():
    chat = FakeChat(always_fail=True, status=500)
    clf, _ = make_classifier(chat)
    import gmaps_scraper.deep.classifier as module
    module_sleep, module.time.sleep = module.time.sleep, lambda s: None  # no esperar de verdad entre reintentos
    try:
        assert clf.classify(jobs(6)) == []
    finally:
        module.time.sleep = module_sleep
    assert clf.stats.failed == 6 and chat.calls == 5, "5 intentos y listo: no se multiplican partiendo el lote"


def test_stop_flag_halts_between_batches_and_keeps_what_was_done():
    chat = FakeChat()
    clf, _ = make_classifier(chat, max_batch=5)
    seen_batches = {"n": 0}

    def stop():
        return seen_batches["n"] >= 2

    results = clf.classify(jobs(40), on_progress=lambda *_: seen_batches.update(n=seen_batches["n"] + 1), should_stop=stop)
    assert 0 < len(results) < 40 and clf.stats.analyzed == len(results)


def test_progress_callback_and_multithreading():
    chat = FakeChat()
    limiter = TokenLimiter(8000)  # reloj real: el cupo alcanza para esto sin esperar
    clf = Classifier(chat, limiter, workers=3, max_batch=8)
    progress = []
    results = clf.classify(jobs(48), on_progress=lambda done, total, stats: progress.append((done, total)))
    assert len({a.review_id for a in results}) == 48
    assert progress[-1] == (48, 48) and all(t == 48 for _, t in progress)


def test_max_tokens_grows_with_batch_size():
    assert max_tokens_for(1) < max_tokens_for(10) < max_tokens_for(40)


def test_invalid_json_from_the_model_splits_the_batch_instead_of_aborting():
    """Groq responde 400 'Failed to generate JSON' cuando el modelo arma un JSON roto (pasa en lotes grandes)."""

    class FlakyChat(FakeChat):
        def chat(self, messages, **kwargs):
            body = messages[1]["content"].split("Reseñas:\n", 1)[1]
            if len(re.findall(r"(?m)^#\d+$", body)) > 3:
                self.calls += 1
                raise LLMError("400: Failed to generate JSON. Please adjust your prompt.", status=400)
            return super().chat(messages, **kwargs)

    chat = FlakyChat()
    clf, _ = make_classifier(chat)
    results = clf.classify(jobs(14))
    assert len(results) == 14 and clf.stats.failed == 0
    assert clf.stats.json_failures >= 1 and max(chat.batch_sizes) <= 3


# --------------------------------------------------------------------------- cupo diario

DAILY = ("429: Rate limit reached for model `openai/gpt-oss-120b` in organization `org_x` service tier `on_demand` "
         "on tokens per day (TPD): Limit 200000, Used 199241, Requested 4322. Please try again in 21m34.3s. Need more tokens?")


@pytest.fixture(autouse=False)
def clean_quota():
    QUOTA.clear()
    yield
    QUOTA.clear()


def test_rate_limit_hits_tell_the_daily_quota_from_the_minute_one():
    assert retry_after_seconds("try again in 1h2m3.5s") == pytest.approx(3723.5)
    day = rate_limit_hit(LLMError(DAILY, status=429, retry_after=1295))
    assert (day.scope, day.wait_s, day.limit) == ("day", pytest.approx(1294.3), 200000)
    minute = rate_limit_hit(LLMError("429: ... on tokens per minute (TPM): Limit 8000. Please try again in 7.5s.", status=429))
    assert (minute.scope, minute.wait_s) == ("minute", 7.5)
    # sin el texto de Groq: una espera larga es el cupo diario; si no hay dato, se usa el encabezado retry-after
    assert rate_limit_hit(LLMError("429: sin detalle", status=429, retry_after=600)) == type(day)("day", 600, None)


def test_quota_state_reports_the_pause_and_keeps_its_start_while_it_trickles():
    clock = FakeClock()
    quota = QuotaState(clock=clock.now)
    assert quota.snapshot() is None
    quota.hit(600, 200000)
    first = quota.snapshot()
    assert first["daily_limit"] == 200000 and first["until"] > first["since"]
    clock.sleep(650)          # pasó la espera, pasó un lote y volvió a cortarse: es la misma racha
    quota.hit(300, None)
    again = quota.snapshot()
    assert again["since"] == first["since"] and again["daily_limit"] == 200000 and again["until"] > first["until"]
    clock.sleep(300 + 61)     # un minuto después de la última espera sin cortes: hay cupo
    assert quota.snapshot() is None


def test_waiting_for_the_daily_quota_does_not_use_up_attempts():
    chat = FakeChat(fail_first=7, message=DAILY)  # 7 cortes por cupo diario y después responde
    limiter, clock = make_limiter()
    quota, waits = QuotaState(clock=clock.now), []
    res = call_with_limits(chat, limiter, [{"role": "system", "content": "x"}, {"role": "user", "content": "Reseñas:\n#1\nMala espera."}],
                           200, on_wait=waits.append, quota=quota)
    assert res is not None and chat.calls == 8, "con 5 intentos, igual llega a la respuesta"
    assert len(waits) == 7 and all(w.scope == "day" and w.limit == 200000 for w in waits)
    assert sum(clock.slept) >= 7 * 1294, "esperó lo que pidió el proveedor cada vez"
    assert quota.snapshot() is not None


def test_a_long_wait_for_quota_stops_right_away_when_asked():
    limiter, clock = make_limiter()
    limiter.should_stop = lambda: sum(clock.slept) >= 3
    limiter.penalize(1300)
    with pytest.raises(Cancelled):
        limiter.acquire(100)
    assert sum(clock.slept) < 5 and max(clock.slept) <= 1.0, "mira cada segundo si se pidió detener"


def test_classifier_rides_out_the_daily_quota_without_losing_reviews(clean_quota):
    chat = FakeChat(fail_first=6, message=DAILY)
    clf, _ = make_classifier(chat)
    waits = []
    results = clf.classify(jobs(10), on_wait=waits.append)
    assert len(results) == 10 and clf.stats.failed == 0, "antes, tras 5 intentos el lote se perdía"
    assert len(waits) == 6 and QUOTA.snapshot()["daily_limit"] == 200000


def test_stopping_while_waiting_for_quota_keeps_what_was_done(clean_quota):
    chat = FakeChat(fail_first=1000, message=DAILY)
    clf, clock = make_classifier(chat)
    stop = {"now": False}
    results = clf.classify(jobs(10), should_stop=lambda: stop["now"], on_wait=lambda _: stop.update(now=True))
    assert results == [] and clf.stats.failed == 0, "lo que esperaba cupo queda pendiente, no fallido"
    assert chat.calls == 1 and sum(clock.slept) < 5
