import asyncio
import email
import email.policy
import json
import os
import re
import secrets
import time
import uuid
from collections import OrderedDict, deque
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
import httpx
from pydantic import BaseModel, Field
from pypdf import PdfReader

if __package__:
    from .evidence import process_evidence
    from .email_headers import email_header_flags
    from .extractor import extract_offer
    from .gmail_oauth import (
        authenticated_user_from_request,
        gmail_session_id_from_request,
        load_gmail_offer_text,
        router as gmail_router,
    )
    from .gmail_filter import (
        NO_PAGE_OFFER_REASON,
        classify_gmail_candidates,
        extract_offer_from_page,
    )
    from .investigator import investigate
    from .job_post import analyze_job_post, extract_job_from_page
    from .llm import (
        NoJobOfferDetected,
        extract_offer_text_from_document,
        gemini_extract_image,
        validate_offer_text,
    )
    from .report import compose_report, dynamic_actions, red_flag_details
    from .relevance import score_relevance
    from .rule_engine import build_findings
    from .session_auth import auth_cookie_samesite
    from . import user_storage
else:
    from evidence import process_evidence
    from email_headers import email_header_flags
    from extractor import extract_offer
    from gmail_oauth import (
        authenticated_user_from_request,
        gmail_session_id_from_request,
        load_gmail_offer_text,
        router as gmail_router,
    )
    from gmail_filter import (
        NO_PAGE_OFFER_REASON,
        classify_gmail_candidates,
        extract_offer_from_page,
    )
    from investigator import investigate
    from job_post import analyze_job_post, extract_job_from_page
    from llm import (
        NoJobOfferDetected,
        extract_offer_text_from_document,
        gemini_extract_image,
        validate_offer_text,
    )
    from report import compose_report, dynamic_actions, red_flag_details
    from relevance import score_relevance
    from rule_engine import build_findings
    from session_auth import auth_cookie_samesite
    import user_storage


PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = PROJECT_ROOT / ".env"
load_dotenv(ENV_FILE, override=False)

HOSTED_RUNTIME_MARKERS = ("RENDER", "VERCEL", "K_SERVICE", "DYNO", "RAILWAY_ENVIRONMENT")
DEFAULT_CORS_ORIGINS = ("https://offercheck-lfok.onrender.com",)
SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "X-Accel-Buffering": "no",
}
NOT_OFFER_TITLE = "Not an offer letter"
NOT_OFFER_MESSAGE = (
    "This doesn't look like a job, internship, or freelance offer. Open an offer "
    "email, letter, or job posting—or paste the offer text directly—and try again."
)
PAGE_EXTRACTION_UNAVAILABLE_REASON = (
    "Could not reach the offer extractor. Paste the text manually or try again."
)


def cors_allowed_origins(environ: dict[str, str] | None = None) -> list[str]:
    environment = environ if environ is not None else os.environ
    configured_origins = [
        origin.strip().rstrip("/")
        for variable in ("CORS_ALLOWED_ORIGINS", "CHROME_EXTENSION_ORIGINS")
        for origin in environment.get(variable, "").split(",")
        if origin.strip()
    ]
    return list(dict.fromkeys((*DEFAULT_CORS_ORIGINS, *configured_origins)))


def ensure_session_secret() -> None:
    if os.getenv("SESSION_SECRET", "").strip():
        return
    if any(os.getenv(marker) for marker in HOSTED_RUNTIME_MARKERS):
        raise RuntimeError(
            "SESSION_SECRET must be explicitly configured for hosted deployments."
        )
    secret = secrets.token_urlsafe(48)
    contents = ENV_FILE.read_text(encoding="utf-8") if ENV_FILE.exists() else ""
    with ENV_FILE.open("a", encoding="utf-8", newline="") as env_file:
        if contents and not contents.endswith(("\n", "\r")):
            env_file.write("\n")
        env_file.write(f"SESSION_SECRET={secret}\n")
    os.environ["SESSION_SECRET"] = secret


ensure_session_secret()

app = FastAPI(title="OfferCheck")
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_allowed_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=[
        "Accept",
        "Authorization",
        "Cache-Control",
        "Content-Type",
        "Last-Event-ID",
        "X-Requested-With",
    ],
    expose_headers=["Retry-After"],
)
app.include_router(gmail_router)
FRONTEND_ROOT = PROJECT_ROOT / "frontend"
PROFILE_COOKIE_SECURE = any(os.getenv(marker) for marker in HOSTED_RUNTIME_MARKERS)
STABLE_SESSION_SECRET = bool(os.getenv("SESSION_SECRET", "").strip())
MAX_ANALYZE_REQUEST_BYTES = 12 * 1024 * 1024
MAX_EXTRACT_OFFER_REQUEST_BYTES = 96 * 1024
MAX_SHARE_REQUEST_BYTES = 512 * 1024
PUBLIC_SHARE_BASE_URL_DEFAULT = "https://offercheck-lfok.onrender.com"


class AnalyzeResponse(BaseModel):
    job_id: str


class ExtractOfferRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)
    url: str = Field(default="", max_length=2_048)
    title: str = Field(default="", max_length=500)
    truncated: bool = False
    mode: Literal["offer", "job"] = "offer"


