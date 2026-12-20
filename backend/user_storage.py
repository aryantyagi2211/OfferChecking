import hashlib
import hmac
import json
import os
import secrets
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx


IDENTITY_COOKIE = "offercheck_user"
USER_ID_TTL_SECONDS = 365 * 24 * 60 * 60


def _session_secret() -> bytes:
    secret = os.getenv("SESSION_SECRET", "").strip()
    if not secret:
        raise RuntimeError("SESSION_SECRET is required for profile and report storage.")
    return secret.encode("utf-8")


def _identity_signature(user_id: str) -> str:
    return hmac.new(
        _session_secret(),
        f"offercheck-user:{user_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def user_id_from_cookie(cookie: str | None) -> str | None:
    if not cookie:
        return None
    try:
        user_id, signature = cookie.rsplit(".", 1)
    except ValueError:
        return None
    if not user_id or not hmac.compare_digest(signature, _identity_signature(user_id)):
        return None
    return user_id


def new_user_identity() -> tuple[str, str]:
    user_id = secrets.token_urlsafe(24)
    return user_id, f"{user_id}.{_identity_signature(user_id)}"


def _redis_config() -> tuple[str, str] | None:
    url = os.getenv("UPSTASH_REDIS_REST_URL", "").strip().rstrip("/")
    token = os.getenv("UPSTASH_REDIS_REST_TOKEN", "").strip()
    if bool(url) != bool(token):
        raise RuntimeError("Set both UPSTASH_REDIS_REST_URL and UPSTASH_REDIS_REST_TOKEN.")
    return (url, token) if url and token else None


def _postgres_url() -> str | None:
    return (
        os.getenv("DATABASE_URL", "").strip()
        or os.getenv("SUPABASE_DB_URL", "").strip()
        or None
    )


def has_remote_storage() -> bool:
    return _redis_config() is not None or _postgres_url() is not None


def storage_mode() -> str:
    if _redis_config():
        return "upstash_redis"
    if _postgres_url():
        return "postgres"
    return "browser_local_storage" if os.getenv("VERCEL") else "local_json"


def _redis_command(*command: str) -> Any:
    config = _redis_config()
    if config is None:
        raise RuntimeError("Upstash Redis URL and token must both be configured.")
    url, token = config
    try:
        response = httpx.post(
            url,
            json=list(command),
            headers={"Authorization": f"Bearer {token}"},
            timeout=8,
        )
        response.raise_for_status()
        result = response.json()
    except (httpx.HTTPError, ValueError) as error:
        raise RuntimeError("Could not access configured Redis report storage.") from error
    if isinstance(result, dict) and result.get("error"):
        raise RuntimeError("Configured Redis report storage returned an error.")
    return result.get("result") if isinstance(result, dict) else None


def _postgres_connect():
    url = _postgres_url()
    if not url:
        raise RuntimeError("Postgres storage is not configured.")
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as error:
        raise RuntimeError("Install psycopg to use configured Postgres storage.") from error
    connection = None
    try:
        connection = psycopg.connect(url, connect_timeout=5, row_factory=dict_row)
        with connection.cursor() as cursor:
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS offercheck_profiles (
                    user_id TEXT PRIMARY KEY,
                    payload JSONB NOT NULL,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS offercheck_reports (
                    user_id TEXT NOT NULL,
                    report_id TEXT NOT NULL,
                    payload JSONB NOT NULL,
                    saved BOOLEAN NOT NULL DEFAULT FALSE,
                    created_at TIMESTAMPTZ NOT NULL,
                    saved_at TIMESTAMPTZ,
                    PRIMARY KEY (user_id, report_id)
                )
                """
            )
            cursor.execute(
                "ALTER TABLE offercheck_reports ADD COLUMN IF NOT EXISTS saved_at TIMESTAMPTZ"
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS offercheck_shares (
                    token_hash TEXT PRIMARY KEY,
                    payload JSONB NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
        connection.commit()
        return connection
    except psycopg.Error as error:
        if connection is not None:
            connection.close()
        raise RuntimeError("Could not access configured Postgres profile/report storage.") from error


@contextmanager
def _postgres_session():
    import psycopg

    connection = _postgres_connect()
    try:
        with connection:
            yield connection
    except psycopg.Error as error:
        raise RuntimeError("Postgres profile/report storage returned an error.") from error
    finally:
        connection.close()


def _local_data_path(user_id: str) -> Path | None:
    if os.getenv("VERCEL"):
        return None
    directory = Path(
        os.getenv("OFFER_CHECK_STORAGE_DIR", str(Path(tempfile.gettempdir()) / "offercheck"))
    )
    digest = hashlib.sha256(user_id.encode("utf-8")).hexdigest()
    return directory / f"{digest}.json"


def _read_local(user_id: str) -> dict[str, Any]:
    path = _local_data_path(user_id)
    if path is None or not path.is_file():
        return {"profile": None, "reports": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError("Could not read local OfferCheck storage.") from error
    if not isinstance(data, dict):
        raise RuntimeError("Local OfferCheck storage has an invalid format.")
    data.setdefault("profile", None)
    data.setdefault("reports", {})
    return data


def _write_local(user_id: str, data: dict[str, Any]) -> None:
    path = _local_data_path(user_id)
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        try:
            temporary.chmod(0o600)
        except OSError:
            pass
        temporary.replace(path)
    except OSError as error:
        raise RuntimeError("Could not write local OfferCheck storage.") from error


def get_profile(user_id: str) -> dict[str, Any] | None:
    if _redis_config():
        value = _redis_command("GET", f"offercheck:{user_id}:profile")
        return json.loads(value) if value else None
    if _postgres_url():
        with _postgres_session() as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT payload FROM offercheck_profiles WHERE user_id = %s",
                (user_id,),
            )
            row = cursor.fetchone()
            return row["payload"] if row else None
    return _read_local(user_id)["profile"]


def put_profile(user_id: str, profile: dict[str, Any]) -> None:
    if _redis_config():
        _redis_command("SET", f"offercheck:{user_id}:profile", json.dumps(profile))
        return
    if _postgres_url():
        from psycopg.types.json import Jsonb

        with _postgres_session() as connection, connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO offercheck_profiles (user_id, payload, updated_at)
                VALUES (%s, %s, NOW())
                ON CONFLICT (user_id) DO UPDATE
                SET payload = EXCLUDED.payload, updated_at = NOW()
                """,
                (user_id, Jsonb(profile)),
            )
        return
    data = _read_local(user_id)
    data["profile"] = profile
    _write_local(user_id, data)


def _report_key(user_id: str, report_id: str) -> str:
    return f"offercheck:{user_id}:report:{report_id}"


def list_reports(user_id: str, saved_only: bool = False) -> list[dict[str, Any]]:
    if _redis_config():
        keys = _redis_command("SMEMBERS", f"offercheck:{user_id}:reports") or []
        if not keys:
            return []
        raw_reports = _redis_command(
            "MGET",
            *[_report_key(user_id, str(report_id)) for report_id in keys],
        ) or []
        reports = [
            json.loads(raw)
            for raw in raw_reports
            if raw
        ]
        if saved_only:
            reports = [report for report in reports if report.get("saved")]
        return sorted(reports, key=lambda item: item.get("created_at", ""), reverse=True)
    if _postgres_url():
        with _postgres_session() as connection, connection.cursor() as cursor:
            if saved_only:
                cursor.execute(
                    "SELECT payload FROM offercheck_reports WHERE user_id = %s AND saved = TRUE ORDER BY created_at DESC",
                    (user_id,),
                )
            else:
                cursor.execute(
                    "SELECT payload FROM offercheck_reports WHERE user_id = %s ORDER BY created_at DESC",
                    (user_id,),
                )
            return [row["payload"] for row in cursor.fetchall()]
    reports = list(_read_local(user_id)["reports"].values())
    if saved_only:
        reports = [report for report in reports if report.get("saved")]
    return sorted(reports, key=lambda item: item.get("created_at", ""), reverse=True)


def get_report(user_id: str, report_id: str) -> dict[str, Any] | None:
    if _redis_config():
        value = _redis_command("GET", _report_key(user_id, report_id))
        return json.loads(value) if value else None
    if _postgres_url():
        with _postgres_session() as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT payload FROM offercheck_reports WHERE user_id = %s AND report_id = %s",
                (user_id, report_id),
            )
            row = cursor.fetchone()
            return row["payload"] if row else None
    return _read_local(user_id)["reports"].get(report_id)


