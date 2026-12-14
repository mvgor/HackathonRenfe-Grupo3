"""Autenticación y autorización: scrypt, sesión en cookie firmada, token de servicio, RBAC.

Deny by default: cada ruta declara explícitamente los roles permitidos.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from dataclasses import dataclass
from pathlib import Path

from fastapi import Depends, Request
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.clock import Clock, DemoClock, SystemClock
from app.config import Settings, get_settings
from app.db.models import User
from app.db.session import get_session
from app.domain.enums import Mode, Role

log = logging.getLogger("crm.auth")

SESSION_COOKIE = "crm_session"
SESSION_MAX_AGE = 8 * 3600
def login_file() -> Path:
    """Un archivo por modo, para que demo y live no se pisen las credenciales."""
    return Path(f"var/{get_settings().mode.value.lower()}_login.txt")
_RANDOM_SECRET = secrets.token_urlsafe(32)

# Grupos de roles por tipo de acción.
READ = (Role.ADMIN, Role.OPERATOR, Role.VIEWER, Role.AGENT_SERVICE)
WRITE = (Role.ADMIN, Role.OPERATOR)
AGENT = (Role.AGENT_SERVICE, Role.ADMIN)
RESULT = (Role.AGENT_SERVICE, Role.ADMIN, Role.OPERATOR)
ADMIN = (Role.ADMIN,)


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        self.status, self.code, self.message = status, code, message


class LoginRequired(Exception):
    pass


@dataclass
class Principal:
    username: str
    role: Role
    via: str  # "session" | "token"
    csrf: str = ""

    @property
    def actor(self) -> str:
        return f"{self.role.value}:{self.username}"

    @property
    def sees_phone(self) -> bool:
        return self.role in (Role.ADMIN, Role.OPERATOR)


# --- Contraseñas -------------------------------------------------------------
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt$16384$8$1${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        calc = hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=32
        )
        return hmac.compare_digest(calc.hex(), digest)
    except (ValueError, TypeError):
        return False


def _token_hash(token: str) -> str:
    return "sha256$" + hashlib.sha256(token.encode()).hexdigest()


def ensure_users(session: Session) -> None:
    """Si no hay usuarios, crea `demo` (admin) y un token de servicio aleatorio."""
    if session.scalar(select(func.count()).select_from(User)):
        return
    # Demo (datos sintéticos, sin red): acceso fijo demo/demo. En live, contraseña aleatoria.
    password = "demo" if get_settings().mode is Mode.DEMO else secrets.token_urlsafe(12)
    token = "crm_" + secrets.token_urlsafe(32)
    session.add(User(username="demo", password_hash=hash_password(password), role=Role.ADMIN))
    session.add(
        User(username="agent-service", password_hash=_token_hash(token), role=Role.AGENT_SERVICE)
    )
    session.flush()
    path = login_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"usuario: demo\ncontrasena: {password}\ntoken_servicio_agente: {token}\n",
        encoding="utf-8",
    )
    log.warning("Credenciales demo generadas y guardadas en %s", path)


def authenticate(session: Session, username: str, password: str) -> User | None:
    user = session.scalar(select(User).where(User.username == username))
    if user is None or not user.is_active or user.role == Role.AGENT_SERVICE:
        verify_password(password, "scrypt$16384$8$1$00$00")  # coste constante aproximado
        return None
    return user if verify_password(password, user.password_hash) else None


# --- Sesión firmada ----------------------------------------------------------
def _serializer(salt: str = "session") -> URLSafeTimedSerializer:
    secret = get_settings().auth_secret or _RANDOM_SECRET
    return URLSafeTimedSerializer(secret, salt=salt)


def make_session_cookie(username: str) -> tuple[str, str]:
    csrf = secrets.token_urlsafe(24)
    return _serializer().dumps({"u": username, "c": csrf}), csrf


def read_session_cookie(value: str | None) -> dict | None:
    if not value:
        return None
    try:
        return _serializer().loads(value, max_age=SESSION_MAX_AGE)
    except BadSignature:
        return None


def make_flash(text: str, level: str) -> str:
    return _serializer("flash").dumps({"t": text, "l": level})


def read_flash(value: str | None) -> dict | None:
    if not value:
        return None
    try:
        return _serializer("flash").loads(value, max_age=300)
    except BadSignature:
        return None


# --- Resolución del principal -----------------------------------------------
def principal_from_request(request: Request, session: Session, allow_token: bool) -> Principal | None:
    if allow_token:
        header = request.headers.get("authorization", "")
        if header.lower().startswith("bearer "):
            token = header[7:].strip()
            user = session.scalar(
                select(User).where(
                    User.password_hash == _token_hash(token), User.role == Role.AGENT_SERVICE
                )
            )
            if user is not None and user.is_active:
                return Principal(user.username, user.role, "token")
            return None
    data = read_session_cookie(request.cookies.get(SESSION_COOKIE))
    if not data:
        return None
    user = session.scalar(select(User).where(User.username == data.get("u")))
    if user is None or not user.is_active or user.role == Role.AGENT_SERVICE:
        return None
    return Principal(user.username, user.role, "session", csrf=data.get("c", ""))


def api_roles(*roles: Role):
    """Dependencia de API: 401 sin credenciales, 403 si el rol no está permitido."""

    def dep(request: Request, session: Session = Depends(get_session)) -> Principal:
        principal = principal_from_request(request, session, allow_token=True)
        if principal is None:
            raise ApiError(401, "unauthenticated", "Se requieren credenciales válidas")
        if principal.role not in roles:
            raise ApiError(403, "forbidden", "El rol no permite esta operación")
        request.state.principal = principal
        return principal

    return dep


def web_roles(*roles: Role):
    def dep(request: Request, session: Session = Depends(get_session)) -> Principal:
        principal = principal_from_request(request, session, allow_token=False)
        if principal is None:
            raise LoginRequired()
        if principal.role not in roles:
            raise ApiError(403, "forbidden", "Tu rol no permite esta operación")
        request.state.principal = principal
        return principal

    return dep


async def csrf_protect(request: Request) -> None:
    """Valida el token CSRF de formularios POST contra el de la sesión."""
    principal: Principal | None = getattr(request.state, "principal", None)
    form = await request.form()
    sent = str(form.get("csrf", ""))
    if principal is None or not principal.csrf or not hmac.compare_digest(sent, principal.csrf):
        raise ApiError(403, "csrf", "Token CSRF no válido; recarga la página e inténtalo de nuevo")


# --- Reloj y ajustes por petición -------------------------------------------
def get_clock(session: Session = Depends(get_session)) -> Clock:
    return DemoClock(session) if get_settings().mode is Mode.DEMO else SystemClock()


def settings_dep() -> Settings:
    return get_settings()


def mask_phone(phone: str | None) -> str | None:
    if not phone:
        return None
    return "•" * max(len(phone) - 2, 0) + phone[-2:]
