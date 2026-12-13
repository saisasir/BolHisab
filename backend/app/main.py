"""BolHisab FastAPI application factory and router registration."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.config import validate_runtime_security
from app.core.security import install_security
from app.i18n import resolve_locale, translate
from app.routers import (
    auth,
    catalogue,
    compat,
    customers,
    health,
    households,
    insights,
    inventory,
    ledger,
    sales,
    stores,
    voice,
)

logger = logging.getLogger("bolhisab")

GENERIC_SERVER_ERROR = "Something went wrong on the server. Please try again."


def create_app() -> FastAPI:
    validate_runtime_security()
    application = FastAPI(title="BolHisab API", version="1.1.0")
    install_security(application)

    @application.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        _ = request
        messages: list[str] = []
        for err in exc.errors():
            message = str(err.get("msg", "Invalid value")).removeprefix("Value error, ")
            field_parts = [
                str(p) for p in err.get("loc", ()) if p not in ("body", "query", "path")
            ]
            messages.append(f"{field_parts[-1]}: {message}" if field_parts else message)
        detail = "; ".join(dict.fromkeys(messages)) or "The request is not valid."
        return JSONResponse(status_code=422, content={"detail": detail})

    @application.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        locale = resolve_locale(request.headers.get("accept-language"))
        return JSONResponse(
            status_code=500,
            content={"detail": translate(locale, "error_server")},
        )

    application.include_router(health.router)
    application.include_router(auth.router)
    application.include_router(stores.router)
    application.include_router(customers.router)
    application.include_router(households.router)
    application.include_router(insights.router)
    application.include_router(catalogue.router)
    application.include_router(inventory.router)
    application.include_router(sales.router)
    application.include_router(ledger.router)
    application.include_router(voice.router)
    application.include_router(compat.router)
    return application


app = create_app()
