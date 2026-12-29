"""Password verification, signed session cookies, CSRF tokens, and login rate-limiting.

Pure Python standard library (hmac, hashlib, secrets, time). Fail-closed if no
password or password hash is configured.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import threading
import time
from http.cookies import SimpleCookie

COOKIE_NAME = "unlxck_content_session"
SESSION_TTL_SECONDS = 14 * 24 * 3600  # 14 days
PBKDF2_ITERATIONS = 310_000
MAX_FAILED_ATTEMPTS = 8
RATE_WINDOW_SECONDS = 600


def hash_password(password: str, salt_hex: str | None = None) -> str:
    if not password or len(password) < 8:
        raise ValueError("Dashboard password must be at least 8 characters.")
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${dk.hex()}"


def verify_password_hash(password: str, encoded_hash: str) -> bool:
    try:
        scheme, iter_str, salt_hex, digest_hex = encoded_hash.strip().split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iters = int(iter_str)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except Exception:
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iters)
    return hmac.compare_digest(actual, expected)


class DashboardAuth:
    def __init__(
        self,
        password: str | None = None,
        password_hash: str | None = None,
        secret_key: str | None = None,
    ) -> None:
        pw = (password if password is not None else os.environ.get("CONTENT_DASHBOARD_PASSWORD", "")).strip()
        pw_hash = (
            password_hash
            if password_hash is not None
            else os.environ.get("CONTENT_DASHBOARD_PASSWORD_HASH", "")
        ).strip()

        if not pw and not pw_hash:
            raise RuntimeError(
                "Refusing to start dashboard without authentication: set CONTENT_DASHBOARD_PASSWORD "
                "or CONTENT_DASHBOARD_PASSWORD_HASH in your environment / .env."
            )

        self._encoded_hash = pw_hash if pw_hash else hash_password(pw)
        raw_secret = (secret_key or os.environ.get("CONTENT_SESSION_SECRET", "")).strip()
        self._secret = (
            raw_secret.encode("utf-8")
            if raw_secret
            else hashlib.sha256(self._encoded_hash.encode("utf-8") + secrets.token_bytes(32)).digest()
        )
        self._lock = threading.Lock()
        self._failures: dict[str, list[float]] = {}

    def is_rate_limited(self, client_ip: str) -> bool:
        now = time.time()
        with self._lock:
            recent = [t for t in self._failures.get(client_ip, []) if now - t < RATE_WINDOW_SECONDS]
            self._failures[client_ip] = recent
            return len(recent) >= MAX_FAILED_ATTEMPTS

    def record_failure(self, client_ip: str) -> None:
        now = time.time()
        with self._lock:
            recent = [t for t in self._failures.get(client_ip, []) if now - t < RATE_WINDOW_SECONDS]
            recent.append(now)
            self._failures[client_ip] = recent

    def clear_failures(self, client_ip: str) -> None:
        with self._lock:
            self._failures.pop(client_ip, None)

    def check_password(self, candidate: str) -> bool:
        if not candidate:
            return False
        return verify_password_hash(candidate, self._encoded_hash)

    def issue_session_token(self) -> str:
        exp = int(time.time()) + SESSION_TTL_SECONDS
        nonce = secrets.token_urlsafe(18)
        payload = f"{exp}.{nonce}"
        sig = hmac.new(self._secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()
        return f"{payload}.{sig}"

    def verify_session_token(self, token: str | None) -> str | None:
        """Return derived CSRF token if session token is valid and unexpired, else None."""
        if not token:
            return None
        parts = token.split(".")
        if len(parts) != 3:
            return None
        exp_str, nonce, sig = parts
        try:
            exp = int(exp_str)
        except ValueError:
            return None
        if exp < int(time.time()):
            return None
        payload = f"{exp_str}.{nonce}"
        expected_sig = hmac.new(self._secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            return None
        csrf = hmac.new(self._secret, f"csrf:{payload}".encode("utf-8"), hashlib.sha256).hexdigest()[:32]
        return csrf

    def extract_cookie_token(self, cookie_header: str | None) -> str | None:
        if not cookie_header:
            return None
        c = SimpleCookie()
        try:
            c.load(cookie_header)
        except Exception:
            return None
        morsel = c.get(COOKIE_NAME)
        return morsel.value if morsel else None

    def check_basic_auth(self, auth_header: str | None) -> bool:
        if not auth_header or not auth_header.startswith("Basic "):
            return False
        try:
            decoded = base64.b64decode(auth_header[6:].strip()).decode("utf-8")
            _, password = decoded.split(":", 1)
        except Exception:
            return False
        return self.check_password(password)
