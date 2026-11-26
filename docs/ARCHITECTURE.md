# Архитектура

```mermaid
flowchart LR
  UI[Mobile web UI] --> API[FastAPI]
  API --> AG[Agent orchestrator]
  AG <--> LLM[OpenAI-compatible LLM]
  AG --> TM[ToolManager]
  TM --> ML[Mock/Prod ML]
  TM --> TOIR[Mock/Prod TOIR]
  TM --> RAG[Engine-isolated RAG]
  TM --> DB[(SQLite)]
  RAG --> IDX[(Private index)]
  PDF[(Private PDFs)] --> BUILD[PyMuPDF + OCR builder] --> IDX
  CADDY[Caddy HTTPS] --> API
```

## Правила безопасности

1. LLM выбирает tools только в `AGENT_MODE=llm`.
2. `run_diagnosis` проверяет vehicle/session и полный ML contract.
3. `decide()` — единственный источник допуска к описанию дефекта и заявке.
4. `search_manual` сравнивает engine с серверной карточкой ТС; retrieval начинается с engine-group filter.
5. `draft_ticket` принимает только chunk_id, ранее возвращённые в conversation; manual/page сверяются с индексом.
6. `submit_ticket` повторно проверяет gate и состояние CONFIRMED. LLM не может подтвердить заявку через текст.
7. Повторный submit возвращает сохранённый ticket_id. После неопределённого timeout автоматического повтора нет.
8. PDF, производные индексы и `.env` не входят в Git/Docker context.

## Состояния черновика

```text
AWAITING_CONFIRMATION → CONFIRMED → SUBMITTED
          │                  │
          └──── expired ─────┘
```

## Хранение

- `diagnoses`: кэш по `(vehicle_id, session_id)`;
- `drafts`: состав, состояние, срок подтверждения;
- `tickets`: собственный реестр ticket_id;
- `audit`: вызовы tools, ответы, источники;
- `repair_steps`: отметки «сделал».

Для масштабирования SQLite заменяется PostgreSQL, локальный evidence store — Redis, stateless app дублируется за load balancer. В прототипе это не требуется.
