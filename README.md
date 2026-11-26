# Цифровой механик

Веб-прототип помощника механика: получает готовый вердикт акустической ML-диагностики, объясняет его, ищет действия в руководстве именно для выбранного двигателя и формирует заявку в ТОиР только после подтверждения механика.

> **Важно:** в репозитории нет PDF заказчика и реальных нормативов. Для запуска без материалов заказчика используется явно помеченная **синтетическая учебная KB**. Её значения нельзя применять к реальным двигателям. Для защиты проекта необходимо построить приватный индекс из предоставленных PDF и установить `ALLOW_DEMO_KB=false`.

## Что реализовано

- адаптивный мобильный веб-чат, выбор ТС и проверки;
- отдельные tools: vehicle info, diagnosis, RAG, history, draft, submit, fleet;
- OpenAI-compatible LLM tool-calling loop (`AGENT_MODE=llm`);
- детерминированный офлайн-планировщик для разработки (`AGENT_MODE=local`), явно обозначенный в UI;
- разные исходы `normal/anomaly/check_failed`, hard gate для `bad`, soft gate для warning/confidence;
- engine-isolated BM25 retrieval, опциональные E5 embeddings и CrossEncoder reranker;
- проверка `chunk_id`, документа, PDF-страницы и чисел с единицами в операциях;
- двухшаговая заявка, локальные `ticket_id`, защита от повторной отправки;
- история 3–5 проверок, SVG-график без прогнозов;
- сводка по 50 ТС: норма/внимание/карантин/в ремонте;
- чек-лист операций и голосовой ввод Web Speech с текстовым fallback;
- отдельные Mock ML и Mock ТОиР по указанным HTTP-контрактам;
- SQLite-память диагностик, черновиков, заявок, чек-листа и аудита;
- Docker Compose + Caddy HTTPS.

## Быстрый запуск на Windows 11 / Python 3.10+

```powershell
py -3.10 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt -r requirements-dev.txt
Copy-Item .env.example .env
python -m scripts.run_demo
```

Открыть:

- приложение: <http://127.0.0.1:8000>;
- Mock ML Swagger: <http://127.0.0.1:8101/docs>;
- Mock ТОиР Swagger: <http://127.0.0.1:8102/docs>.

Остановка — `Ctrl+C`. Состояние приложения находится в игнорируемом `var/app.db`. Mock ТОиР после перезапуска начинает нумерацию заново; локальный реестр допускает такие повторы номеров между запусками, но не дублирует отправку одного черновика. Для полностью чистого демо удалите `var/app.db` после остановки сервисов.

### Демо-сценарий на официальных данных

В `.env` установить `DATA_DIR=data/official` и построить настоящий индекс, как описано ниже.

1. Выбрать `M333YK47`, проверку `S-0005`: аномалия F08, confidence 0,73.
2. Нажать «Получить результат диагностики»: вердикт и источники.
3. Нажать «Проект заявки», проверить операции и ссылки.
4. До подтверждения отправка возвращает 409; после — отображается `TKT-xxxx`.
5. `P456AT178`, `S-0003`: сбой записи, диагноз и заявка запрещены.
6. `P854BT78`, `S-0021`: warning/confidence 0,66, требуется новая запись.
7. `M739BA198`, `S-0103`: warning/confidence 0,48, только перезамер.
8. Вкладка «Главный механик» — сводка по 50 ТС.

Старые идентификаторы `А002АА777` относятся только к собственному synthetic demo в `data/demo`.

## Включение реальной LLM

В `.env`:

```env
AGENT_MODE=llm
LLM_BASE_URL=https://api.openai.com/v1
LLM_API_KEY=...
LLM_MODEL=gpt-4.1-mini
```

В режиме `llm` инструменты выбирает модель. Поверх неё всё равно действуют серверные Decision Policy, engine/citation/number checks и подтверждение заявки. В режиме `local` используется только детерминированный демонстрационный planner — его нельзя выдавать за LLM-агента на защите.

## Подключение настоящей KB

1. Положить шесть PDF в приватный `private_kb/`. Они исключены из Git и Docker build context. Текущий `kb_manifest.json` описывает фактические имена файлов заказчика; `kb_manifest.example.json` остаётся шаблоном.
2. Для OCR предпочтителен системный Tesseract с языками `rus` и `eng`. Альтернатива без системной установки: `python -m pip install -r requirements-ocr.txt`; модели EasyOCR размещаются в игнорируемом `var/models/easyocr` и проверяются по MD5.
3. Установить `DATA_DIR=data/official` для парка организаторов (50 ТС/195 проверок).
4. Выполнить:

