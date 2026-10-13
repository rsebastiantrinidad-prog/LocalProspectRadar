import httpx
import pytest

from gmaps_scraper.llm.client import ChatClient, LLMError, extract_json

KEY = "clave_falsa_de_prueba"


def make_client(handler, model="modelo-x") -> ChatClient:
    return ChatClient(KEY, model, base_url="https://llm.test/v1", client=httpx.Client(transport=httpx.MockTransport(handler)))


@pytest.mark.parametrize("text, expected", [
    ('{"a": 1}', {"a": 1}),
    ('```json\n{"a": 1}\n```', {"a": 1}),
    ('Claro, acá va: {"items": [1, 2]} ¡espero que sirva!', {"items": [1, 2]}),
    ("sin json", None), ("", None), ("{roto", None),
])
def test_extract_json_is_tolerant(text, expected):
    assert extract_json(text) == expected


def test_chat_sends_json_mode_and_returns_usage_and_rate_limits():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == f"Bearer {KEY}"
        seen["body"] = request.read()
        return httpx.Response(
            200,
            json={"model": "modelo-x", "choices": [{"message": {"content": '```json\n{"ok": true}\n```'}}],
                  "usage": {"prompt_tokens": 120, "completion_tokens": 30}},
            headers={"x-ratelimit-remaining-tokens": "5829", "x-ratelimit-reset-tokens": "16.2s"},
        )

    res = make_client(handler).chat([{"role": "user", "content": "hola"}], json_mode=True, extra={"reasoning_effort": "low"})
    assert res.parsed == {"ok": True} and (res.prompt_tokens, res.completion_tokens) == (120, 30)
    assert res.rate_limits == {"x-ratelimit-remaining-tokens": "5829", "x-ratelimit-reset-tokens": "16.2s"}
    assert b'"response_format"' in seen["body"] and b'"reasoning_effort"' in seen["body"]


def test_errors_keep_status_and_never_leak_the_key():
    def handler(request):
        return httpx.Response(429, json={"error": {"message": f"límite alcanzado para {KEY}"}})

    with pytest.raises(LLMError) as exc:
        make_client(handler).chat([{"role": "user", "content": "x"}])
    assert exc.value.status == 429 and KEY not in str(exc.value)


def test_requires_key_and_model():
    with pytest.raises(LLMError, match="clave"):
        ChatClient("")
    with pytest.raises(LLMError, match="modelo"):
        make_client(lambda r: httpx.Response(200, json={}), model=None).chat([{"role": "user", "content": "x"}])


def test_list_models_sorted():
    def handler(request):
        return httpx.Response(200, json={"data": [{"id": "b"}, {"id": "a"}]})

    assert [m["id"] for m in make_client(handler).list_models()] == ["a", "b"]
