"""Mistral as a provider: key detection, profiles keep fitting models, and the client against a mocked API."""
from __future__ import annotations

import json

import httpx
import pytest

from cadpipe.keys import Keys, detect_provider
from cadpipe.mistral import MistralClient, MistralPrices
from cadpipe.models_config import ModelsConfig

from .conftest import PNG

MISTRAL_KEY = "A" * 28 + "9xYz"  # 32 letters/digits, like a real Mistral key


def test_detect_provider():
    assert detect_provider(MISTRAL_KEY) == "mistral"
    assert detect_provider("sk-or-v1-" + "a" * 64) == "openrouter"


def test_profiles_pick_a_key_per_role(root):
    mc = ModelsConfig(root / "app" / "agents" / "models.yaml")
    keys = Keys(root / "app" / ".state" / "keys.yaml", mc, env_key="sk-or-v1-env")
    assert keys.add_key("Mistral", MISTRAL_KEY)["provider"] == "mistral"
    # a new profile on a Mistral key starts from Mistral's defaults on every role
    m = keys.add_profile("Mistral", "mistral")
    assert {r["provider"] for r in m["roles"].values()} == {"mistral"} and m["keys"] == ["Mistral"]
    assert m["roles"]["coder"]["model"] == mc.load("mistral")["coder"]["model"]
    assert keys.credentials("coder", "mistral") == (MISTRAL_KEY, "mistral")
    # one role on the OpenRouter key: its model resets to OpenRouter's default, the rest stay on Mistral
    p = keys.update_profile("mistral", roles={"concept_image": {"key": "main"}})
    assert p["roles"]["concept_image"]["provider"] == "openrouter"
    assert p["roles"]["concept_image"]["model"] == mc.load()["concept_image"]["model"]
    assert p["roles"]["coder"]["provider"] == "mistral" and sorted(p["keys"]) == ["Main", "Mistral"]
    assert keys.credentials("concept_image", "mistral") == ("sk-or-v1-env", "openrouter")
    # both keys are in use now
    assert {k["id"]: k["used_by"] for k in keys.list_keys()} == {"main": ["Default", "Mistral"],
                                                                 "mistral": ["Mistral"]}
    # key + model in one go keeps the model; a whole-profile key switch keeps other settings
    keys.update_profile("default", roles={"coder": {"key": "mistral", "model": "codestral-latest", "max_iterations": 2}})
    assert keys.role("coder")["model"] == "codestral-latest" and keys.role("coder")["max_iterations"] == 2
    keys.update_profile("default", key_id="main")
    assert keys.role("coder")["model"] == mc.load()["coder"]["model"] and keys.role("coder")["max_iterations"] == 2
    assert keys.provider_secret("mistral") == MISTRAL_KEY and keys.provider_secret("openrouter") == "sk-or-v1-env"


def test_one_key_profiles_migrate_to_a_key_per_role(root):
    import yaml

    f = root / "app" / ".state" / "keys.yaml"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(yaml.safe_dump({"keys": [{"id": "or", "name": "OR", "provider": "openrouter", "key": "sk-or-v1-x"}],
                                 "default_profile": "p",
                                 "profiles": [{"id": "p", "name": "P", "key": "or",
                                               "roles": {"coder": {"model": "a/coder"}}}]}))
    keys = Keys(f, ModelsConfig(root / "app" / "agents" / "models.yaml"))
    assert all(r["key"] == "or" for r in keys.list_profiles()["profiles"][0]["roles"].values())
    assert keys.role("coder")["model"] == "a/coder"
    saved = yaml.safe_load(f.read_text())["profiles"][0]
    assert "key" not in saved and saved["roles"]["image_brief"]["key"] == "or"


def test_old_mistral_key_with_openrouter_models_is_fixed_on_start(root):
    """A Mistral key saved before providers existed: detected, and its profile's OpenRouter models replaced."""
    import yaml

    f = root / "app" / ".state" / "keys.yaml"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(yaml.safe_dump({"keys": [{"id": "m", "name": "M", "key": MISTRAL_KEY}], "default_profile": "m",
                                 "profiles": [{"id": "m", "name": "M", "key": "m",
                                               "roles": {"coder": {"model": "mistralai/devstral-medium"},
                                                         "spec": {"model": "magistral-medium-latest"}}}]}))
    mc = ModelsConfig(root / "app" / "agents" / "models.yaml")
    keys = Keys(f, mc)
    assert keys.list_keys()[0]["provider"] == "mistral"
    assert keys.role("coder", "m")["model"] == mc.load("mistral")["coder"]["model"]
    assert keys.role("spec", "m")["model"] == "magistral-medium-latest"  # already a Mistral id: kept
    assert "provider: mistral" in f.read_text()