def put_report(
    user_id: str,
    report_id: str,
    report: dict[str, Any],
    saved: bool = False,
    created_at: str | None = None,
) -> dict[str, Any]:
    previous = get_report(user_id, report_id)
    record = {
        "id": report_id,
        "report": report,
        "saved": saved or bool(previous and previous.get("saved")),
        "created_at": created_at or (previous or {}).get("created_at")
        or datetime.now(timezone.utc).isoformat(),
        "saved_at": (previous or {}).get("saved_at")
        or (datetime.now(timezone.utc).isoformat() if saved else None),
    }
    if _redis_config():
        _redis_command("SET", _report_key(user_id, report_id), json.dumps(record, ensure_ascii=False))
        _redis_command("SADD", f"offercheck:{user_id}:reports", report_id)
    elif _postgres_url():
        from psycopg.types.json import Jsonb

        with _postgres_session() as connection, connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO offercheck_reports
                    (user_id, report_id, payload, saved, created_at, saved_at)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (user_id, report_id) DO UPDATE
                SET payload = EXCLUDED.payload,
                    saved = offercheck_reports.saved OR EXCLUDED.saved,
                    saved_at = COALESCE(offercheck_reports.saved_at, EXCLUDED.saved_at)
                """,
                (
                    user_id,
                    report_id,
                    Jsonb(record),
                    record["saved"],
                    record["created_at"],
                    record["saved_at"],
                ),
            )
    else:
        data = _read_local(user_id)
        data["reports"][report_id] = record
        _write_local(user_id, data)
    return record


def set_report_saved(user_id: str, report_id: str, saved: bool) -> dict[str, Any] | None:
    record = get_report(user_id, report_id)
    if record is None:
        return None
    record["saved"] = saved
    record["saved_at"] = (
        datetime.now(timezone.utc).isoformat() if saved else None
    )
    if _redis_config():
        _redis_command("SET", _report_key(user_id, report_id), json.dumps(record, ensure_ascii=False))
    elif _postgres_url():
        from psycopg.types.json import Jsonb

        with _postgres_session() as connection, connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE offercheck_reports
                SET payload = %s, saved = %s, saved_at = %s
                WHERE user_id = %s AND report_id = %s
                """,
                (Jsonb(record), saved, record["saved_at"], user_id, report_id),
            )
    else:
        data = _read_local(user_id)
        data["reports"][report_id] = record
        _write_local(user_id, data)
    return record