```bash
python -m scripts.build_index --manifest kb_manifest.json --kb-path private_kb --output var/index
python -m scripts.dedupe_index
python -m scripts.add_verified_procedures
python -m scripts.validate_kb
python -m scripts.rag_eval
```

5. В `.env`:

```env
INDEX_PATH=var/index
ALLOW_DEMO_KB=false
```

6. Перезапустить приложение и проверить `/readyz`: `demo_kb=false`.

Опциональный dense index:

```bash
python -m pip install -r requirements-ml.txt
python -m scripts.build_embeddings --index var/index
```

Reranker включается через `RERANKER_MODEL`. Без optional ML-зависимостей BM25 остаётся рабочим fallback, что явно не следует выдавать за включённый neural reranker.

### Проверка OCR и рисунков

OCR-чанки получают `needs_visual_verification=true`. Критичные числа, таблицы и порядок затяжки необходимо сверить человеком с PDF. Порядок по рисунку можно добавлять в приватный индекс только как вручную проверенный `source_kind=verified_procedure`. Непроверенный OCR нельзя считать ремонтным нормативом.

## Тесты

```powershell
python -m pytest
python scripts/check_no_private_files.py
```

При запущенном демо:

```powershell
python scripts/smoke_test.py
python -m scripts.validate_fleet
```

Smoke проверяет С1, запрет отправки без подтверждения, идемпотентность, С3 и 50 ТС. `validate_fleet.py` валидирует каждую проверку всех 50 ТС через ML API.

## Docker и HTTPS

Локально без домена:

```bash
cp .env.example .env
# В .env для контейнерной сети:
# ML_API_BASE_URL=http://mock-ml:8101
# TOIR_API_BASE_URL=http://mock-toir:8102
# DOMAIN=:80
mkdir -p private_kb var/index var/state
docker compose up --build
```

На сервере:

1. Направить A-запись домена на VM.
2. Открыть только 80/443, установить Docker и Compose plugin.
3. Скопировать репозиторий в `/opt/digital-mechanic`.
4. В `.env` установить `DOMAIN=mechanic.example.ru`, `PUBLIC_BASE_URL=https://mechanic.example.ru`, `AGENT_MODE=llm`, ключи и внешние либо mock URL.
5. Для mock в Docker использовать `http://mock-ml:8101` и `http://mock-toir:8102`, не `127.0.0.1`.
6. Передать PDF в `private_kb` по защищённому каналу, построить `var/index`, установить `ALLOW_DEMO_KB=false`.
7. `docker compose up -d --build`.
8. Проверить `https://DOMAIN/healthz`, `/readyz` и smoke-сценарии.

Caddy автоматически получает сертификат при доступном домене и открытых 80/443. Порты приложения и mocks наружу не публикуются.

Для neural retrieval пересборка: `INSTALL_ML=true docker compose build app`. Это существенно увеличивает образ и время первого запуска.

## Переключение на прод API

Только переменные `.env`:

```env
ML_API_BASE_URL=https://ml.neurodvs.example
TOIR_API_BASE_URL=https://toir.neurodvs.example
```

Пути `/diagnose` и `/tickets` и поля контрактов в коде не меняются.

## Структура

- `app/agent` — LLM loop, prompts, offline planner;
- `app/tools` — JSON tool schemas и ToolManager;
- `app/policy` — состояния и приоритет;
- `app/rag` — engine mapping, retrieval, PDF/OCR builder;
- `app/integrations` — строгие HTTP clients;
- `app/static` — мобильный UI;
- `mocks` — отдельные ML/ТОиР API;
- `scripts` — запуск, индексация, smoke/fleet/security checks;
- `docs` — архитектура, деплой, демо и продуктовое описание.

## Документы

- [Архитектура](docs/ARCHITECTURE.md)
- [Качество настоящей KB и OCR](docs/RAG_QUALITY.md)
- [Полный гайд по деплою](docs/DEPLOYMENT.md)
- [Запрос сервера преподавателю](docs/SERVER_REQUEST.md)
- [Демо и видео](docs/DEMO.md)
- [Стоимость и развитие](docs/PRODUCT.md)
- [Third-party и лицензии](LICENSES_AND_THIRD_PARTY.md)

## Текущие ограничения

- Реальные PDF не поставляются, поэтому качество RAG по скрытым вопросам можно проверить только после загрузки KB заказчика.
- Dense retrieval/reranker — опциональные зависимости; базовый offline demo использует BM25.
- Mock ТОиР не отдаёт список заявок; «в ремонте» выводится только из локально созданных заявок.
- Web Speech зависит от браузера; для продакшена и приватной обработки речи потребуется отдельный speech-to-text контур.
- Нет реальной 1С, обучения ML, прогнозов, каталогов запчастей и мобильного приложения.
