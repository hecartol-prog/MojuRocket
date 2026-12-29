from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import router
from app.api.admin_extended_routes import router as admin_ext_router
from app.api.admin_taxonomy_routes import router as admin_taxonomy_router
from app.api.supplier_portal_routes import router as supplier_portal_router
from app.api.supplier_opportunity_routes import router as supplier_opportunity_router
from app.api.billing_routes import router as billing_router
from app.api.factory_quotes import router as factory_quotes_router
from app.core.config import get_settings
from app.core.rate_limit import check_rate_limit
from app.core.deployment import version_payload
from app.core.errors import error_payload
from app.core.logging import configure_logging, logger
from app.services.uploads import MAX_UPLOAD_BYTES

configure_logging()
settings = get_settings()

# Starlette's default multipart part limit is 1 MiB. Product limit is 50 MB.
_MULTIPART_PART_LIMIT = MAX_UPLOAD_BYTES + (1024 * 1024)
try:
    from starlette.formparsers import MultiPartParser

    MultiPartParser.max_part_size = _MULTIPART_PART_LIMIT
except Exception:  # noqa: BLE001
    pass
try:
    from starlette.requests import Request as StarletteRequest

    _original_form = StarletteRequest.form

    async def _form_with_upload_limit(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        kwargs.setdefault("max_part_size", _MULTIPART_PART_LIMIT)
        return await _original_form(self, *args, **kwargs)

    StarletteRequest.form = _form_with_upload_limit  # type: ignore[method-assign]
except Exception:  # noqa: BLE001
    pass


@asynccontextmanager
async def lifespan(_app: FastAPI):
    missing = []
    if not settings.supabase_rest_url:
        missing.append("SUPABASE_URL")
    if not settings.supabase_service_role_key:
        missing.append("SUPABASE_SERVICE_ROLE_KEY")
    if missing:
        logger.warning(
            "Supabase is not fully configured (%s). /health still works; authenticated API routes will fail.",
            ", ".join(missing),
        )
    else:
        logger.info("Supabase configured for %s", settings.supabase_rest_url)
    if settings.openrouter_configured:
        logger.info(
            "OpenRouter configured provider=openrouter mock_allowed=%s env=%s",
            settings.allow_mock_ai,
            settings.app_env,
        )
    elif settings.allow_mock_ai:
        logger.warning("OPENROUTER_API_KEY is not configured; local mock adapter is enabled.")
    else:
        logger.error("OPENROUTER_API_KEY is not configured; production analysis will fail closed.")
    yield


app = FastAPI(title="MUJU ROCKET API", version="0.1.0", lifespan=lifespan)
# P2 FIX: Restrict CORS methods and headers instead of wildcard ["*"].
# With allow_credentials=True, wildcard origins/methods/headers are dangerous.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allow_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "apikey",
        "X-Request-ID",
        "x-muju-locale",
    ],
)


@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    """Apply rate limiting before processing the request."""
    check_rate_limit(request)
    response = await call_next(request)
    return response


app.include_router(router, prefix="/api/v1")
app.include_router(admin_ext_router, prefix="/api/v1")
app.include_router(admin_taxonomy_router, prefix="/api/v1")
app.include_router(supplier_portal_router, prefix="/api/v1")
app.include_router(supplier_opportunity_router, prefix="/api/v1")
app.include_router(billing_router, prefix="/api/v1")
app.include_router(factory_quotes_router, prefix="/api/v1")


@app.exception_handler(HTTPException)
async def http_exception_handler(_request: Request, exc: HTTPException):
    payload = error_payload(exc)
    return JSONResponse(status_code=exc.status_code, content=payload)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    locale = request.headers.get("x-muju-locale") or "en"
    from app.i18n.catalog import translate

    return JSONResponse(
        status_code=422,
        content={
            "error_code": "validation_error",
            "message": translate("errors.spec.invalid", locale),
            "details": {"errors": exc.errors()[:8]},
        },
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    from app.core.errors import error_payload as _error_payload
    from app.services.uploads import UploadValidationError, raise_if_multipart_too_large

    locale = request.headers.get("x-muju-locale") or "en"
    try:
        raise_if_multipart_too_large(exc, locale)
    except UploadValidationError as mapped:
        return JSONResponse(status_code=mapped.status_code, content=_error_payload(mapped))
    logger.exception("Unhandled exception on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={
            "error_code": "server_error",
            "message": "Request failed.",
            "details": {},
        },
    )


@app.get("/health")
def health():
    return {
        "ok": True,
        "product": "muju-rocket",
        "supabase": bool(settings.supabase_rest_url and settings.supabase_service_role_key),
        "openrouter": settings.openrouter_configured,
        "commit": settings.git_sha or "unknown",
        "deployment_target": settings.deployment_target or "unknown",
    }


@app.get("/health/ready")
def health_ready():
    """Readiness: application responds, database reachable, migrations compatible.

    P1-5 FIX: Derives the required migration version from the database
    (schema_migrations row with id='required_minimum') instead of
    hardcoding a version number. This ensures there is ONE authoritative
    source for the required schema version.

    Falls closed: if the required_minimum marker is not found, reports
    'behind' (not ready). If the database is unreachable, returns 503.
    """
    database_ok = False
    migration_level = None
    applied_migrations: list[str] = []
    required_version: str | None = None
    if settings.supabase_rest_url and settings.supabase_service_role_key:
        try:
            from app.db.client import table

            table("users").select("id").limit(1).execute()
            database_ok = True

            # Check schema_migrations level
            try:
                resp = table("schema_migrations").select("id, description").order("id").execute()
                all_rows = resp.data if resp.data else []
                applied_migrations = [r["id"] for r in all_rows]

                # P1-5 FIX: Read the authoritative required minimum version
                # from the database, not from a hardcoded constant.
                # The migration 20260912000000 inserts a row with
                # id='required_minimum' and description='<version>'.
                for row in all_rows:
                    if row.get("id") == "required_minimum":
                        required_version = row.get("description")
                        break

                if required_version:
                    migration_level = "current" if required_version in applied_migrations else "behind"
                else:
                    # No required_minimum marker found — this means
                    # the latest migration hasn't been applied yet.
                    # Fail closed: report behind.
                    migration_level = "behind"
                    logger.warning(
                        "health_ready_no_required_minimum_marker — migrations may be incomplete",
                    )
            except Exception:
                migration_level = "unknown"
                logger.warning("health_ready_migration_check_failed", exc_info=True)
        except Exception:
            logger.warning("health_ready_database_unavailable", exc_info=True)
    payload = {
        "ok": database_ok and migration_level == "current",
        "product": "muju-rocket",
        "database": database_ok,
        "commit": settings.git_sha or "unknown",
        "migration_level": migration_level,
        "required_version": required_version,
        "applied_migrations": applied_migrations[-5:] if applied_migrations else [],
    }
    if not database_ok or migration_level != "current":
        return JSONResponse(status_code=503, content=payload)
    return payload


@app.get("/api/version")
def api_version():
    return version_payload(
        environment=settings.app_env,
        commit=settings.git_sha,
        build_time=settings.build_time,
        deployment_target=settings.deployment_target,
        openrouter_configured=settings.openrouter_configured,
    )