class ProfileEducation(BaseModel):
    degree: str = Field(default="", max_length=120)
    institution: str = Field(default="", max_length=160)
    field: str = Field(default="", max_length=120)
    graduation_year: str = Field(default="", max_length=20)


class ProfileExperience(BaseModel):
    title: str = Field(default="", max_length=120)
    company: str = Field(default="", max_length=160)
    duration: str = Field(default="", max_length=80)
    description: str = Field(default="", max_length=1000)


class ProfileProject(BaseModel):
    name: str = Field(default="", max_length=120)
    description: str = Field(default="", max_length=1000)
    url: str = Field(default="", max_length=500)


class UserProfile(BaseModel):
    name: str = Field(default="", max_length=100)
    headline: str = Field(default="", max_length=180)
    bio: str = Field(default="", max_length=2000)
    target_roles: list[str] = Field(default_factory=list, max_length=10)
    key_skills: list[str] = Field(default_factory=list, max_length=30)
    preferred_locations: list[str] = Field(default_factory=list, max_length=20)
    work_mode: str = Field(default="", max_length=50)
    notes: str = Field(default="", max_length=2000)
    education: list[ProfileEducation] = Field(default_factory=list, max_length=8)
    experience: list[ProfileExperience] = Field(default_factory=list, max_length=8)
    projects: list[ProfileProject] = Field(default_factory=list, max_length=8)


class ReportSaveRequest(BaseModel):
    report: dict | None = None
    saved: bool = False
    created_at: str | None = None


class ReportShareRequest(BaseModel):
    report: dict
    kind: Literal["offer", "job_post"] | None = None


_EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
_PHONE_RE = re.compile(r"(?<!\w)(?:\+?\d[\s().-]*){9,14}\d(?!\w)")
_TOKEN_TEXT_RE = re.compile(
    r"\b(?:bearer\s+|(?:access|refresh|id)[_-]?token\s*[:=]\s*)"
    r"[A-Za-z0-9._~+/-]+=*",
    re.IGNORECASE,
)
_SHARE_VERDICTS = {"HIGH_RISK", "UNVERIFIED", "NO_RED_FLAGS_FOUND"}
_CLAIM_STATUSES = {"SUPPORTED", "CONTRADICTED", "UNVERIFIED"}
_SOURCE_TYPES = {"official", "job_board", "news", "forum", "unknown"}
_PRIVATE_QUERY_KEYS = {"access_token", "auth", "code", "credential", "email", "key", "session", "token", "user"}


def _share_text(value: object, max_chars: int = 500) -> str:
    if not isinstance(value, str):
        return ""
    cleaned = value[:max_chars]
    cleaned = _TOKEN_TEXT_RE.sub("[redacted]", cleaned)
    cleaned = _EMAIL_RE.sub("[redacted email]", cleaned)
    cleaned = _PHONE_RE.sub("[redacted phone]", cleaned)
    return "".join(char for char in cleaned if char in "\n\t" or ord(char) >= 32).strip()


def _share_text_list(value: object, max_items: int = 20, max_chars: int = 300) -> list[str]:
    if not isinstance(value, list):
        return []
    return [
        cleaned
        for item in value[:max_items]
        if (cleaned := _share_text(item, max_chars))
    ]


def _share_url(value: object) -> str:
    if not isinstance(value, str) or len(value) > 2048:
        return ""
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return ""
        if parsed.username or parsed.password:
            return ""
        host = parsed.hostname.lower()
        if parsed.port:
            host = f"{host}:{parsed.port}"
        query = urlencode([
            (key, _share_text(item, 200))
            for key, item in parse_qsl(parsed.query, keep_blank_values=True)
            if key.casefold() not in _PRIVATE_QUERY_KEYS
            and not re.search(r"token|secret|auth|credential|email|session|code|key|user", key, re.IGNORECASE)
        ])
        return urlunsplit((parsed.scheme, host, _share_text(parsed.path, 1500), query, ""))
    except ValueError:
        return ""


def _share_sources(value: object) -> list[dict[str, str]]:
    if not isinstance(value, list):
        return []
    sources: list[dict[str, str]] = []
    for source in value[:30]:
        if not isinstance(source, dict):
            continue
        url = _share_url(source.get("url"))
        if not url:
            continue
        source_type = source.get("source_type")
        sources.append({
            "id": _share_text(source.get("id"), 80),
            "url": url,
            "title": _share_text(source.get("title"), 300) or url,
            "domain": _share_text(source.get("domain"), 160),
            "source_type": source_type if isinstance(source_type, str) and source_type in _SOURCE_TYPES else "unknown",
            "snippet": _share_text(source.get("snippet"), 800),
        })
    return sources


