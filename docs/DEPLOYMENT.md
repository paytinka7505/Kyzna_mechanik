# Деплой «Цифрового механика» на сервер

## 1. Рекомендуемая production-схема

```text
Пользователь → HTTPS → Caddy → FastAPI/UI
                              ├─ Mock ML :8101 (только Docker network)
                              ├─ Mock ТОиР :8102 (только Docker network)
                              ├─ SQLite /private/state
                              └─ RAG BM25 /private/index
```

Технологии:

- Ubuntu 24.04 LTS (подойдёт 22.04);
- Docker Engine 24+ и Docker Compose plugin;
- Caddy для HTTPS и автоматического Let's Encrypt;
- Python 3.11 в контейнере, FastAPI, vanilla JS;
- SQLite для прототипа и одного пользователя;
- локальный BM25 — внешних vector DB, GPU, Kubernetes и PostgreSQL не требуется;
- LLM через OpenAI-compatible HTTPS API;
- PDF и производный RAG-индекс только в приватных bind mounts, не в Git и не в Docker image.

Ресурсы: 4 vCPU, 8 GB RAM, 60 GB SSD достаточно для runtime. Закладывайте 100 GB, если на сервере будут скачиваться OCR/embedding-модели. Для текущего BM25 runtime GPU не нужен.

## 2. Что запросить у администратора/преподавателя

- VM с Ubuntu и указанными ресурсами;
- SSH user с sudo;
- открытые 80/443; SSH 22 только с разрешённых IP, если возможно;
- исходящий HTTPS;
- домен с возможностью создать A-запись;
- разрешение установить Docker.

Порты 8000, 8101, 8102 наружу не открывать.

## 3. Подготовка локально перед деплоем

1. Все изменения кода должны быть в GitHub `main`.
2. Проверить:

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m scripts.rag_eval
.\.venv\Scripts\python.exe scripts/check_no_private_files.py
```

3. Убедиться, что `var/index/chunks.jsonl` существует и `/readyz` показывает `demo_kb=false`.
4. Создать приватный архив индекса:

```powershell
tar -czf rag-index.tar.gz -C var index
```

Архив нельзя загружать в GitHub или публичное файловое хранилище.

## 4. Первичная настройка сервера

Примеры используют `ubuntu@203.0.113.10` и `mechanic.example.ru`; замените их на свои значения.

```bash
ssh ubuntu@203.0.113.10
sudo apt update && sudo apt upgrade -y
sudo apt install -y ca-certificates curl git ufw
```

Установка Docker при отсутствии:

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker ubuntu
sudo systemctl enable --now docker
sudo docker run --rm hello-world
```

Выйдите и снова подключитесь по SSH после добавления пользователя в группу docker.

Firewall:

```bash
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw --force enable
```

DNS: создайте A-запись `mechanic.example.ru → 203.0.113.10` и дождитесь проверки:

```bash
dig +short mechanic.example.ru
```

## 5. Загрузка кода

```bash
sudo mkdir -p /opt/digital-mechanic
sudo chown -R ubuntu:ubuntu /opt/digital-mechanic
cd /opt/digital-mechanic
git clone https://github.com/paytinka7505/Kyzna_mechanik.git .
mkdir -p data private_kb var/index var/state
cp .env.example .env
chmod 600 .env
```

## 6. Материалы задачи, PDF и индекс

Материалы задачи не входят в публичный репозиторий. На стенде укажите ссылку в `.env` и загрузите их:

```bash
export MATERIALS_URL="..."
python3 -m scripts.fetch_materials
ls data/official/vehicles.json
```

Ссылка хранится только в `.env`, не в коде и не в README.

### Вариант A — рекомендуемый: передать готовый индекс

С локального Windows:

```powershell
scp rag-index.tar.gz ubuntu@203.0.113.10:/tmp/
scp -r private_kb ubuntu@203.0.113.10:/opt/digital-mechanic/
```

На сервере:

```bash
cd /opt/digital-mechanic
tar -xzf /tmp/rag-index.tar.gz -C var
chmod -R go-rwx private_kb var/index var/state
ls var/index/chunks.jsonl
```

OCR на сервере в этом варианте не нужен.

### Вариант B — перестроить индекс на сервере

Передайте `private_kb` и локальный `kb_manifest.local.json` через SCP, затем:

```bash
cd /opt/digital-mechanic
sudo apt install -y tesseract-ocr tesseract-ocr-rus tesseract-ocr-eng python3-venv
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m scripts.build_index --manifest kb_manifest.local.json --kb-path private_kb --output var/index
.venv/bin/python -m scripts.dedupe_index
.venv/bin/python -m scripts.add_verified_procedures
.venv/bin/python -m scripts.validate_kb
.venv/bin/python -m scripts.rag_eval
```

EasyOCR требуется только если Tesseract недоступен. Он не нужен для обычного runtime.

## 7. Production `.env`

Откройте `nano /opt/digital-mechanic/.env` и задайте:

