import httpx

from app.domain import DiagnoseRequest, MLDiagnosis, TicketPayload, ToolError


class MLClient:
    def __init__(self, base_url: str, timeout: float = 10.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def diagnose(self, vehicle_id: str, session_id: str) -> MLDiagnosis:
        request = DiagnoseRequest(vehicle_id=vehicle_id, session_id=session_id)
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    f"{self.base_url}/diagnose", json=request.model_dump()
                )
        except httpx.TimeoutException as exc:
            raise ToolError("ML_TIMEOUT", "Сервис диагностики не ответил вовремя", True) from exc
        except httpx.HTTPError as exc:
            raise ToolError("ML_UNAVAILABLE", "Сервис диагностики недоступен", True) from exc
        if response.status_code == 404:
            raise ToolError("ML_404", "Проверка не найдена сервисом диагностики")
        if response.status_code == 422:
            raise ToolError("ML_422", "Сервис диагностики отклонил параметры запроса")
        if response.status_code != 200:
            raise ToolError("ML_UPSTREAM_ERROR", f"Ошибка ML API: HTTP {response.status_code}", True)
        try:
            result = MLDiagnosis.model_validate(response.json())
        except (ValueError, TypeError) as exc:
            raise ToolError("ML_INVALID_RESPONSE", "ML API вернул некорректный контракт", True) from exc
        if result.vehicle_id != vehicle_id or result.session_id != session_id:
            raise ToolError("ML_INVALID_RESPONSE", "ML API вернул результат для другой проверки", True)
        return result


class ToirClient:
    def __init__(self, base_url: str, timeout: float = 10.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def create_ticket(self, payload: TicketPayload) -> dict:
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    f"{self.base_url}/tickets", json=payload.model_dump(mode="json")
                )
        except httpx.TimeoutException as exc:
            raise ToolError(
                "SUBMISSION_OUTCOME_UNKNOWN",
                "ТОиР не ответила вовремя. Автоматический повтор запрещён: проверьте заявку у оператора.",
                True,
            ) from exc
        except httpx.HTTPError as exc:
            raise ToolError("TOIR_UNAVAILABLE", "Сервис ТОиР недоступен", True) from exc
        if response.status_code == 404:
            raise ToolError("TOIR_404", "ТОиР не нашла ТС или проверку")
        if response.status_code == 422:
            raise ToolError("TOIR_422", f"ТОиР отклонила заявку: {response.text[:300]}")
        if response.status_code != 201:
            raise ToolError("TOIR_UPSTREAM_ERROR", f"Ошибка ТОиР: HTTP {response.status_code}", True)
        data = response.json()
        if not isinstance(data.get("ticket_id"), str) or data.get("status") != "created":
            raise ToolError("TOIR_INVALID_RESPONSE", "ТОиР вернула некорректный ответ", True)
        return data
