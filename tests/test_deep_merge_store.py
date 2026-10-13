import pytest

from gmaps_scraper.deep.classifier import TokenLimiter
from gmaps_scraper.deep.merge import LabelMerger, apply_groups, parse_groups
from gmaps_scraper.deep.store import DeepStore
from gmaps_scraper.llm.client import LLMError
from tests.deep_fakes import FakeGroq


# --------------------------------------------------------------------------- unificación

def test_parse_groups_validates_and_keeps_unassigned_labels():
    labels = ["demora del turno", "espera larga", "cobro extra", "baño sucio"]
    parsed = {"g": [["Espera Larga!", [1, 2, 9]], ["otra", [2]], ["", [3]], "basura", ["cobro sorpresa", [3]]]}
    assert parse_groups(parsed, labels) == {
        "demora del turno": "espera larga", "espera larga": "espera larga",   # la 2 ya tenía grupo: no se mueve
        "cobro extra": "cobro sorpresa", "baño sucio": "baño sucio",          # sin asignar: grupo propio
    }
    assert parse_groups(None, ["a"]) == {"a": "a"}


def problems(*pairs):
    return [{"theme": t, "label": label} for t, label in pairs]


def test_merger_only_sends_new_labels_and_passes_known_groups():
    groq = FakeGroq()
    merger = LabelMerger(groq, TokenLimiter(250_000))
    known = {(2, "turno demorado"): "espera larga con turno"}
    new = merger.merge("veterinarias", problems((2, "turno demorado"), (2, "demora en la guardia"), (2, "espera de horas"),
                                                (4, "cobro sorpresa")), known)
    assert new == {(2, "demora en la guardia"): "espera larga con turno", (2, "espera de horas"): "espera larga con turno",
                   (4, "cobro sorpresa"): "cobro sorpresa"}
    assert groq.merge_calls == 1, "un tema con una sola etiqueta nueva y sin grupos no necesita al modelo"
    assert "Grupos existentes: espera larga con turno" in groq.merge_prompts[0]
    assert "turno demorado" not in groq.merge_prompts[0].split("Etiquetas (número")[1]


class FailingGroq(FakeGroq):
    def __init__(self, error):
        super().__init__()
        self.error = error

    def chat(self, *args, **kwargs):
        self.merge_calls += 1
        raise self.error


def test_merger_falls_back_to_each_label_on_its_own_when_the_model_fails():
    merger = LabelMerger(FailingGroq(LLMError("Bad request", status=400)), TokenLimiter(250_000))
    new = merger.merge("x", problems((2, "a uno"), (2, "b dos")), {})
    assert new == {(2, "a uno"): "a uno", (2, "b dos"): "b dos"} and merger.stats.fallbacks == 2


@pytest.mark.parametrize("message", ["Failed to generate JSON", "Failed to validate JSON. Please adjust your prompt."])
def test_merger_splits_labels_when_the_model_returns_invalid_json(message):
    groq = FailingGroq(LLMError(message, status=400))
    merger = LabelMerger(groq, TokenLimiter(250_000))
    merger.merge("x", problems(*[(2, f"etiqueta {i}") for i in range(30)]), {})
    assert merger.stats.json_failures > 1 and groq.merge_calls > 1, "partió el grupo antes de rendirse"


def test_apply_groups_defaults_to_the_label():
    rows = apply_groups([{"theme": 2, "label": "a"}, {"theme": 2, "label": "b"}], {(2, "a"): "grupo"})
    assert [r["group"] for r in rows] == ["grupo", "b"]


# --------------------------------------------------------------------------- base

def test_store_keeps_reviews_once_and_tracks_what_is_pending(tmp_path):
    store = DeepStore(tmp_path / "deep.db")
    store.upsert_business("L1", "Negocio", "veterinarias", fid="0x1:0x2", stars={1: 3, 5: 9})
    reviews = [{"review_id": "r1", "stars": 1, "text": "Esperé dos horas y nadie me atendió."},
               {"review_id": "r2", "stars": 5, "text": "Excelente atención, muy recomendable."},
               {"review_id": "r3", "stars": 2, "text": "Mal."}]
    assert store.add_reviews("L1", reviews) == 3
    assert store.add_reviews("L1", reviews) == 0, "las conocidas no se vuelven a guardar"
    assert store.review_counts() == {"L1": 2}
    assert [r["review_id"] for r in store.pending_reviews("v1", ["L1"])] == ["r1"], "solo negativas con texto"

    store.save_analyses("v1", "m", [("r1", [{"theme": 2, "label": "espera", "gravity": 2, "quote": "Esperé"}])])
    assert store.pending_reviews("v1", ["L1"]) == [] and len(store.pending_reviews("v2", ["L1"])) == 1
    store.save_analyses("v1", "m", [("r1", [])])
    assert store.problem_rows("v1") == [] and len(store.analyzed_reviews("v1")) == 1, "reanalizar reemplaza los problemas"
    assert store.businesses()[0]["stars"] == {1: 3, 5: 9}


def test_store_runs_roundtrip_and_stale_runs(tmp_path):
    store = DeepStore(tmp_path / "deep.db")
    run_id = store.create_run({"sector": "veterinarias"})
    store.update_run(run_id, progress={"stage": "fetch"}, cost_usd=0.5)
    store.save_label_groups("veterinarias", {(2, "a"): "b"})
    assert store.label_groups("veterinarias") == {(2, "a"): "b"} and store.label_groups("otro") == {}
    run = store.get_run(run_id)
    assert run["params"] == {"sector": "veterinarias"} and run["progress"] == {"stage": "fetch"} and run["cost_usd"] == 0.5
    store.mark_stale_runs()
    assert store.get_run(run_id)["status"] == "stopped"
    store.finish_run(run_id, "done", report={"ok": True})
    assert store.get_run(run_id)["report"] == {"ok": True} and "report" not in store.list_runs()[0]