def delete_report(user_id: str, report_id: str) -> bool:
    if _redis_config():
        existing = _redis_command("GET", _report_key(user_id, report_id))
        if not existing:
            return False
        _redis_command("DEL", _report_key(user_id, report_id))
        _redis_command("SREM", f"offercheck:{user_id}:reports", report_id)
        return True
    if _postgres_url():
        with _postgres_session() as connection, connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM offercheck_reports WHERE user_id = %s AND report_id = %s",
                (user_id, report_id),
            )
            return cursor.rowcount > 0
    data = _read_local(user_id)
    if report_id not in data["reports"]:
        return False
    del data["reports"][report_id]
    _write_local(user_id, data)
    return True


def clear_reports(user_id: str) -> int:
    if _redis_config():
        report_ids = _redis_command("SMEMBERS", f"offercheck:{user_id}:reports") or []
        if report_ids:
            _redis_command(
                "DEL",
                *[
                    key
                    for report_id in report_ids
                    for key in (_report_key(user_id, str(report_id)),)
                ],
            )
        _redis_command("DEL", f"offercheck:{user_id}:reports")
        return len(report_ids)
    if _postgres_url():
        with _postgres_session() as connection, connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM offercheck_reports WHERE user_id = %s",
                (user_id,),
            )
            return cursor.rowcount
    data = _read_local(user_id)
    count = len(data["reports"])
    data["reports"] = {}
    _write_local(user_id, data)
    return count


def _share_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _share_file_path(token_hash: str) -> Path | None:
    if os.getenv("VERCEL"):
        return None
    directory = Path(
        os.getenv("OFFER_CHECK_STORAGE_DIR", str(Path(tempfile.gettempdir()) / "offercheck"))
    )
    return directory / "shares" / f"{token_hash}.json"


def put_share(token: str, snapshot: dict[str, Any]) -> None:
    token_hash = _share_token_hash(token)
    if _redis_config():
        _redis_command(
            "SET",
            f"offercheck:share:{token_hash}",
            json.dumps(snapshot, ensure_ascii=False),
        )
        return
    if _postgres_url():
        from psycopg.types.json import Jsonb

        with _postgres_session() as connection, connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO offercheck_shares (token_hash, payload)
                VALUES (%s, %s)
                ON CONFLICT (token_hash) DO UPDATE SET payload = EXCLUDED.payload
                """,
                (token_hash, Jsonb(snapshot)),
            )
        return

    path = _share_file_path(token_hash)
    if path is None:
        raise RuntimeError("Persistent public-share storage is not configured.")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
        try:
            temporary.chmod(0o600)
        except OSError:
            pass
        temporary.replace(path)
    except OSError as error:
        raise RuntimeError("Could not write public-share storage.") from error


def get_share(token: str) -> dict[str, Any] | None:
    token_hash = _share_token_hash(token)
    if _redis_config():
        value = _redis_command("GET", f"offercheck:share:{token_hash}")
        return json.loads(value) if value else None
    if _postgres_url():
        with _postgres_session() as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT payload FROM offercheck_shares WHERE token_hash = %s",
                (token_hash,),
            )
            row = cursor.fetchone()
            return row["payload"] if row else None

    path = _share_file_path(token_hash)
    if path is None or not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError("Could not read public-share storage.") from error
    if not isinstance(payload, dict):
        raise RuntimeError("Public-share storage has an invalid format.")
    return payload
