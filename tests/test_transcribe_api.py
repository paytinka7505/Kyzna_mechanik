from fastapi.testclient import TestClient

from app.integrations.speech import SpeechToTextClient
from app.main import create_app


def test_transcribe_api_passes_audio_and_selected_language(monkeypatch, settings):
    received = {}

    async def fake_transcribe(self, content, filename, content_type, language):
        received.update({
            "content": content, "filename": filename,
            "content_type": content_type, "language": language,
        })
        return "Распознанный текст"

    monkeypatch.setattr(SpeechToTextClient, "transcribe", fake_transcribe)
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/transcribe?language=hi",
            content=b"test-audio",
            headers={"Content-Type": "audio/webm", "X-Audio-Filename": "voice.webm"},
        )

    assert response.status_code == 200
    assert response.json() == {"text": "Распознанный текст", "language": "hi"}
    assert received == {
        "content": b"test-audio", "filename": "voice.webm",
        "content_type": "audio/webm", "language": "hi",
    }
