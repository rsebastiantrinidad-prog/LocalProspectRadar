"""Dobles del análisis profundo: Apify y Groq falsos, sin red ni costo."""
import re

from gmaps_scraper.llm.client import ChatResult
from gmaps_scraper.providers.apify import ApifyError, ApifyRun

TEXTS = [
    "Esperé dos horas con turno. Nadie me avisó nada.",
    "El trato fue pésimo. La recepcionista me gritó.",
    "Me cobraron de más. El precio no era el acordado.",
    "Ok.",  # sin texto suficiente para analizar
]


def maps_url(i: int) -> str:
    return f"https://www.google.com/maps/place/Negocio+{i}/data=!4m7!3m6!1s0x9432a28b{i:08x}:0xd7d9ce46{i:08x}!8m2"


def reputation(neg1: int, neg2: int = 0, neg3: int = 0, pos: int = 20) -> dict:
    stars = {"1": neg1, "2": neg2, "3": neg3, "4": 0, "5": pos}
    total = sum(stars.values())
    return {"stars": stars, "total": total, "negative_ratio": round((neg1 + neg2) / total, 4) if total else None}


def lead_row(i: int, rep: dict | None, category: str = "veterinarias") -> dict:
    return {"id": f"lead-{i}", "name": f"Negocio {i}", "maps_url": maps_url(i), "reputation": rep,
            "query_category": category}


class FakeApify:
    """Devuelve `maxReviews` reseñas por negocio, con los mismos fid/cid que la URL, más una ajena."""

    def __init__(self, fail: bool = False) -> None:
        self.inputs: list[dict] = []
        self.caps: list[float] = []
        self.fail = fail

    def run_actor(self, actor_id, run_input, max_cost_usd=None, timeout_s=900):
        self.inputs.append(run_input)
        self.caps.append(max_cost_usd)
        if self.fail:
            raise ApifyError("402: Sin crédito")
        items = []
        for start in run_input["startUrls"]:
            first, second = re.search(r"!1s(0x[0-9a-f]+):(0x[0-9a-f]+)", start["url"]).groups()
            for k in range(run_input["maxReviews"]):
                items.append({
                    "reviewId": f"{first}-{k}", "fid": f"{first}:{second}", "cid": str(int(second, 16)),
                    "stars": 1 + k % 3, "text": TEXTS[k % len(TEXTS)], "publishedAtDate": f"2026-0{1 + k % 9}-10T10:00:00.000Z",
                    "name": "NO GUARDAR", "reviewerNumberOfReviews": 7, "isLocalGuide": True,
                })
        items.append({"reviewId": "ajena", "fid": "0x1:0x2", "cid": "2", "stars": 1, "text": "otro negocio"})
        return ApifyRun(run_id=f"run-{len(self.inputs)}", status="SUCCEEDED", items=items,
                        cost_usd=round(len(items) * 0.0006 + 0.00005, 5))


class FakeGroq:
    """Clasifica por palabras clave y unifica etiquetas de espera; cuenta las llamadas de cada tipo."""

    model = "fake-model"

    def __init__(self) -> None:
        self.classify_calls = 0
        self.merge_calls = 0
        self.merge_prompts: list[str] = []

    def chat(self, messages, json_mode=False, max_tokens=0, extra=None, **_):
        content = messages[-1]["content"]
        if "Etiquetas (número, etiqueta, menciones):" in content:
            self.merge_calls += 1
            self.merge_prompts.append(content)
            listing = content.split("Etiquetas (número, etiqueta, menciones):\n", 1)[1]
            groups: dict[str, list[int]] = {}
            for n, label in re.findall(r"(?m)^(\d+) (.+) \(\d+\)$", listing):
                name = "espera larga con turno" if ("espera" in label or "demora" in label) else label
                groups.setdefault(name, []).append(int(n))
            parsed = {"g": [[name, ids] for name, ids in groups.items()]}
        else:
            self.classify_calls += 1
            blocks = re.split(r"(?m)^#(\d+)\n", content.split("Reseñas:\n", 1)[1])[1:]
            entries = []
            for i in range(0, len(blocks), 2):
                idx, text = int(blocks[i]), blocks[i + 1].lower()
                problems = []
                if "esperé" in text:
                    problems.append([2, "espera de dos horas" if idx % 2 else "demora de horas con turno", 2, [1]])
                if "trato" in text:
                    problems.append([1, "recepcionista grosera", 2, [2]])
                if "cobraron" in text:
                    problems.append([4, "cobro mayor al acordado", 3, [1, 2]])
                entries.append([idx, problems])
            parsed = {"r": entries}
        return ChatResult(content="", parsed=parsed, model=self.model, latency_s=0.0, prompt_tokens=len(content) // 4,
                          completion_tokens=40, rate_limits={"x-ratelimit-limit-tokens": "250000"})
