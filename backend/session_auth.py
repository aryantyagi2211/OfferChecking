import base64
import hashlib
import json
import os
from dataclasses import dataclass

from cryptography.fernet import Fernet, InvalidToken


SESSION_COOKIE = "offercheck_session"
LEGACY_GMAIL_COOKIE = "offercheck_gmail_session"
SESSION_TTL_SECONDS = 30 * 24 * 60 * 60


def auth_cookie_samesite(secure: bool) -> str:
    if secure and any(
        origin.strip().startswith("chrome-extension://")
        and len(origin.strip().removeprefix("chrome-extension://").rstrip("/")) > 0
        for origin in os.getenv("CHROME_EXTENSION_ORIGINS", "").split(",")
    ):
        return "none"
    return "lax"


@dataclass
class SessionState:
    access_token: str | None = None
    refresh_token: str | None = None
    expires_at: float = 0
    user_id: str | None = None
    email: str = ""
    name: str = ""
    picture: str = ""

    def public_user(self) -> dict[str, str] | None:
        if not self.user_id:
            return None
        return {
            "id": self.user_id,
            "email": self.email,
            "name": self.name,
            "picture": self.picture,
        }


def _session_secret() -> bytes | None:
    value = os.getenv("SESSION_SECRET", "").strip()
    return value.encode("utf-8") if value else None


def _fernet(secret: bytes) -> Fernet:
    key = hashlib.sha256(b"offercheck-gmail-cookie-v1:" + secret).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encode_session(session: SessionState, secret: bytes | None = None) -> str:
    secret = secret or _session_secret()
    if not secret:
        raise RuntimeError("SESSION_SECRET is not configured.")
    payload = json.dumps(
        {
            "access_token": session.access_token,
            "refresh_token": session.refresh_token,
            "expires_at": session.expires_at,
            "user_id": session.user_id,
            "email": session.email,
            "name": session.name,
            "picture": session.picture,
        },
        separators=(",", ":"),
    ).encode("utf-8")
    return _fernet(secret).encrypt(payload).decode("ascii")


def decode_session(cookie_value: str | None) -> SessionState | None:
    secret = _session_secret()
    if not secret or not cookie_value:
        return None
    try:
        payload = _fernet(secret).decrypt(
            cookie_value.encode("ascii"),
            ttl=SESSION_TTL_SECONDS,
        )
        data = json.loads(payload)
        if not isinstance(data, dict):
            return None
        access_token = data.get("access_token")
        refresh_token = data.get("refresh_token")
        expires_at = data.get("expires_at", 0)
        user_id = data.get("user_id")
        email = data.get("email", "")
        name = data.get("name", "")
        picture = data.get("picture", "")
        if access_token is not None and not isinstance(access_token, str):
            return None
        if refresh_token is not None and not isinstance(refresh_token, str):
            return None
        if isinstance(expires_at, bool) or not isinstance(expires_at, (int, float)):
            return None
        if user_id is not None and (not isinstance(user_id, str) or not user_id):
            return None
        if any(not isinstance(value, str) for value in (email, name, picture)):
            return None
        if not user_id and not access_token and not refresh_token:
            return None
        return SessionState(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_at=float(expires_at),
            user_id=user_id,
            email=email,
            name=name,
            picture=picture,
        )
    except (InvalidToken, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return None
