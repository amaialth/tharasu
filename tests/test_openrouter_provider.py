import json

from backend import settings_manager
from backend.routers import settings as settings_router


class Response:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self):
        return json.dumps(self.payload).encode()


def test_openrouter_is_registered_for_key_management(monkeypatch):
    monkeypatch.setattr(settings_manager, "get_setting", lambda _key: None)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-" + "x" * 24)

    status = settings_manager.get_api_keys_status()["openrouter"]

    assert status["configured"] is True
    assert status["source"] == "env"
    assert status["name"] == "OpenRouter"
    assert status["masked"] == "sk-or-v1-...xxxx"


def test_openrouter_key_test_uses_auth_status_without_chat_completion(monkeypatch):
    requests = []

    def urlopen(request, timeout):
        requests.append((request, timeout))
        return Response({"data": {"label": "test-key"}})

    monkeypatch.setattr(settings_manager.urllib.request, "urlopen", urlopen)

    result = settings_manager.test_api_key("openrouter", "sk-or-v1-test-key")

    assert result["ok"] is True
    request, timeout = requests[0]
    assert request.full_url == "https://openrouter.ai/api/v1/auth/key"
    assert request.get_header("Authorization") == "Bearer sk-or-v1-test-key"
    assert timeout == 10


def test_openrouter_catalog_is_returned_by_settings_endpoint(monkeypatch):
    models = ["anthropic/claude-sonnet-4", "openai/gpt-4o-mini"]
    monkeypatch.setattr(settings_router, "fetch_openrouter_models", lambda: models)

    result = settings_router.list_openrouter_models()

    assert result == {"reachable": True, "models": models, "count": 2}


def test_openrouter_catalog_keeps_tool_models_and_unknown_capability_models(monkeypatch):
    payload = {
        "data": [
            {"id": "anthropic/tool-model", "supported_parameters": ["tools"]},
            {"id": "openai/no-tools", "supported_parameters": ["temperature"]},
        ]
    }

    monkeypatch.setattr(
        settings_manager.urllib.request,
        "urlopen",
        lambda *_args, **_kwargs: Response(payload),
    )

    assert settings_manager.fetch_openrouter_models() == ["anthropic/tool-model"]


def test_llm_factory_uses_openrouter_compatible_endpoint(monkeypatch):
    from tradingagents.llm_clients import openai_client
    from tradingagents.llm_clients.factory import create_llm_client

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-test-key")
    monkeypatch.setattr(openai_client, "NormalizedChatOpenAI", lambda **kwargs: kwargs)

    config = create_llm_client("openrouter", "anthropic/claude-sonnet-4").get_llm()

    assert config["base_url"] == "https://openrouter.ai/api/v1"
    assert config["api_key"] == "sk-or-v1-test-key"
    assert config["model"] == "anthropic/claude-sonnet-4"
    assert "use_responses_api" not in config
