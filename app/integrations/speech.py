import httpx

from app.config import Settings
from app.domain import ToolError


class SpeechToTextClient:
    MAX_AUDIO_SIZE = 15 * 1024 * 1024
    SUPPORTED_LANGUAGES = {"ru", "en", "hi"}

    def __init__(self, settings: Settings):
        self.settings = settings

    async def transcribe(
        self, content: bytes, filename: str, content_type: str, language: str = ""
    ) -> str:
        if not content:
            raise ToolError("STT_EMPTY_AUDIO", "Аудиофайл не должен быть пустым")
        if len(content) > self.MAX_AUDIO_SIZE:
            raise ToolError(
                "STT_AUDIO_TOO_LARGE", "Размер аудиофайла не должен превышать 15 МиБ"
            )
        if language and language not in self.SUPPORTED_LANGUAGES:
            raise ToolError(
                "STT_INVALID_LANGUAGE", "Поддерживаются только языки: ru, en, hi"
            )

        model = self.settings.stt_model.strip()
        if not model:
            raise ToolError(
                "STT_MODEL_NOT_CONFIGURED", "Не настроена модель распознавания речи (STT_MODEL)"
            )
        api_key = self.settings.llm_api_key.strip()
        if not api_key or api_key == "replace_me":
            raise ToolError(
                "STT_API_KEY_NOT_CONFIGURED", "Не настроен действительный LLM_API_KEY"
            )

        data = {"model": model}
        if language:
            data["language"] = language
        try:
            async with httpx.AsyncClient(
                timeout=self.settings.stt_timeout_seconds
            ) as client:
                response = await client.post(
                    f"{self.settings.llm_base_url.rstrip('/')}/audio/transcriptions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    files={"file": (filename, content, content_type)},
                    data=data,
                )
        except httpx.TimeoutException as exc:
            raise ToolError(
                "STT_TIMEOUT", "Сервис распознавания речи не ответил вовремя", True
            ) from exc
        except httpx.HTTPError as exc:
            raise ToolError(
                "STT_UNAVAILABLE", "Сервис распознавания речи недоступен", True
            ) from exc

        if response.status_code != 200:
            retryable = response.status_code in {408, 429} or response.status_code >= 500
            raise ToolError(
                "STT_HTTP_ERROR",
                f"Сервис распознавания речи вернул HTTP {response.status_code}",
                retryable,
            )
        try:
            result = response.json()
        except (ValueError, TypeError) as exc:
            raise ToolError(
                "STT_INVALID_RESPONSE", "Сервис распознавания речи вернул некорректный JSON", True
            ) from exc
        if not isinstance(result, dict) or not isinstance(result.get("text"), str):
            raise ToolError(
                "STT_INVALID_RESPONSE", "Сервис распознавания речи вернул некорректный ответ", True
            )
        text = result["text"]
        if not text.strip():
            raise ToolError(
                "STT_INVALID_RESPONSE", "Сервис распознавания речи вернул пустой текст", True
            )
        return text
