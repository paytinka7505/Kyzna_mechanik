import asyncio
from types import SimpleNamespace

import httpx
import pytest

import app.integrations.speech as speech_module
from app.domain import ToolError
from app.integrations.speech import SpeechToTextClient


class FakeResponse:
    def __init__(self, status_code=200, payload=None, json_error=None):
        self.status_code = status_code
        self.payload = payload
        self.json_error = json_error

    def json(self):
        if self.json_error is not None:
            raise self.json_error
        return self.payload


@pytest.fixture
def stt_settings():
    return SimpleNamespace(
        llm_base_url="https://polza.ai/api/v1/",
        llm_api_key="test-key",
        stt_model="whisper-1",
        stt_timeout_seconds=12.5,
    )


def install_http_mock(monkeypatch, response):
    calls = []

    class FakeAsyncClient:
        def __init__(self, timeout):
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return False

        async def post(self, url, **kwargs):
            calls.append({"url": url, "timeout": self.timeout, **kwargs})
            if isinstance(response, Exception):
                raise response
            return response

    monkeypatch.setattr(speech_module.httpx, "AsyncClient", FakeAsyncClient)
    return calls


def transcribe(client, **overrides):
    kwargs = {
        "content": b"audio-data",
        "filename": "voice.ogg",
        "content_type": "audio/ogg",
        "language": "ru",
    }
    kwargs.update(overrides)
    return asyncio.run(client.transcribe(**kwargs))


@pytest.mark.parametrize("language", ["ru", "en", "hi"])
def test_transcribe_sends_openai_compatible_multipart_request(
    monkeypatch, stt_settings, language
):
    calls = install_http_mock(monkeypatch, FakeResponse(payload={"text": "Результат"}))
    client = SpeechToTextClient(stt_settings)

    result = transcribe(client, language=language)

    assert result == "Результат"
    assert calls == [
        {
            "url": "https://polza.ai/api/v1/audio/transcriptions",
            "timeout": 12.5,
            "headers": {"Authorization": "Bearer test-key"},
            "files": {"file": ("voice.ogg", b"audio-data", "audio/ogg")},
            "data": {"model": "whisper-1", "language": language},
        }
    ]


def test_transcribe_omits_unspecified_language(monkeypatch, stt_settings):
    calls = install_http_mock(monkeypatch, FakeResponse(payload={"text": "Text"}))

    assert transcribe(SpeechToTextClient(stt_settings), language="") == "Text"
    assert calls[0]["data"] == {"model": "whisper-1"}


@pytest.mark.parametrize(
    ("content", "code"),
    [
        (b"", "STT_EMPTY_AUDIO"),
        (b"x" * (15 * 1024 * 1024 + 1), "STT_AUDIO_TOO_LARGE"),
    ],
)
def test_transcribe_validates_audio(monkeypatch, stt_settings, content, code):
    calls = install_http_mock(monkeypatch, FakeResponse(payload={"text": "Text"}))

    with pytest.raises(ToolError) as exc_info:
        transcribe(SpeechToTextClient(stt_settings), content=content)

    assert exc_info.value.code == code
    assert exc_info.value.message
    assert calls == []


def test_transcribe_rejects_unsupported_language(monkeypatch, stt_settings):
    calls = install_http_mock(monkeypatch, FakeResponse(payload={"text": "Text"}))

    with pytest.raises(ToolError) as exc_info:
        transcribe(SpeechToTextClient(stt_settings), language="de")

    assert exc_info.value.code == "STT_INVALID_LANGUAGE"
    assert calls == []


@pytest.mark.parametrize("model", ["", "   "])
def test_transcribe_requires_model(monkeypatch, stt_settings, model):
    stt_settings.stt_model = model
    calls = install_http_mock(monkeypatch, FakeResponse(payload={"text": "Text"}))

    with pytest.raises(ToolError) as exc_info:
        transcribe(SpeechToTextClient(stt_settings))

    assert exc_info.value.code == "STT_MODEL_NOT_CONFIGURED"
    assert calls == []


@pytest.mark.parametrize("api_key", ["", "   ", "replace_me"])
def test_transcribe_requires_valid_api_key(monkeypatch, stt_settings, api_key):
    stt_settings.llm_api_key = api_key
    calls = install_http_mock(monkeypatch, FakeResponse(payload={"text": "Text"}))

    with pytest.raises(ToolError) as exc_info:
        transcribe(SpeechToTextClient(stt_settings))

    assert exc_info.value.code == "STT_API_KEY_NOT_CONFIGURED"
    assert calls == []


@pytest.mark.parametrize(
    ("status_code", "retryable"), [(400, False), (429, True), (503, True)]
)
def test_transcribe_handles_http_errors(
    monkeypatch, stt_settings, status_code, retryable
):
    install_http_mock(monkeypatch, FakeResponse(status_code=status_code))

    with pytest.raises(ToolError) as exc_info:
        transcribe(SpeechToTextClient(stt_settings))

    assert exc_info.value.code == "STT_HTTP_ERROR"
    assert str(status_code) in exc_info.value.message
    assert exc_info.value.retryable is retryable


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (httpx.ReadTimeout("timeout"), "STT_TIMEOUT"),
        (httpx.ConnectError("unavailable"), "STT_UNAVAILABLE"),
    ],
)
def test_transcribe_handles_network_errors(monkeypatch, stt_settings, error, code):
    install_http_mock(monkeypatch, error)

    with pytest.raises(ToolError) as exc_info:
        transcribe(SpeechToTextClient(stt_settings))

    assert exc_info.value.code == code
    assert exc_info.value.retryable is True


def test_transcribe_rejects_invalid_json(monkeypatch, stt_settings):
    install_http_mock(
        monkeypatch, FakeResponse(json_error=ValueError("invalid JSON"))
    )

    with pytest.raises(ToolError) as exc_info:
        transcribe(SpeechToTextClient(stt_settings))

    assert exc_info.value.code == "STT_INVALID_RESPONSE"
    assert exc_info.value.retryable is True


@pytest.mark.parametrize("payload", [None, [], {}, {"text": None}, {"text": "  "}])
def test_transcribe_rejects_invalid_response_contract(
    monkeypatch, stt_settings, payload
):
    install_http_mock(monkeypatch, FakeResponse(payload=payload))

    with pytest.raises(ToolError) as exc_info:
        transcribe(SpeechToTextClient(stt_settings))

    assert exc_info.value.code == "STT_INVALID_RESPONSE"
