"""Authentication & user management endpoints."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import User, UserSettings
from app.security import auth
from app.security.crypto import decrypt, encrypt
from app.services.state import audit

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)
    mfa_code: str | None = Field(default=None, max_length=8)


class UserOut(BaseModel):
    id: str
    email: str
    role: str
    mfa_enabled: bool
    language: str = "en"
    timezone: str = "UTC"


def user_out(u: User) -> UserOut:
    st = u.settings
    return UserOut(id=u.id, email=u.email, role=u.role, mfa_enabled=u.mfa_enabled,
                   language=st.language if st else "en", timezone=st.timezone if st else "UTC")


def _set_cookies(resp: Response, token: str) -> str:
    s = get_settings()
    csrf = auth.new_csrf_token()
    max_age = s.access_token_minutes * 60
    resp.set_cookie(auth.SESSION_COOKIE, token, max_age=max_age, httponly=True, secure=s.cookie_secure, samesite="strict", path="/")
    resp.set_cookie(auth.CSRF_COOKIE, csrf, max_age=max_age, httponly=False, secure=s.cookie_secure, samesite="strict", path="/")
    return csrf


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    now = datetime.now(UTC)
    ip = request.client.host if request.client else None
    if user and user.locked_until and user.locked_until.replace(tzinfo=user.locked_until.tzinfo or UTC) > now:
        raise HTTPException(423, "account temporarily locked after repeated failures")
    if not user or not user.is_active or not auth.verify_password(body.password, user.password_hash):
        if user:
            user.failed_logins += 1
            if user.failed_logins >= 5:
                user.locked_until = now + timedelta(minutes=15)
                user.failed_logins = 0
            db.commit()
        audit("auth.login_failed", user.id if user else None, body.email, ip=ip)
        raise HTTPException(401, "invalid credentials")
    if user.mfa_enabled:
        if not body.mfa_code:
            raise HTTPException(401, "mfa_required")
        if not auth.verify_totp(decrypt(user.mfa_secret_enc), body.mfa_code):
            audit("auth.mfa_failed", user.id, ip=ip)
            raise HTTPException(401, "invalid MFA code")
    user.failed_logins, user.last_login_at = 0, now
    db.commit()
    csrf = _set_cookies(response, auth.create_session_token(user))
    audit("auth.login", user.id, ip=ip)
    return {"user": user_out(user), "csrf_token": csrf}


@router.post("/logout")
def logout(response: Response, user: User = Depends(auth.get_current_user), db: Session = Depends(get_db)):
    user.session_version += 1  # revoke all sessions
    db.commit()
    response.delete_cookie(auth.SESSION_COOKIE, path="/")
    response.delete_cookie(auth.CSRF_COOKIE, path="/")
    audit("auth.logout", user.id)
    return {"ok": True}


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(auth.get_current_user)):
    return user_out(user)


class PrefsIn(BaseModel):
    language: str = Field(pattern="^(en|ar)$")
    timezone: str = Field(max_length=64)


@router.put("/me/preferences", response_model=UserOut)
def prefs(body: PrefsIn, user: User = Depends(auth.get_current_user), db: Session = Depends(get_db)):
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    try:
        ZoneInfo(body.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(422, "unknown timezone") from None
    u = db.get(User, user.id)
    if not u.settings:
        u.settings = UserSettings(user_id=u.id)
    u.settings.language, u.settings.timezone = body.language, body.timezone
    db.commit()
    return user_out(u)


class PasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=12, max_length=256)


@router.post("/password")
def change_password(body: PasswordIn, response: Response, user: User = Depends(auth.get_current_user), db: Session = Depends(get_db)):
    u = db.get(User, user.id)
    if not auth.verify_password(body.current_password, u.password_hash):
        raise HTTPException(401, "current password incorrect")
    problems = auth.validate_password_strength(body.new_password)
    if problems:
        raise HTTPException(422, "password needs " + ", ".join(problems))
    u.password_hash = auth.hash_password(body.new_password)
    u.session_version += 1
    db.commit()
    _set_cookies(response, auth.create_session_token(u))
    audit("auth.password_changed", u.id)
    return {"ok": True}


@router.post("/mfa/setup")
def mfa_setup(user: User = Depends(auth.get_current_user), db: Session = Depends(get_db)):
    import pyotp

    secret = auth.new_totp_secret()
    u = db.get(User, user.id)
    u.mfa_secret_enc = encrypt(secret)
    u.mfa_enabled = False
    db.commit()
    uri = pyotp.TOTP(secret).provisioning_uri(name=u.email, issuer_name="Aegis Trading")
    return {"otpauth_uri": uri, "secret": secret}


class CodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=8)


@router.post("/mfa/enable")
def mfa_enable(body: CodeIn, user: User = Depends(auth.get_current_user), db: Session = Depends(get_db)):
    u = db.get(User, user.id)
    if not u.mfa_secret_enc or not auth.verify_totp(decrypt(u.mfa_secret_enc), body.code):
        raise HTTPException(400, "invalid code")
    u.mfa_enabled = True
    db.commit()
    audit("auth.mfa_enabled", u.id)
    return {"ok": True}


class NewUserIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=256)
    role: str = Field(pattern="^(admin|trader|viewer)$")


@router.get("/users", response_model=list[UserOut])
def list_users(_: User = Depends(auth.require_role("admin")), db: Session = Depends(get_db)):
    return [user_out(u) for u in db.scalars(select(User).order_by(User.created_at))]


@router.post("/users", response_model=UserOut)
def create_user(body: NewUserIn, admin: User = Depends(auth.require_role("admin")), db: Session = Depends(get_db)):
    if db.scalar(select(User).where(User.email == body.email.lower())):
        raise HTTPException(409, "user exists")
    problems = auth.validate_password_strength(body.password)
    if problems:
        raise HTTPException(422, "password needs " + ", ".join(problems))
    u = User(email=body.email.lower(), password_hash=auth.hash_password(body.password), role=body.role)
    u.settings = UserSettings()
    db.add(u)
    db.commit()
    audit("user.create", admin.id, u.email, {"role": body.role})
    return user_out(u)
