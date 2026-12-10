import os

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from dotenv import load_dotenv

from config.settings import get_settings
from monitoring.events import record_event
from monitoring.metrics import monitoring_summary
from security.auth import (
    check_login_rate_limit,
    clear_login_failures,
    issue_access_token,
    record_login_failure,
    verify_access_token,
    verify_credentials,
)

load_dotenv()
settings = get_settings()
app = FastAPI(title=f"{settings.app_name} API", version="0.2.0")
MAX_REQUEST_BYTES = 1024 * 1024


class TokenRequest(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=1024, repr=False)


def _security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    return response


@app.middleware("http")
async def secure_api_routes(request: Request, call_next):
    if request.url.path not in {"/health", "/auth/token"}:
        authorization = request.headers.get("authorization", "")
        scheme, _, token = authorization.partition(" ")
        username = verify_access_token(token) if scheme.lower() == "bearer" and token else None
        if not username:
            response = JSONResponse({"detail": "A valid bearer token is required."}, status_code=401)
            response.headers["WWW-Authenticate"] = "Bearer"
            return _security_headers(response)
        request.state.username = username
    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length) > MAX_REQUEST_BYTES:
        return _security_headers(JSONResponse({"detail": "Request body exceeds the 1 MB limit."}, status_code=413))
    response = await call_next(request)
    return _security_headers(response)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "nexora-api"}


@app.get("/api/ready")
def readiness() -> dict:
    """Authenticated dependency check for the configured local analytics database."""
    try:
        from agents.sql_agent.database_operations import ALLOWED_TABLES, DB_SCHEMA, get_engine
        from sqlalchemy import inspect, text

        engine = get_engine()
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        available = set(inspect(engine).get_table_names(schema=DB_SCHEMA))
        missing = sorted(set(ALLOWED_TABLES) - available)
        if missing:
            raise HTTPException(status_code=503, detail={"status": "not_ready", "missing_tables": missing})
        return {"status": "ready", "database": "connected", "analytics_tables": sorted(set(ALLOWED_TABLES) & available)}
    except HTTPException:
        raise
    except Exception as exc:
        record_event("readiness_check", success=False, error_type=type(exc).__name__)
        raise HTTPException(status_code=503, detail="The configured local database is unavailable.") from exc


@app.post("/auth/token")
def login(body: TokenRequest, request: Request) -> dict:
    client_key = request.client.host if request.client else "unknown"
    if not check_login_rate_limit(client_key):
        raise HTTPException(status_code=429, detail="Too many failed login attempts. Try again later.")
    if not verify_credentials(body.username, body.password):
        record_login_failure(client_key)
        record_event("authentication_failed", channel="api")
        raise HTTPException(status_code=401, detail="The username or password is incorrect.")
    clear_login_failures(client_key)
    try:
        username = os.getenv("DEMO_USERNAME", "").strip()
        if not username:
            raise RuntimeError("DEMO_USERNAME is not configured.")
        token, lifetime = issue_access_token(username, int(os.getenv("API_TOKEN_TTL_SECONDS", "3600")))
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    record_event("authentication_succeeded", channel="api")
    return {"access_token": token, "token_type": "bearer", "expires_in": lifetime}


@app.get("/api/profile")
def api_profile(request: Request) -> dict:
    username = request.state.username
    return {
        "username": username,
        "name": os.getenv("DEMO_NAME", "").strip(),
        "employee_id": os.getenv("DEMO_EMPLOYEE_ID", "").strip(),
        "department": os.getenv("DEMO_DEPARTMENT", "").strip(),
        "logged_in": True,
    }


@app.get("/api/monitoring/summary")
def api_monitoring_summary() -> dict:
    return monitoring_summary()