def _sanitize_share_snapshot(report: dict, requested_kind: str | None) -> dict:
    is_job_post = requested_kind == "job_post" or (
        requested_kind is None
        and ("fit_score" in report or "verdict_label" in report)
    )
    kind = "job_post" if is_job_post else "offer"
    verdict = report.get("verdict_level")
    if kind == "job_post":
        verdict = verdict if isinstance(verdict, str) and verdict in {"WORTH_APPLYING", "CHECK_CAREFULLY"} else "CHECK_CAREFULLY"
        signals = report.get("signals")
        signals = signals if isinstance(signals, dict) else {}
        fit_score = report.get("fit_score")
        snapshot = {
            "verdict_level": verdict,
            "verdict_label": "Worth Applying" if verdict == "WORTH_APPLYING" else "Check Carefully",
            "fit_score": max(0, min(100, fit_score)) if type(fit_score) is int else 0,
            "headline": _share_text(report.get("headline"), 240),
            "summary": _share_text(report.get("summary"), 1000),
            "company": _share_text(report.get("company"), 160),
            "role": _share_text(report.get("role"), 160),
            "url": _share_url(report.get("url")),
            "signals": {
                "company_verified": _share_text(signals.get("company_verified"), 100),
                "posting_freshness": _share_text(signals.get("posting_freshness"), 100),
                "fee_risk": _share_text(signals.get("fee_risk"), 160),
            },
            "matched_skills": _share_text_list(report.get("matched_skills"), 12, 100),
            "missing_skills": _share_text_list(report.get("missing_skills"), 12, 100),
            "sources": _share_sources(report.get("sources")),
        }
    else:
        verdict = verdict if isinstance(verdict, str) and verdict in _SHARE_VERDICTS else "UNVERIFIED"
        claims = []
        raw_claims = report.get("claims")
        claim_rows = raw_claims[:40] if isinstance(raw_claims, list) else []
        for claim in claim_rows:
            if not isinstance(claim, dict):
                continue
            status = claim.get("status")
            claims.append({
                "claim_id": _share_text(claim.get("claim_id"), 80),
                "status": status if isinstance(status, str) and status in _CLAIM_STATUSES else "UNVERIFIED",
                "text": _share_text(claim.get("text"), 240),
                "reason": _share_text(claim.get("reason"), 400),
                "evidence_ids": _share_text_list(claim.get("evidence_ids"), 12, 80),
            })
        relevance_score = report.get("relevance_score")
        snapshot = {
            "verdict_level": verdict,
            "headline": _share_text(report.get("headline"), 240),
            "summary": _share_text(report.get("summary"), 1000),
            "company": _share_text(report.get("company"), 160),
            "role": _share_text(report.get("role"), 160),
            "red_flags": _share_text_list(report.get("red_flags"), 20, 300),
            "claims": claims,
            "cant_verify": _share_text_list(report.get("cant_verify"), 20, 300),
            "do_this": _share_text_list(report.get("do_this"), 12, 300),
            "ask_them": _share_text_list(report.get("ask_them"), 12, 300),
            "relevance_score": max(0, min(100, relevance_score))
            if type(relevance_score) is int else None,
            "sources": _share_sources(report.get("sources")),
        }
    return {
        "kind": kind,
        "report": snapshot,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }


@app.middleware("http")
async def identify_browser(request: Request, call_next):
    if request.url.path == "/health":
        return await call_next(request)
    request_limits = {
        "/analyze": (MAX_ANALYZE_REQUEST_BYTES, "Analysis request exceeds the 12 MB limit."),
        "/api/extract-offer": (MAX_EXTRACT_OFFER_REQUEST_BYTES, "Page extraction request exceeds the 96 KB limit."),
        "/api/reports/share": (MAX_SHARE_REQUEST_BYTES, "Share snapshot request exceeds the 512 KB limit."),
    }
    if request.url.path in request_limits:
        max_request_bytes, limit_message = request_limits[request.url.path]
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                request_bytes = int(content_length)
            except ValueError:
                return JSONResponse(
                    status_code=400,
                    content={"detail": "Invalid request content length."},
                )
            if request_bytes > max_request_bytes:
                return JSONResponse(
                    status_code=413,
                    content={"detail": limit_message},
                )
    if (
        request.url.path == "/api/reports/share"
        or request.url.path.startswith("/api/share/")
        or request.url.path.startswith("/share/")
    ):
        return await call_next(request)
    authenticated_user = authenticated_user_from_request(request)
    identity = user_storage.user_id_from_cookie(
        request.cookies.get(user_storage.IDENTITY_COOKIE)
    )
    cookie_value = None
    if identity is None:
        identity, cookie_value = user_storage.new_user_identity()
    request.state.authenticated_user = authenticated_user
    request.state.user_id = authenticated_user["id"] if authenticated_user else identity
    response = await call_next(request)
    if cookie_value:
        secure = PROFILE_COOKIE_SECURE or request.url.scheme == "https"
        response.set_cookie(
            user_storage.IDENTITY_COOKIE,
            cookie_value,
            max_age=user_storage.USER_ID_TTL_SECONDS,
            httponly=True,
            secure=secure,
            samesite=auth_cookie_samesite(secure),
            path="/",
        )
    return response


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/api/extract-offer")
async def extract_offer_from_page_endpoint(payload: ExtractOfferRequest):
    if not payload.text.strip():
        return {
            "is_offer": False,
            "offer_text": "",
            "source": "input",
            "reason": NO_PAGE_OFFER_REASON,
        }
    try:
        if payload.mode == "job":
            result = await extract_job_from_page(
                payload.text,
                payload.url,
                payload.title,
                payload.truncated,
            )
            return {
                "is_offer": result["is_job"],
                "offer_text": result["job_text"],
                "source": result["source"],
                "reason": result["reason"],
            }
        return await extract_offer_from_page(
            payload.text,
            payload.url,
            payload.title,
            payload.truncated,
        )
    except (httpx.HTTPError, RuntimeError):
        return JSONResponse(
            status_code=503,
            content={
                "is_offer": False,
                "offer_text": "",
                "source": "extractor_unavailable",
                "reason": PAGE_EXTRACTION_UNAVAILABLE_REASON,
            },
        )


