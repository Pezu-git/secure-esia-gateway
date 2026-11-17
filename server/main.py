"""HTTP API защищённого хранилища."""

from fastapi import FastAPI
from pydantic import BaseModel

from server.auth import router as auth_router
from server.users import router as users_router
from server.audit import router as audit_router
from server.profiles import router as profiles_router
from server.service_clients import router as service_clients_router
from server.exchange import router as exchange_router
from server.storage_keys import router as storage_keys_router
from server.monitoring import router as monitoring_router

app = FastAPI(
    title="Secure ESIA Gateway",
    description="API защищённого хранилища и демонстрационного стенда.",
    version="0.1.0",
)
app.include_router(auth_router)
app.include_router(users_router)
app.include_router(audit_router)
app.include_router(profiles_router)
app.include_router(service_clients_router)
app.include_router(exchange_router)
app.include_router(storage_keys_router)
app.include_router(monitoring_router)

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