```env
APP_ENV=production
PUBLIC_BASE_URL=https://mechanic.example.ru
DOMAIN=mechanic.example.ru

# Для hackathon mocks внутри Docker network:
ML_API_BASE_URL=http://mock-ml:8101
TOIR_API_BASE_URL=http://mock-toir:8102

AGENT_MODE=llm
LLM_BASE_URL=https://api.openai.com/v1
LLM_API_KEY=секретный_ключ
LLM_MODEL=gpt-4.1-mini
LLM_TIMEOUT_SECONDS=30

MATERIALS_URL=ссылка_на_материалы_задачи
DATA_DIR=data/official
KB_PATH=./private_kb
INDEX_PATH=./var/index
DATABASE_PATH=/private/state/app.db
ALLOW_DEMO_KB=false

CONFIDENCE_CONFIDENT_MIN=0.70
CONFIDENCE_HYPOTHESIS_MIN=0.50
TICKET_CONFIDENCE_MIN=0.50
RAG_TOP_K=4
RAG_MIN_SCORE=0.12
RAG_MIN_COVERAGE=0.34
PUBLIC_QUOTE_MAX_CHARS=300
INSTALL_ML=false
```

Не используйте `127.0.0.1` для Docker-to-Docker соединений. Для прод API НейроДВС замените только `ML_API_BASE_URL` и `TOIR_API_BASE_URL` на внешние HTTPS URL.

```bash
chmod 600 .env
```

## 8. Запуск

```bash
cd /opt/digital-mechanic
docker compose up -d --build
docker compose ps
docker compose logs --tail=100 app
```

Проверки:

```bash
curl -fsS https://mechanic.example.ru/healthz
curl -fsS https://mechanic.example.ru/readyz
```

Ожидаемо: 50 ТС, 1822 чанка или актуальное число после перестройки, `demo_kb=false`, `agent_mode=llm`.

Smoke с рабочей машины:

```powershell
.\.venv\Scripts\python.exe scripts\smoke_test.py https://mechanic.example.ru
```

Затем вручную проверить С1–С4, заявку только после подтверждения и мобильный UI.

## 9. Обновление

Сначала тесты локально, затем на сервере:

```bash
cd /opt/digital-mechanic
git pull --ff-only
docker compose up -d --build
docker compose ps
curl -fsS https://mechanic.example.ru/readyz
```

При обновлении только индекса используйте атомарную замену:

```bash
tar -xzf /tmp/rag-index-new.tar.gz -C /opt/digital-mechanic/var-new
rsync -a --delete /opt/digital-mechanic/var-new/index/ /opt/digital-mechanic/var/index/
docker compose restart app
```

## 10. Логи, backup и наблюдение

```bash
docker compose logs --since=1h app mock-ml mock-toir caddy
tar -czf /opt/backups/state-$(date +%F-%H%M).tar.gz -C /opt/digital-mechanic var/state
```

- Настройте внешний uptime-check `GET /healthz` каждую минуту.
- Не публикуйте audit/SQLite наружу.
- Не добавляйте endpoint отдачи PDF/полных страниц.
- Держите VM включённой весь период проверки; `restart: unless-stopped` уже задан в Compose.

## 11. Частые ошибки

| Проблема | Причина/действие |
|---|---|
| Caddy не выдаёт HTTPS | Домен не указывает на IP или закрыты 80/443 |
| `ML_UNAVAILABLE` | В `.env` остался `127.0.0.1`; в Docker нужен `http://mock-ml:8101` |
| `INDEX_NOT_READY` | Нет `var/index/chunks.jsonl` или `ALLOW_DEMO_KB=false` при пустом индексе |
| `demo_kb=true` | Загружен demo index; замените его приватным и перезапустите app |
| Нет прав на private_kb/state | `sudo chown -R ubuntu:ubuntu /opt/digital-mechanic` |
| LLM timeout | Проверьте исходящий HTTPS, ключ, модель и лимиты; обязательный UI должен показать ошибку без падения |
| Повторные ticket_id после restart mock | Это особенность mock; уникальность отправки обеспечивается нашим `draft_id` |

## 12. Финальный checklist

- [ ] Репозиторий **публичный** до объявления результатов; `main` содержит актуальный код.
- [ ] `.env`, PDF, mock-данные, index, SQLite отсутствуют в Git и Docker image.
- [ ] Материалы задачи загружаются по `MATERIALS_URL`, ссылка не в коде.
- [ ] HTTPS/туннель работает с телефона вне вашей сети.
- [ ] `demo_kb=false`, `agent_mode=llm`, ключ LLM с лимитом расходов.
- [ ] С1–С3 проходят без падений; warning и mismatch проверены.
- [ ] Нормативы соответствуют двигателю, осмотр не превращается в заявку, OCR-страницы без review не попадают в заявки.
- [ ] Стенд доступен весь обязательный период (до 15.12).
- [ ] Последний коммит до 12:00 МСК 28.11; после — только поддержка стенда.