ANALYSIS_JOB_TTL_SECONDS = 15 * 60
MAX_PENDING_ANALYSIS_JOBS = 16
MAX_OFFER_TEXT_CHARS = 20_000
MAX_PROFILE_JSON_CHARS = 32_000
MAX_HINT_FIELD_CHARS = 300
ANALYSIS_RATE_WINDOW_SECONDS = 10 * 60
ANALYSIS_RATE_MAX_REQUESTS = 5
MAX_RATE_LIMIT_CLIENTS = 10_000
SHARE_RATE_WINDOW_SECONDS = 60 * 60
SHARE_RATE_MAX_REQUESTS = 30

jobs: dict[str, dict] = {}
analysis_requests: OrderedDict[str, deque[float]] = OrderedDict()
share_requests: OrderedDict[str, deque[float]] = OrderedDict()


def _client_rate_limit_key(request: Request) -> str:
    client = request.client
    return (client.host if client and client.host else "unknown")[:128]


def _enforce_analysis_rate_limit(request: Request) -> str:
    now = time.monotonic()
    client_key = _client_rate_limit_key(request)
    timestamps = analysis_requests.setdefault(client_key, deque())
    while timestamps and now - timestamps[0] >= ANALYSIS_RATE_WINDOW_SECONDS:
        timestamps.popleft()
    if len(timestamps) >= ANALYSIS_RATE_MAX_REQUESTS:
        retry_after = max(
            1,
            int(ANALYSIS_RATE_WINDOW_SECONDS - (now - timestamps[0]) + 0.999),
        )
        raise HTTPException(
            status_code=429,
            detail="Too many offer checks. Please wait before trying again.",
            headers={"Retry-After": str(retry_after)},
        )
    timestamps.append(now)
    analysis_requests.move_to_end(client_key)
    while len(analysis_requests) > MAX_RATE_LIMIT_CLIENTS:
        analysis_requests.popitem(last=False)
    return client_key


def _enforce_share_rate_limit(request: Request) -> None:
    now = time.monotonic()
    client_key = _client_rate_limit_key(request)
    timestamps = share_requests.setdefault(client_key, deque())
    while timestamps and now - timestamps[0] >= SHARE_RATE_WINDOW_SECONDS:
        timestamps.popleft()
    if len(timestamps) >= SHARE_RATE_MAX_REQUESTS:
        retry_after = max(
            1,
            int(SHARE_RATE_WINDOW_SECONDS - (now - timestamps[0]) + 0.999),
        )
        raise HTTPException(
            status_code=429,
            detail="Too many share links created. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )
    timestamps.append(now)
    share_requests.move_to_end(client_key)
    while len(share_requests) > MAX_RATE_LIMIT_CLIENTS:
        share_requests.popitem(last=False)


def _evict_expired_analysis_jobs(now: float | None = None) -> None:
    current_time = now if now is not None else time.monotonic()
    for job_id, job in list(jobs.items()):
        created_at = job.get("created_at")
        if (
            not isinstance(created_at, (int, float))
            or current_time - created_at >= ANALYSIS_JOB_TTL_SECONDS
        ):
            jobs.pop(job_id, None)


def _storage_error(error: RuntimeError) -> HTTPException:
    return HTTPException(status_code=503, detail=str(error))


def _remote_storage_enabled() -> bool:
    if not STABLE_SESSION_SECRET:
        return False
    try:
        return user_storage.has_remote_storage()
    except RuntimeError as error:
        raise _storage_error(error) from error


def _storage_mode() -> str:
    if not STABLE_SESSION_SECRET:
        return "browser_local_storage"
    try:
        return user_storage.storage_mode()
    except RuntimeError as error:
        raise _storage_error(error) from error


@app.post("/api/reports/share")
def create_report_share(payload: ReportShareRequest, request: Request):
    _enforce_share_rate_limit(request)
    snapshot = _sanitize_share_snapshot(payload.report, payload.kind)
    token = secrets.token_urlsafe(24)
    try:
        user_storage.put_share(token, snapshot)
    except RuntimeError as error:
        raise _storage_error(error) from error

    public_base = os.getenv("OFFER_CHECK_PUBLIC_URL", "").strip().rstrip("/")
    if not public_base:
        public_base = (
            str(request.base_url).rstrip("/")
            if request.url.hostname in {"localhost", "127.0.0.1", "::1", "testserver"}
            else PUBLIC_SHARE_BASE_URL_DEFAULT
        )
    if not public_base.startswith(("https://", "http://")):
        raise HTTPException(
            status_code=503,
            detail="OFFER_CHECK_PUBLIC_URL must be an HTTP(S) base URL.",
        )
    return {
        "share_url": f"{public_base}/share/{token}",
        "token": token,
    }


@app.get("/api/share/{token}")
def read_public_share(token: str):
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,128}", token):
        raise HTTPException(status_code=404, detail="Shared report was not found.")
    try:
        snapshot = user_storage.get_share(token)
    except RuntimeError as error:
        raise _storage_error(error) from error
    if snapshot is None:
        raise HTTPException(status_code=404, detail="Shared report was not found.")
    return JSONResponse(
        content=snapshot,
        headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow"},
    )


