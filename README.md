# Цифровой механик

Веб-прототип помощника механика: получает готовый вердикт акустической ML-диагностики, объясняет его, ищет действия в руководстве именно для выбранного двигателя и формирует заявку в ТОиР только после подтверждения механика.

> **Важно:** в публичном репозитории нет PDF заказчика, mock-данных и производных RAG-индексов. Для локальной разработки синтетические данные генерируются скриптом; на стенде материалы задачи загружаются по `MATERIALS_URL`. Синтетические значения нельзя применять к реальным двигателям. Для защиты проекта нужен приватный индекс из PDF и `ALLOW_DEMO_KB=false`.

## Что реализовано

- адаптивный мобильный веб-чат, выбор ТС и проверки;
- отдельные tools: vehicle info, diagnosis, RAG, history, draft, submit, fleet;
- OpenAI-compatible LLM tool-calling loop (`AGENT_MODE=llm`);
- детерминированный офлайн-планировщик для разработки (`AGENT_MODE=local`), явно обозначенный в UI;
- разные исходы `normal/anomaly/check_failed`, hard gate для `bad`; warning-заявка только после явного подтверждения механика;
- блокировка `MODEL_DATA_MISMATCH`, если тип неисправности не подходит двигателю (например, F08 на бензиновом ЗМЗ);
- сохранение результата сверки меток F08 до черновика: при совпадении регулировка блокируется, причина остаётся открытой;
- заявка в ТОиР только на ремонт/обслуживание; осмотр и проверка остаются рекомендацией;
- engine-isolated BM25 retrieval, опциональные E5 embeddings и CrossEncoder reranker;
- проверка `chunk_id`, документа, PDF-страницы, процедурной страницы и чисел с единицами в операциях;
- двухшаговая заявка, изменение приоритета механиком, локальные `ticket_id`, защита от повторной отправки;
- история 3–5 проверок, SVG-график без прогнозов;
- сводка по 50 ТС: норма/внимание/карантин/в ремонте;
- чек-лист операций и серверный голосовой ввод через OpenAI-compatible Polza.ai STT с текстовым fallback;
- отдельные Mock ML и Mock ТОиР по указанным HTTP-контрактам;
- SQLite-память диагностик, черновиков, заявок, чек-листа и аудита;
- Docker Compose + Caddy HTTPS.

## Быстрый запуск на Windows 11 / Python 3.10+

