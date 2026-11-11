"""HTTP API защищённого хранилища."""

from fastapi import FastAPI
from pydantic import BaseModel


app = FastAPI(
    title="Secure ESIA Gateway",
    description="API защищённого хранилища и демонстрационного стенда.",
    version="0.1.0",
)


class HealthResponse(BaseModel):
    """Результат проверки доступности API."""

    status: str
    service: str


@app.get("/health", response_model=HealthResponse, tags=["Диагностика"])
def get_health() -> HealthResponse:
    """Подтверждает, что API запущен и принимает запросы."""
    return HealthResponse(
        status="ok",
        service="secure-esia-gateway",
    )