@app.get("/share/{token}", response_class=HTMLResponse)
def read_public_share_page(token: str):
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,128}", token):
        raise HTTPException(status_code=404, detail="Shared report was not found.")
    try:
        snapshot = user_storage.get_share(token)
    except RuntimeError as error:
        raise _storage_error(error) from error
    if snapshot is None:
        raise HTTPException(status_code=404, detail="Shared report was not found.")
    try:
        page = (FRONTEND_ROOT / "share.html").read_text(encoding="utf-8")
    except OSError as error:
        raise HTTPException(status_code=500, detail="Shared report page is unavailable.") from error
    return HTMLResponse(
        content=page,
        headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow"},
    )


@app.get("/api/profile")
def read_profile(request: Request):
    try:
        profile = (
            user_storage.get_profile(request.state.user_id)
            if STABLE_SESSION_SECRET
            else None
        )
    except RuntimeError as error:
        raise _storage_error(error) from error
    return {
        "profile": profile or UserProfile().model_dump(),
        "stored": _remote_storage_enabled(),
        "storage_mode": _storage_mode(),
    }


@app.put("/api/profile")
def update_profile(profile: UserProfile, request: Request):
    payload = profile.model_dump()
    if STABLE_SESSION_SECRET:
        try:
            user_storage.put_profile(request.state.user_id, payload)
        except RuntimeError as error:
            raise _storage_error(error) from error
    return {
        "profile": payload,
        "stored": _remote_storage_enabled(),
        "storage_mode": _storage_mode(),
    }


@app.get("/api/reports")
def list_saved_reports(request: Request, saved_only: bool = False):
    try:
        records = (
            user_storage.list_reports(request.state.user_id, saved_only)
            if STABLE_SESSION_SECRET
            else []
        )
    except RuntimeError as error:
        raise _storage_error(error) from error
    return {
        "reports": [
            record
            for record in records
        ],
        "stored": _remote_storage_enabled(),
        "storage_mode": _storage_mode(),
    }


@app.delete("/api/reports")
def clear_saved_reports(request: Request):
    try:
        deleted = (
            user_storage.clear_reports(request.state.user_id)
            if STABLE_SESSION_SECRET
            else 0
        )
    except RuntimeError as error:
        raise _storage_error(error) from error
    return {"deleted": deleted}


@app.get("/api/reports/{report_id}")
def read_saved_report(report_id: str, request: Request):
    try:
        record = (
            user_storage.get_report(request.state.user_id, report_id)
            if STABLE_SESSION_SECRET
            else None
        )
    except RuntimeError as error:
        raise _storage_error(error) from error
    if record is None:
        raise HTTPException(status_code=404, detail="Saved report was not found.")
    return record


@app.put("/api/reports/{report_id}")
def save_report_payload(report_id: str, payload: ReportSaveRequest, request: Request):
    if payload.saved and not request.state.authenticated_user:
        raise HTTPException(status_code=401, detail="Sign in to save reports.")
    if payload.report is None:
        raise HTTPException(status_code=422, detail="A full report payload is required.")
    if not STABLE_SESSION_SECRET:
        return {
            "id": report_id,
            "saved": payload.saved,
            "stored": False,
            "storage_mode": _storage_mode(),
        }
    try:
        record = user_storage.put_report(
            request.state.user_id,
            report_id,
            payload.report,
            payload.saved,
            payload.created_at,
        )
    except RuntimeError as error:
        raise _storage_error(error) from error
    return {
        "id": record["id"],
        "saved": record["saved"],
        "stored": _remote_storage_enabled(),
        "storage_mode": _storage_mode(),
    }


@app.post("/api/reports/{report_id}/save")
def toggle_saved_report(report_id: str, payload: ReportSaveRequest, request: Request):
    if not request.state.authenticated_user:
        raise HTTPException(status_code=401, detail="Sign in to save reports.")
    if not STABLE_SESSION_SECRET:
        return {
            "id": report_id,
            "saved": payload.saved,
            "stored": False,
            "storage_mode": _storage_mode(),
        }
    try:
        record = (
            user_storage.put_report(
                request.state.user_id,
                report_id,
                payload.report,
                payload.saved,
                payload.created_at,
            )
            if payload.saved and payload.report is not None
            else user_storage.set_report_saved(
                request.state.user_id,
                report_id,
                payload.saved,
            )
        )
    except RuntimeError as error:
        raise _storage_error(error) from error
    if record is None:
        raise HTTPException(status_code=404, detail="Saved report was not found.")
    return {
        "id": record["id"],
        "saved": record["saved"],
        "stored": _remote_storage_enabled(),
        "storage_mode": _storage_mode(),
    }


