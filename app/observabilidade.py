"""Erros no formato RFC 9457 (Problem Details) e log estruturado em JSON com correlation id."""

import json
import logging
import sys
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

PROBLEM = "application/problem+json"
TITULOS = {
    400: "Requisição inválida",
    404: "Não encontrado",
    409: "Conflito",
    422: "Dados inválidos",
    500: "Erro interno",
}


class _JsonFormatter(logging.Formatter):
    def format(self, rec: logging.LogRecord) -> str:
        corpo = {
            "severity": rec.levelname,
            "message": rec.getMessage(),
            "logger": rec.name,
            "time": self.formatTime(rec, "%Y-%m-%dT%H:%M:%S%z"),
        }
        corpo.update(getattr(rec, "campos", {}))
        if rec.exc_info:
            corpo["exception"] = self.formatException(rec.exc_info)
        return json.dumps(corpo, ensure_ascii=False, default=str)


def _logger() -> logging.Logger:
    log = logging.getLogger("cadastro")
    if not log.handlers:
        h = logging.StreamHandler(sys.stdout)
        h.setFormatter(_JsonFormatter())
        log.addHandler(h)
        log.setLevel(logging.INFO)
        log.propagate = False
    return log


def _problema(request: Request, status: int, detail: str, **extra) -> JSONResponse:
    corpo = {
        "type": "about:blank",
        "title": TITULOS.get(status, "Erro"),
        "status": status,
        "detail": detail,
        "instance": request.url.path,
        **extra,
    }
    cid = getattr(request.state, "correlation_id", None)
    if cid:
        corpo["correlation_id"] = cid
    return JSONResponse(corpo, status_code=status, media_type=PROBLEM)


def instalar_observabilidade(app: FastAPI) -> None:
    log = _logger()

    @app.middleware("http")
    async def _correlacao(request: Request, call_next):
        cid = request.headers.get("X-Correlation-ID") or uuid.uuid4().hex
        request.state.correlation_id = cid
        inicio = time.perf_counter()
        resposta = await call_next(request)
        resposta.headers["X-Correlation-ID"] = cid
        if request.url.path != "/health":
            log.info(
                "requisicao",
                extra={
                    "campos": {
                        "correlation_id": cid,
                        "method": request.method,
                        "path": request.url.path,
                        "status": resposta.status_code,
                        "duration_ms": round((time.perf_counter() - inicio) * 1000, 1),
                    }
                },
            )
        return resposta

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        return _problema(request, exc.status_code, str(exc.detail))

    @app.exception_handler(RequestValidationError)
    async def _validacao(request: Request, exc: RequestValidationError):
        erros = [
            {"campo": ".".join(str(p) for p in e["loc"][1:]) or str(e["loc"][-1]), "mensagem": e["msg"]}
            for e in exc.errors()
        ]
        return _problema(request, 422, "; ".join(f"{e['campo']}: {e['mensagem']}" for e in erros), errors=erros)

    @app.exception_handler(Exception)
    async def _inesperado(request: Request, exc: Exception):
        log.error(
            "erro inesperado",
            exc_info=exc,
            extra={
                "campos": {"correlation_id": getattr(request.state, "correlation_id", None), "path": request.url.path}
            },
        )
        return _problema(request, 500, "Erro inesperado. Informe o correlation_id ao suporte.")
