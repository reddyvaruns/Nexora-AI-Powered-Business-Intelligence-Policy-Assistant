"""Single-employee Argon2id authentication and short-lived API bearer tokens."""
import base64
from collections import defaultdict, deque
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from functools import lru_cache

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_HASHER = PasswordHasher()
_FAILURES: dict[str, deque[float]] = defaultdict(deque)
_FAILURE_LOCK = threading.Lock()
MAX_LOGIN_FAILURES = 5
LOGIN_WINDOW_SECONDS = 300


@lru_cache(maxsize=1)
def _configured_password_hash() -> str | None:
    stored = os.getenv("DEMO_PASSWORD_HASH", "").strip()
    if stored:
        return stored
    configured = os.getenv("DEMO_PASSWORD", "")
    if not configured or configured.strip().lower() in {"change-me", "changeme", "password"}:
        return None
    # The legacy .env password is only hashed in process memory; deployments can
    # set DEMO_PASSWORD_HASH and remove DEMO_PASSWORD to avoid plaintext config.
    return _HASHER.hash(configured)


def hash_password(password: str) -> str:
    if not password or len(password) > 1024:
        raise ValueError("Password must contain 1 to 1024 characters.")
    return _HASHER.hash(password)


def verify_credentials(username: str, password: str) -> bool:
    expected_username = os.getenv("DEMO_USERNAME", "").strip()
    password_hash = _configured_password_hash()
    valid_user = bool(expected_username) and hmac.compare_digest(username or "", expected_username)
    if not password_hash or not expected_username:
        return False
    try:
        valid_password = _HASHER.verify(password_hash, password or "")
    except (VerifyMismatchError, VerificationError, InvalidHashError, ValueError):
        valid_password = False
    return bool(valid_user and valid_password)


def check_login_rate_limit(client_key: str, now: float | None = None) -> bool:
    timestamp = now if now is not None else time.monotonic()
    with _FAILURE_LOCK:
        failures = _FAILURES[client_key]
        while failures and timestamp - failures[0] > LOGIN_WINDOW_SECONDS:
            failures.popleft()
        return len(failures) < MAX_LOGIN_FAILURES


def record_login_failure(client_key: str, now: float | None = None) -> None:
    timestamp = now if now is not None else time.monotonic()
    with _FAILURE_LOCK:
        failures = _FAILURES[client_key]
        while failures and timestamp - failures[0] > LOGIN_WINDOW_SECONDS:
            failures.popleft()
        failures.append(timestamp)


def clear_login_failures(client_key: str) -> None:
    with _FAILURE_LOCK:
        _FAILURES.pop(client_key, None)


def _signing_key() -> bytes:
    configured = os.getenv("API_SIGNING_KEY", "")
    if len(configured) >= 32:
        return configured.encode("utf-8")
    raise RuntimeError("Set API_SIGNING_KEY to a random value of at least 32 characters before using the API login endpoint.")


def issue_access_token(username: str, ttl_seconds: int = 3600) -> tuple[str, int]:
    ttl = max(60, min(int(ttl_seconds), 24 * 3600))
    payload = {"sub": username, "exp": int(time.time()) + ttl, "jti": secrets.token_urlsafe(12)}
    encoded = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).rstrip(b"=")
    signature = hmac.new(_signing_key(), encoded, hashlib.sha256).digest()
    token = encoded.decode("ascii") + "." + base64.urlsafe_b64encode(signature).rstrip(b"=").decode("ascii")
    return token, ttl


def verify_access_token(token: str) -> str | None:
    try:
        encoded_text, signature_text = token.split(".", 1)
        encoded = encoded_text.encode("ascii")
        signature = base64.urlsafe_b64decode(signature_text + "=" * (-len(signature_text) % 4))
        expected = hmac.new(_signing_key(), encoded, hashlib.sha256).digest()
        if not hmac.compare_digest(signature, expected):
            return None
        payload_bytes = base64.urlsafe_b64decode(encoded_text + "=" * (-len(encoded_text) % 4))
        payload = json.loads(payload_bytes)
        if payload.get("exp", 0) <= int(time.time()):
            return None
        username = payload.get("sub", "")
        configured_username = os.getenv("DEMO_USERNAME", "").strip()
        if not configured_username or not hmac.compare_digest(username, configured_username):
            return None
        return username
    except (ValueError, TypeError, UnicodeError, json.JSONDecodeError, RuntimeError):
        return None


if __name__ == "__main__":
    import getpass
    print(hash_password(getpass.getpass("Password to hash (input hidden): ")))