@app.delete("/api/reports/{report_id}")
def remove_saved_report(report_id: str, request: Request):
    try:
        deleted = (
            user_storage.delete_report(request.state.user_id, report_id)
            if STABLE_SESSION_SECRET
            else False
        )
    except RuntimeError as error:
        raise _storage_error(error) from error
    if not deleted:
        raise HTTPException(status_code=404, detail="Saved report was not found.")
    return {"deleted": True}


def supported_upload(content_type: str, filename: str) -> bool:
    filename = filename.lower()
    return (
        content_type in {"image/png", "image/jpeg", "image/webp", "application/pdf", "message/rfc822"}
        or filename.endswith((".pdf", ".eml"))
    )


async def normalize_upload_data(
    data: bytes,
    filename: str,
    content_type: str,
) -> tuple[str, list[str]]:
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File exceeds 10 MB")

    filename = filename.lower()
    if content_type in {"image/png", "image/jpeg", "image/webp"}:
        model = os.getenv("EXTRACT_MODEL")
        if not model:
            raise HTTPException(status_code=500, detail="EXTRACT_MODEL is not configured")
        try:
            text = await gemini_extract_image(data, content_type, model)
            return validate_offer_text(text), []
        except NoJobOfferDetected:
            return "", []

    if content_type == "application/pdf" or filename.endswith(".pdf"):
        try:
            reader = PdfReader(BytesIO(data))
            text = "\n".join(page.extract_text() or "" for page in reader.pages).strip()
        except Exception as error:
            raise HTTPException(status_code=400, detail="Could not read PDF") from error
        if len(text) < 40:
            model = os.getenv("EXTRACT_MODEL")
            if not model:
                raise HTTPException(status_code=500, detail="EXTRACT_MODEL is not configured")
            try:
                text = await gemini_extract_image(data, "application/pdf", model)
                return validate_offer_text(text), []
            except NoJobOfferDetected:
                return "", []
        model = os.getenv("EXTRACT_MODEL")
        if not model:
            raise HTTPException(status_code=500, detail="EXTRACT_MODEL is not configured")
        try:
            return await extract_offer_text_from_document(text, model), []
        except NoJobOfferDetected:
            return "", []

    if filename.endswith(".eml") or content_type == "message/rfc822":
        message = email.message_from_bytes(data, policy=email.policy.default)
        body = message.get_body(preferencelist=("plain", "html"))
        body_text = body.get_content() if body else ""
        model = os.getenv("EXTRACT_MODEL")
        if not model:
            raise HTTPException(status_code=500, detail="EXTRACT_MODEL is not configured")
        try:
            offer_text = await extract_offer_text_from_document(body_text, model)
        except NoJobOfferDetected:
            return "", []
        header_values = {
            "From": str(message.get("From", "")),
            "Reply-To": str(message.get("Reply-To", "")),
            "Received-SPF": str(message.get("Received-SPF", "")),
            "Authentication-Results": str(message.get("Authentication-Results", "")),
        }
        flags = email_header_flags(header_values)
        return (
            f"{offer_text}\nEmail headers: From: {header_values['From']}\nReply-To: {header_values['Reply-To']}",
            flags,
        )

    raise HTTPException(status_code=415, detail="File must be PNG, JPEG, WebP, PDF or .eml")


def not_offer_event() -> dict[str, str]:
    return {
        "type": "not_offer",
        "title": NOT_OFFER_TITLE,
        "message": NOT_OFFER_MESSAGE,
    }


@app.post("/api/analyze-job")
async def analyze_job_post_endpoint(
    request: Request,
    text: str = Form(default=""),
    url: str | None = Form(default=None),
    profile_json: str = Form(default=""),
    file: UploadFile | None = File(default=None),
):
    _enforce_analysis_rate_limit(request)
    if len(text) > MAX_OFFER_TEXT_CHARS:
        raise HTTPException(
            status_code=413,
            detail=f"Job post text must be {MAX_OFFER_TEXT_CHARS:,} characters or fewer.",
        )
    if len(profile_json) > MAX_PROFILE_JSON_CHARS:
        raise HTTPException(status_code=413, detail="Profile data is too large.")

    combined_text = text.strip()
    if file is not None:
        filename = file.filename or ""
        content_type = file.content_type or ""
        if content_type not in {"image/png", "image/jpeg", "image/webp"}:
            raise HTTPException(status_code=415, detail="Screenshot must be PNG, JPEG or WebP.")
        data = await file.read(10 * 1024 * 1024 + 1)
        if len(data) > 10 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="File exceeds 10 MB")
        model = os.getenv("EXTRACT_IMAGE_MODEL", "gemini-2.5-flash")
        extracted_text = (await gemini_extract_image(data, content_type, model)).strip()
        if extracted_text:
            combined_text = f"{combined_text}\n\n{extracted_text}".strip() if combined_text else extracted_text

    if not combined_text and url and url.strip():
        combined_text = url.strip()
    if not combined_text:
        raise HTTPException(status_code=422, detail="Job post text, URL, or screenshot is required.")

    if profile_json.strip():
        try:
            profile = UserProfile.model_validate_json(profile_json).model_dump()
        except ValueError as error:
            raise HTTPException(status_code=422, detail="Profile data is invalid.") from error
    else:
        try:
            profile = (
                user_storage.get_profile(request.state.user_id)
                if STABLE_SESSION_SECRET
                else None
            ) or UserProfile().model_dump()
        except RuntimeError:
            profile = UserProfile().model_dump()

    return await analyze_job_post(combined_text, url=url, profile=profile)