```powershell
py -3.10 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt -r requirements-dev.txt
Copy-Item .env.example .env
python -m scripts.bootstrap_demo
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
3. Зафиксировать фактический результат осмотра кнопкой «Метки не совпали» либо «Метки совпали». Во втором случае регулировка не назначается.
4. Для ветви «не совпали» нажать «Проект заявки на ремонт», проверить осмотр, операции, запчасти и ссылки.
5. До подтверждения отправка возвращает 409; после — отображается `TKT-xxxx`.
6. `P456AT178`, `S-0003`: сбой записи, диагноз и заявка запрещены.
7. `O658MX98`, `S-0063`: warning/confidence 0,53; заявка доступна только после отметки о предупреждении.
8. `M739BA198`, `S-0103`: warning/confidence 0,48, только перезамер.
9. `Y652CK98`, `S-0132`: F08 на бензиновом ЗМЗ-5234.10 — ошибка модели, диагноз и заявка запрещены.
10. Вкладка «Главный механик» — сводка по 50 ТС.

Старые идентификаторы `А002АА777` относятся только к собственному synthetic demo в `data/demo`, который генерируется локально и не входит в Git.

## Публичный репозиторий и материалы

- Репозиторий должен оставаться публичным до объявления результатов конкурса (не позднее 15.12).
- PDF руководств, карточки машин, ответы диагностической системы и производные индексы в Git не коммитятся.
- Для локальной разработки: `python -m scripts.bootstrap_demo`.
- Для стенда: `MATERIALS_URL` в `.env` и `python -m scripts.fetch_materials`.
- Ключи и токены — только в `.env`; на ключ LLM ставится лимит расходов.
- Историю коммитов не переписывать: материалы удаляются следующим коммитом.

## Включение реальной LLM

В `.env`:

```env
AGENT_MODE=llm
LLM_BASE_URL=https://api.openai.com/v1
LLM_API_KEY=...
LLM_MODEL=gpt-4.1-mini
```

Подойдёт любой OpenAI-compatible endpoint, включая внешний прокси к Gemini: заказчик подтвердил, что модель за рубежом допустима. Ключ хранится только в `.env`, на ключ ставится лимит расходов.

В режиме `llm` инструменты выбирает модель. Поверх неё всё равно действуют серверные Decision Policy, engine/citation/number checks и подтверждение заявки. В режиме `local` используется только детерминированный демонстрационный planner — его нельзя выдавать за LLM-агента на защите.

### Голосовой ввод и язык

Интерфейс поддерживает русский, английский и хинди; выбранный язык передаётся LLM как обязательный язык ответа. Для голосового ввода браузер записывает звук через `MediaRecorder`, а сервер отправляет его на OpenAI-compatible `POST /audio/transcriptions` того же Polza.ai-агрегатора. Используются те же `LLM_BASE_URL` и `LLM_API_KEY`, отдельный ключ в браузер не попадает. После получения названия модели задайте:

```env
STT_MODEL=название_модели_polza
STT_TIMEOUT_SECONDS=60
```

Аудио ограничено 15 МиБ и 60 секундами записи. Без `STT_MODEL` текстовый ввод продолжает работать, а кнопка микрофона объясняет необходимую настройку.

## Подключение настоящей KB

1. Положить шесть PDF в приватный `private_kb/`. Они исключены из Git и Docker build context. Фактический манифест храните локально как `kb_manifest.local.json` (он в `.gitignore`); `kb_manifest.example.json` остаётся публичным шаблоном. На стенде материалы можно загрузить командой `python -m scripts.fetch_materials` по `MATERIALS_URL`.
2. Для OCR предпочтителен системный Tesseract с языками `rus` и `eng`. Альтернатива без системной установки: `python -m pip install -r requirements-ocr.txt`; модели EasyOCR размещаются в игнорируемом `var/models/easyocr` и проверяются по MD5.
3. Установить `DATA_DIR=data/official` для парка организаторов (50 ТС/195 проверок).
4. Выполнить:

```bash
python -m scripts.build_index --manifest kb_manifest.local.json --kb-path private_kb --output var/index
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
mkdir -p data private_kb var/index var/state
python -m scripts.bootstrap_demo   # или fetch_materials для официальных данных
docker compose up --build
```

`data/`, `private_kb/` и `var/index/` монтируются в контейнеры и не входят в образ или репозиторий.

На сервере:

1. Направить A-запись домена на VM.
2. Открыть только 80/443, установить Docker и Compose plugin.
3. Скопировать репозиторий в `/opt/digital-mechanic`.
4. В `.env` установить `DOMAIN=mechanic.example.ru`, `PUBLIC_BASE_URL=https://mechanic.example.ru`, `AGENT_MODE=llm`, ключи и внешние либо mock URL.
5. Для mock в Docker использовать `http://mock-ml:8101` и `http://mock-toir:8102`, не `127.0.0.1`.
6. Загрузить материалы задачи по `MATERIALS_URL` (`python -m scripts.fetch_materials`), передать PDF/индекс в `private_kb` и `var/index` по защищённому каналу, установить `ALLOW_DEMO_KB=false`.
7. `docker compose up -d --build`.
8. Проверить `https://DOMAIN/healthz`, `/readyz` и smoke-сценарии.
9. Не останавливать стенд до 15.12; код после 12:00 МСК 28.11 не учитывается.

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
- `app/policy` — состояния, warning-подтверждение, mismatch и приоритет;
- `app/tickets.py` — разделение ремонта и осмотра;
- `app/rag` — engine mapping, retrieval, PDF/OCR builder;
- `app/integrations` — строгие HTTP clients;
- `app/static` — мобильный UI;
- `mocks` — отдельные ML/ТОиР API;
- `scripts` — запуск, bootstrap/fetch материалов, индексация, smoke/fleet/security checks;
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
- Осмотр и ремонт разделены: если в руководстве только процедура осмотра, заявка в ТОиР не создаётся.
- Голосовой ввод зависит от поддержки `MediaRecorder`, разрешения микрофона и доступности настроенной STT-модели Polza.ai; текстовый ввод всегда доступен как fallback.
- Память диалога между сменами и эскалация администратору пока не реализованы; это следующий шаг после базового сценария.
- Нет реальной 1С, обучения ML, прогнозов, каталогов запчастей и мобильного приложения.
