def _obj(properties, required=None):
    return {
        "type": "object", "properties": properties,
        "required": required or [], "additionalProperties": False,
    }


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_vehicle_info",
            "description": "Получить карточку ТС, двигатель, разрешённые руководства и проверки.",
            "parameters": _obj({"vehicle_id": {"type": "string"}}, ["vehicle_id"]),
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_diagnosis",
            "description": "Получить вердикт ML по ТС и проверке. Не заменяет ручной осмотр.",
            "parameters": _obj({
                "vehicle_id": {"type": "string"}, "session_id": {"type": "string"},
                "force_refresh": {"type": "boolean", "default": False},
            }, ["vehicle_id", "session_id"]),
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_manual",
            "description": "Найти подтверждённые фрагменты только по двигателю выбранного ТС.",
            "parameters": _obj({
                "engine": {"type": "string"}, "query": {"type": "string", "minLength": 2},
                "top_k": {"type": "integer", "minimum": 1, "maximum": 5, "default": 4},
            }, ["engine", "query"]),
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_vehicle_history",
            "description": "Получить прошлые проверки и локальные номера заявок по vehicle_id.",
            "parameters": _obj({
                "vehicle_id": {"type": "string"},
                "include_diagnoses": {"type": "boolean", "default": True},
            }, ["vehicle_id"]),
        },
    },
    {
        "type": "function",
        "function": {
            "name": "record_inspection",
            "description": "Сохранить фактический результат сверки меток F08 до создания заявки. match — совпали, mismatch — не совпали.",
            "parameters": _obj({
                "vehicle_id": {"type": "string"}, "session_id": {"type": "string"},
                "hypothesis": {
                    "type": "string", "enum": ["F08_EARLY_INJECTION_TIMING"],
                    "default": "F08_EARLY_INJECTION_TIMING",
                },
                "result": {"type": "string", "enum": ["match", "mismatch"]},
                "note": {"type": "string", "default": ""},
            }, ["vehicle_id", "session_id", "result"]),
        },
    },
    {
        "type": "function",
        "function": {
            "name": "draft_ticket",
            "description": "Сформировать, но НЕ отправить проект заявки только на ремонт или обслуживание с проверенными ссылками. Осмотр и проверка заявкой не являются.",
            "parameters": _obj({
                "vehicle_id": {"type": "string"}, "session_id": {"type": "string"},
                "conclusion": {"type": "string", "minLength": 1},
                "operations": {"type": "array", "minItems": 1, "items": {"type": "string"}},
                "spare_parts": {"type": "array", "items": {"type": "string"}},
                "references": {
                    "type": "array", "minItems": 1,
                    "items": _obj({
                        "chunk_id": {"type": "string"}, "manual": {"type": "string"},
                        "pdf_page": {"type": "integer", "minimum": 1},
                    }, ["chunk_id", "manual", "pdf_page"]),
                },
            }, ["vehicle_id", "session_id", "conclusion", "operations", "spare_parts", "references"]),
        },
    },
    {
        "type": "function",
        "function": {
            "name": "submit_ticket",
            "description": "Отправить только ранее подтверждённый механиком черновик.",
            "parameters": _obj({"draft_id": {"type": "string"}}, ["draft_id"]),
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fleet_summary",
            "description": "Сводка по парку: норма, внимание, карантин и ТС с заявками.",
            "parameters": _obj({"refresh": {"type": "boolean", "default": False}}),
        },
    },
]