@app.post("/analyze", response_model=AnalyzeResponse, status_code=202)
async def analyze(
    request: Request,
    text: str = Form(default=""),
    company: str | None = Form(default=None),
    recruiter: str | None = Form(default=None),
    role: str | None = Form(default=None),
    url: str | None = Form(default=None),
    domain: str | None = Form(default=None),
    language: Literal["simple_english", "hinglish"] = Form(default="simple_english"),
    gmail_message_id: str | None = Form(default=None),
    profile_json: str = Form(default=""),
    file: UploadFile | None = File(default=None),
):
    client_key = _enforce_analysis_rate_limit(request)
    if len(text) > MAX_OFFER_TEXT_CHARS:
        raise HTTPException(
            status_code=413,
            detail=f"Offer text must be {MAX_OFFER_TEXT_CHARS:,} characters or fewer.",
        )
    if len(profile_json) > MAX_PROFILE_JSON_CHARS:
        raise HTTPException(status_code=413, detail="Profile data is too large.")
    if any(
        value is not None and len(value) > MAX_HINT_FIELD_CHARS
        for value in (company, recruiter, role, url, domain)
    ):
        raise HTTPException(status_code=413, detail="Offer details are too long.")

    _evict_expired_analysis_jobs()
    if len(jobs) >= MAX_PENDING_ANALYSIS_JOBS:
        raise HTTPException(
            status_code=503,
            detail="OfferCheck is busy. Please try again shortly.",
            headers={"Retry-After": "30"},
        )

    file_payload = None
    if file is not None:
        filename = file.filename or ""
        content_type = file.content_type or ""
        if not supported_upload(content_type, filename):
            raise HTTPException(status_code=415, detail="File must be PNG, JPEG, WebP, PDF or .eml")
        data = await file.read(10 * 1024 * 1024 + 1)
        if len(data) > 10 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="File exceeds 10 MB")
        file_payload = {
            "data": data,
            "filename": filename,
            "content_type": content_type,
        }
    if not text.strip() and file_payload is None and not gmail_message_id:
        raise HTTPException(status_code=422, detail="Offer text is required")
    gmail_session_id = None
    if gmail_message_id:
        if file_payload is not None:
            raise HTTPException(status_code=422, detail="Choose either a Gmail message or an uploaded file.")
        gmail_session_id = gmail_session_id_from_request(request)
        if not gmail_session_id:
            raise HTTPException(status_code=401, detail="Connect Gmail again to analyze that message.")

    if profile_json.strip():
        try:
            profile = UserProfile.model_validate_json(profile_json).model_dump()
        except ValueError as error:
            raise HTTPException(status_code=422, detail="Profile data is invalid.") from error
    else:
        try:
            profile = (
                user_storage.get_profile(request.state.user_id)
                if STABLE_SESSION_SECRET
                else None
            ) or UserProfile().model_dump()
        except RuntimeError:
            profile = UserProfile().model_dump()

    _evict_expired_analysis_jobs()
    if len(jobs) >= MAX_PENDING_ANALYSIS_JOBS:
        raise HTTPException(
            status_code=503,
            detail="OfferCheck is busy. Please try again shortly.",
            headers={"Retry-After": "30"},
        )
    job_id = uuid.uuid4().hex
    jobs[job_id] = {
        "created_at": time.monotonic(),
        "client_key": client_key,
        "text": text,
        "hints": {
            "company": company,
            "recruiter": recruiter,
            "role": role,
            "url": url,
            "domain": domain,
        },
        "file": file_payload,
        "language": language,
        "gmail_message_id": gmail_message_id,
        "gmail_session_id": gmail_session_id,
        "profile": profile,
    }
    return AnalyzeResponse(job_id=job_id)


