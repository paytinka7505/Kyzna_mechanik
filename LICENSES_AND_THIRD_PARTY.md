# Third-party libraries, models and APIs

Проект создан в рамках текущего спринта. Ранее созданные внутренние наработки не использовались. Ниже — фактически используемые и опциональные зависимости; версии фиксируются установленным окружением (`pip freeze` для release).

## Runtime

- FastAPI, Starlette, Uvicorn — web API/ASGI.
- Pydantic, pydantic-settings — контракты и конфигурация.
- httpx/httpcore — HTTP clients.
- NumPy — численные операции.
- rank-bm25 — lexical retrieval.
- PyMuPDF — PDF text/rendering; перед коммерческим использованием проверить AGPL/commercial licensing условия конкретной версии.
- Pillow — OCR image conversion.
- pytesseract + системный Tesseract OCR (`rus`, `eng`) — OCR.
- SQLite (Python stdlib) — локальное хранилище.
- Caddy Docker image — HTTPS reverse proxy.
- Docker/Python base images — контейнерный runtime.

## Опциональные ML dependencies

- sentence-transformers, PyTorch, Transformers и их транзитивные зависимости.
- `intfloat/multilingual-e5-small` — только если включён dense index.
- CrossEncoder, указанный в `RERANKER_MODEL` — только если явно настроен.

Перед использованием конкретных model weights необходимо внести их точную версию/revision, источник и лицензию в release-описание. Offline demo их не скачивает.

## External APIs и браузерные возможности

- OpenAI-compatible `/chat/completions`, модель задаётся `LLM_MODEL`; провайдер и тариф раскрываются в описании стенда.
- Web Speech API — только по кнопке пользователя, поддержка и обработка речи зависят от браузера.
- Mock ML/ТОиР — собственный код проекта.

## Данные

- `data/demo` — собственные синтетические ТС и проверки.
- `data/demo_kb` — собственные учебные чанки, явно помеченные как синтетические; не являются выдержками из руководств и не содержат реальных нормативов.
- PDF заказчика и производные приватные индексы не включены в репозиторий.

Перед сдачей выполнить `python -m pip freeze > requirements-freeze.txt` на целевом стенде, приложить список к описанию и перепроверить лицензии. `requirements-freeze.txt` создаётся на стенде и не является заменой перечня выше.
