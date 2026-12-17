from __future__ import annotations

import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import settings
from .deps import request_started_at
from .errors import AppError
from .routers import auth, cohorts, clinical, evidence, full_data, nlq, operations, patients

logger = logging.getLogger("medtrace")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description="MIMIC-IV 患者诊疗轨迹、受控队列、证据复核与自然语言分析 API。仅供研究与演示。",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)
app.add_middleware(
    CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Purpose", "X-Request-ID", "Idempotency-Key"],
    expose_headers=["X-Request-ID"],
)


@app.middleware("http")
async def request_context(request: Request, call_next):
    incoming = request.headers.get("X-Request-ID", "")
    request_id = incoming if 8 <= len(incoming) <= 128 else f"req_{uuid.uuid4().hex[:20]}"
    request.state.request_id = request_id
    started = time.perf_counter()
    latency_token = request_started_at.set(started)
    try:
        response = await call_next(request)
    except Exception:
        logger.exception("unhandled error request_id=%s path=%s", request_id, request.url.path)
        return JSONResponse(status_code=500, content={"error": {
            "code": "INTERNAL_ERROR", "message": "服务暂时繁忙，请稍后重试", "request_id": request_id,
        }})
    finally:
        request_started_at.reset(latency_token)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    elapsed = int((time.perf_counter() - started) * 1000)
    response.headers["X-Response-Time-Ms"] = str(elapsed)
    if request.url.path.startswith("/api/"):
        logger.info("%s %s %s %sms", request.method, request.url.path, response.status_code, elapsed)
    return response


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError):
    return JSONResponse(status_code=exc.status_code, content={"error": {
        "code": exc.code, "message": exc.message, "request_id": getattr(request.state, "request_id", "system"),
        "details": exc.details,
    }})


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    fields = []
    for error in exc.errors():
        fields.append({"field": ".".join(str(part) for part in error.get("loc", [])),
                       "message": error.get("msg"), "type": error.get("type")})
    return JSONResponse(status_code=422, content={"error": {
        "code": "VALIDATION_ERROR", "message": "请求参数校验失败",
        "request_id": getattr(request.state, "request_id", "system"), "details": fields,
    }})


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(request: Request, exc: StarletteHTTPException):
    code = "NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR"
    return JSONResponse(status_code=exc.status_code, content={"error": {
        "code": code, "message": str(exc.detail), "request_id": getattr(request.state, "request_id", "system"),
    }})


for module in [auth, patients, clinical, evidence, cohorts, nlq, operations, full_data]:
    app.include_router(module.router, prefix=settings.api_prefix)
app.include_router(clinical.claims_router, prefix=settings.api_prefix)


@app.get("/")
def root():
    return {"name": settings.app_name, "docs": "/api/docs", "health": f"{settings.api_prefix}/health"}