@app.get("/stream/{job_id}")
async def stream(job_id: str):
    _evict_expired_analysis_jobs()
    job = jobs.get(job_id)
    if job is None:
        async def unknown_job():
            yield (
                'data: {"type":"error","message":"Analysis job is unavailable on this worker '
                'or has expired. Retry the analysis; jobs are currently process-local."}\n\n'
            )
        return StreamingResponse(
            unknown_job(),
            media_type="text/event-stream",
            headers=SSE_HEADERS,
        )

    async def events():
        def encode(event: dict) -> str:
            return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

        try:
            has_file = job["file"] is not None
            yield encode({
                "type": "step",
                "id": "reading",
                "label": "Extracting text from attachment" if has_file else "Reading the offer",
                "status": "running",
                "query": "",
            })
            offer_text = job["text"]
            file_flags: list[str] = []
            email_metadata: dict[str, str] = {}
            if job["gmail_message_id"]:
                offer_text, gmail_flags = await load_gmail_offer_text(
                    job["gmail_session_id"],
                    job["gmail_message_id"],
                    email_metadata,
                )
                file_flags.extend(gmail_flags)
            if has_file:
                upload = job["file"]
                offer_text, file_flags = await normalize_upload_data(
                    upload["data"],
                    upload["filename"],
                    upload["content_type"],
                )
            if not offer_text.strip():
                yield encode({
                    "type": "step",
                    "id": "reading",
                    "label": "No offer text detected",
                    "status": "done",
                    "query": "",
                })
                yield encode(not_offer_event())
                return
            if len(offer_text) > MAX_OFFER_TEXT_CHARS:
                raise HTTPException(
                    status_code=413,
                    detail=f"Extracted offer text must be {MAX_OFFER_TEXT_CHARS:,} characters or fewer.",
                )
            yield encode({
                "type": "step",
                "id": "reading",
                "label": (
                    "Text extracted from attachment" if has_file
                    else "Reading the offer"
                ),
                "status": "done",
                "query": "",
            })
            yield encode({
                "type": "step",
                "id": "offer_filter",
                "label": "Checking whether this is a job or work offer",
                "status": "running",
                "query": "",
            })
            classification = await classify_gmail_candidates([{
                "id": "analysis-input",
                "subject": "",
                "body": offer_text,
                "attachment_names": (
                    [job["file"]["filename"]]
                    if has_file and job["file"]["filename"]
                    else []
                ),
            }])
            is_offer = classification.get("analysis-input", {}).get("is_offer") is True
            yield encode({
                "type": "step",
                "id": "offer_filter",
                "label": "Offer check complete",
                "status": "done",
                "query": "",
            })
            if not is_offer:
                yield encode(not_offer_event())
                return

            yield encode({
                "type": "step",
                "id": "reading",
                "label": "Extracting offer details",
                "status": "running",
                "query": "",
            })
            offer, used_demo_fallback = await extract_offer(offer_text, job["hints"])
            yield encode({
                "type": "step",
                "id": "reading",
                "label": "Using cached demo details" if used_demo_fallback else "Offer details extracted",
                "status": "done",
                "query": "",
            })

            progress_queue: asyncio.Queue[dict] = asyncio.Queue()

            async def report_progress(event: dict) -> None:
                await progress_queue.put(event)

            investigation = asyncio.create_task(investigate(
                offer.company,
                offer.role,
                offer.website_url,
                offer.company_domain,
                report_progress,
                recruiter=offer.recruiter,
                email_domain=offer.email_domain,
                pay=offer.pay,
                fee_asked=offer.fee_asked,
                urgency=offer.urgency,
                payment_channel=offer.payment_channel,
                fee_amount=offer.fee_amount,
            ))
            while not investigation.done() or not progress_queue.empty():
                try:
                    event = await asyncio.wait_for(progress_queue.get(), timeout=0.25)
                    yield encode(event)
                except asyncio.TimeoutError:
                    continue
            groups = await investigation

            evidence = process_evidence(groups, offer)
            findings, flags, verdict = build_findings(offer, evidence, offer_text)
            rule_flags = list(flags)
            flags.extend(file_flags)
            yield encode({
                "type": "step",
                "id": "writing",
                "label": "Writing your result",
                "status": "running",
                "query": "",
            })
            report = await compose_report(
                offer,
                evidence,
                findings,
                flags,
                verdict,
                job["language"],
                offer_text,
            )
            report["evidence_mode"] = "live"
            report["demo_fallback"] = used_demo_fallback
            relevance = score_relevance(job["profile"], offer.role, offer_text)
            report.update(relevance)
            report["red_flags"] = red_flag_details(rule_flags, offer, findings)
            report["do_this"] = dynamic_actions(
                offer,
                findings,
                flags,
                verdict,
                job["profile"],
                relevance,
            )
            report["profile_snapshot"] = {
                field: job["profile"].get(field, [])
                for field in ("target_roles", "key_skills", "preferred_locations")
            }
            report["profile_snapshot"]["work_mode"] = job["profile"].get("work_mode", "")
            if email_metadata:
                report["email_metadata"] = email_metadata
                report["email_checks"] = file_flags
            yield encode({
                "type": "step",
                "id": "writing",
                "label": "Writing your result",
                "status": "done",
                "query": "",
            })
            yield encode({"type": "report", **report, "offer_text": offer_text})
        except (HTTPException, RuntimeError, ValueError, httpx.HTTPError) as error:
            if isinstance(error, HTTPException):
                message = error.detail
            elif isinstance(error, httpx.HTTPStatusError):
                provider = {
                    "ydc-index.io": "You.com",
                    "api.groq.com": "Groq",
                }.get(error.request.url.host, "Gemini")
                message = f"{provider} returned HTTP {error.response.status_code}."
            elif isinstance(error, httpx.HTTPError):
                message = "A search or model service could not be reached. Please try again."
            else:
                message = str(error)
            yield encode({"type": "error", "message": message})
        finally:
            jobs.pop(job_id, None)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


app.mount("/", StaticFiles(directory=FRONTEND_ROOT, html=True), name="frontend")