class FakeMistral:
    """Just enough of api.mistral.ai for the client."""

    def __init__(self, inline_images=True):
        self.inline_images = inline_images
        self.requests: list[tuple[str, str, dict]] = []
        self.deleted: list[str] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content) if req.content else {}
        path = req.url.path
        self.requests.append((req.method, path, body))
        assert req.headers["authorization"] == f"Bearer {MISTRAL_KEY}"
        if path == "/v1/chat/completions":
            if "reasoning_effort" in body:
                return httpx.Response(422, json={"detail": "reasoning_effort is not supported for this model"})
            return httpx.Response(200, json={
                "model": body["model"],
                "choices": [{"message": {"content": [{"type": "thinking", "thinking": [{"type": "text", "text": "hm"}]},
                                                     {"type": "text", "text": "hello"}]}}],
                "usage": {"prompt_tokens": 1_000_000, "completion_tokens": 500_000}})
        if path == "/v1/conversations":
            if "agent_id" not in body and not self.inline_images:
                return httpx.Response(422, json={"detail": "agent_id is required"})
            return httpx.Response(200, json={"outputs": [
                {"type": "tool.execution", "name": "image_generation"},
                {"type": "message.output", "content": [
                    {"type": "text", "text": "Here is your image"},
                    {"type": "tool_file", "tool": "image_generation", "file_id": "f-1",
                     "file_name": "image_generated_0", "file_type": "png"}]}],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "connectors": {"image_generation": 1}}})
        if path == "/v1/agents" and req.method == "GET":
            return httpx.Response(200, json=[])
        if path == "/v1/agents" and req.method == "POST":
            assert body["tools"] == [{"type": "image_generation"}]
            return httpx.Response(200, json={"id": "ag_1", "name": body["name"], "model": body["model"]})
        if path == "/v1/files/f-1/content":
            return httpx.Response(200, content=PNG)
        if path == "/v1/files/f-1" and req.method == "DELETE":
            self.deleted.append("f-1")
            return httpx.Response(200, json={"deleted": True})
        return httpx.Response(404, json={"detail": "not found"})


@pytest.fixture
def prices(root):
    return MistralPrices(root / "app" / "agents" / "mistral_prices.yaml")


def test_mistral_chat(prices):
    api = FakeMistral()
    c = MistralClient(MISTRAL_KEY, prices, transport=httpx.MockTransport(api))
    res = c.chat("mistral-medium-latest", [{"role": "user", "content": "hi"}], reasoning_effort="high", json_mode=True)
    assert res.text == "hello"  # thinking chunks dropped
    pin, pout = prices.per_m("mistral-medium-latest")
    assert res.cost == pytest.approx(pin + pout / 2)  # estimated from tokens
    assert [r[2].get("reasoning_effort") for r in api.requests] == ["high", None]  # retried without it
    c.chat("mistral-medium-latest", [{"role": "user", "content": "hi"}], reasoning_effort="high")
    assert "reasoning_effort" not in api.requests[-1][2]  # remembered


@pytest.mark.parametrize("inline", [True, False])
def test_mistral_image(prices, inline):
    api = FakeMistral(inline_images=inline)
    c = MistralClient(MISTRAL_KEY, prices, transport=httpx.MockTransport(api))
    img = c.image("mistral-medium-latest", "a cable comb")
    assert img.data == PNG and img.media_type == "image/png"
    assert img.cost == pytest.approx(prices.image)
    assert api.deleted == ["f-1"]
    convs = [b for m, p, b in api.requests if p == "/v1/conversations"]
    assert convs[-1]["inputs"] == "a cable comb"
    if inline:
        assert convs[0]["tools"] == [{"type": "image_generation"}] and len(convs) == 1
    else:
        assert convs[-1]["agent_id"] == "ag_1"
        c.image("mistral-medium-latest", "again")  # agent reused, no inline attempt
        assert sum(1 for m, p, _ in api.requests if p == "/v1/agents" and m == "POST") == 1


def test_mistral_image_as_signed_url(prices, monkeypatch):
    """What the API returned live: the URL in the tool result (and as markdown in the reply), no tool_file."""
    url = "https://example.blob.core.windows.net/images/x/image.jpg?se=2026&sig=abc"

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/v1/conversations"
        return httpx.Response(200, json={"outputs": [
            {"type": "tool.execution", "name": "image_generation", "info": {"result": json.dumps({"url": url})}},
            {"type": "message.output", "content": f"Here it is:\n\n![Comb]({url})"}],
            "usage": {"prompt_tokens": 180, "completion_tokens": 341, "connector_tokens": 290,
                      "connectors": {"image_generation": 1}}})

    fetched = []

    def fake_get(u, **kw):
        fetched.append((u, kw))
        return httpx.Response(200, content=b"\xff\xd8\xff\xe0jpeg", headers={"content-type": "application/octet-stream"})

    monkeypatch.setattr("cadpipe.mistral.httpx.get", fake_get)
    c = MistralClient(MISTRAL_KEY, prices, transport=httpx.MockTransport(handler))
    img = c.image("mistral-medium-latest", "a comb")
    assert img.data == b"\xff\xd8\xff\xe0jpeg" and img.media_type == "image/jpeg"
    assert fetched[0][0] == url and "headers" not in fetched[0][1]  # the API key isn't sent to the storage host
    assert img.cost > prices.image
