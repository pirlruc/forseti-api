"""User, session, and interactive login service operations."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from forseti.auth.passwords import hash_password, password_matches
from forseti.auth.throttle import LoginThrottle
from forseti.auth.tokens import new_token, token_hash
from forseti.models import LoginAttempt, SessionRow, User
from forseti.settings import Settings

_ATTEMPT_RETENTION = timedelta(days=90)


class UserView(BaseModel):
    """Public representation of an authenticated user."""

    id: str
    username: str
    display_name: str


def utc_now() -> datetime:
    """Return the current timezone-aware UTC timestamp.

    Returns:
        Current datetime in UTC.
    """
    return datetime.now(UTC)


def view_of(user: User) -> UserView:
    """Convert a User ORM model into a safe UserView.

    Args:
        user: Persisted User row.

    Returns:
        Public UserView without password hash.
    """
    return UserView(
        id=str(user.id),
        username=user.username,
        display_name=user.display_name,
    )


def find_user(db: Session, username: str) -> User | None:
    """Look up a user by exact username.

    Args:
        db: Active database session.
        username: Account username.

    Returns:
        Matching User row or None.
    """
    return db.scalar(select(User).where(User.username == username))


def create_user(
    db: Session,
    *,
    username: str,
    display_name: str,
    password: str,
    now: datetime | None = None,
) -> UserView:
    """Create a new local user with an Argon2id password hash.

    Args:
        db: Active database session.
        username: Unique login username.
        display_name: Human display name.
        password: Plaintext password (min 12 chars).
        now: Optional timestamp override.

    Returns:
        Public UserView of the newly created user.
    """
    user = User(
        id=uuid4(),
        username=username,
        display_name=display_name,
        password_hash=hash_password(password),
        disabled_at=None,
        created_at=now or utc_now(),
    )
    db.add(user)
    db.commit()
    return view_of(user)


def open_session(
    db: Session,
    settings: Settings,
    user: User,
    now: datetime,
) -> tuple[str, str]:
    """Persist a new session and return raw session and CSRF tokens.

    Args:
        db: Active database session.
        settings: Runtime settings holding session_secret and TTL.
        user: Authenticated user row.
        now: Current UTC timestamp.

    Returns:
        Tuple of `(raw_session_token, raw_csrf_token)`.
    """
    raw_session = new_token()
    raw_csrf = new_token()
    expires = now + timedelta(hours=settings.session_ttl_hours)
    db.add(
        SessionRow(
            token_hash=token_hash(settings.session_secret, raw_session),
            user_id=user.id,
            csrf_hash=token_hash(settings.session_secret, raw_csrf),
            expires_at=expires,
            last_seen_at=now,
        )
    )
    db.commit()
    return raw_session, raw_csrf


def resolve_user(
    db: Session,
    settings: Settings,
    raw_token: str,
    now: datetime,
) -> tuple[UserView, bytes] | None:
    """Resolve an active session token into user view and CSRF digest.

    Args:
        db: Active database session.
        settings: Runtime settings.
        raw_token: Raw session cookie value.
        now: Current UTC timestamp.

    Returns:
        Tuple of `(UserView, csrf_hash)` when valid, otherwise None.
    """
    digest = token_hash(settings.session_secret, raw_token)
    row = db.get(SessionRow, digest)
    if row is None or row.expires_at <= now:
        return None
    user = db.get(User, row.user_id)
    if user is None or user.disabled_at is not None:
        return None
    csrf_hash = row.csrf_hash
    row.last_seen_at = now
    db.commit()
    return view_of(user), csrf_hash


def drop_session(db: Session, settings: Settings, raw_token: str) -> None:
    """Revoke a session by raw token.

    Args:
        db: Active database session.
        settings: Runtime settings.
        raw_token: Raw session cookie value.
    """
    digest = token_hash(settings.session_secret, raw_token)
    db.execute(delete(SessionRow).where(SessionRow.token_hash == digest))
    db.commit()


@dataclass(frozen=True)
class LoginDeps:
    """Dependencies required to process a sign-in attempt."""

    settings: Settings
    throttle: LoginThrottle
    now: Callable[[], datetime]


def _purge_expired_rows(db: Session, now: datetime) -> None:
    """Delete expired sessions and sign-in audit rows past retention.

    Args:
        db: Active database session (caller commits).
        now: Current UTC timestamp.
    """
    db.execute(delete(SessionRow).where(SessionRow.expires_at <= now))
    db.execute(delete(LoginAttempt).where(LoginAttempt.attempted_at < now - _ATTEMPT_RETENTION))


def _record_attempt(
    db: Session,
    *,
    username: str,
    ip: str,
    succeeded: bool,
    attempted_at: datetime,
) -> None:
    """Persist an audit row in login_attempts and drop expired rows.

    Args:
        db: Active database session.
        username: Submitted username.
        ip: Client IP address.
        succeeded: Whether authentication succeeded.
        attempted_at: UTC timestamp of attempt.
    """
    db.add(
        LoginAttempt(
            username=username,
            ip_address=ip,
            succeeded=succeeded,
            attempted_at=attempted_at,
        )
    )
    _purge_expired_rows(db, attempted_at)
    db.commit()


def _handle_bad_credentials(
    db: Session,
    deps: LoginDeps,
    *,
    username: str,
    ip: str,
) -> str:
    """Record a failed login attempt and apply lockout policy.

    Args:
        db: Active database session.
        deps: Login dependencies.
        username: Submitted username.
        ip: Client IP address.

    Returns:
        Error code (`locked` or `invalid_credentials`).
    """
    _record_attempt(db, username=username, ip=ip, succeeded=False, attempted_at=deps.now())
    if deps.throttle.record_failure(username) is not None:
        return "locked"
    return "invalid_credentials"


def attempt_login(
    db: Session,
    deps: LoginDeps,
    *,
    username: str,
    password: str,
    ip: str,
) -> tuple[UserView, str, str] | str:
    """Authenticate a username/password pair with throttle and audit logging.

    Args:
        db: Active database session.
        deps: Settings, throttle, and clock.
        username: Submitted username.
        password: Submitted plaintext password.
        ip: Resolved client IP address.

    Returns:
        `(UserView, session_token, csrf_token)` on success, or error code string.
    """
    now = deps.now()
    # Unknown usernames lock too, so the response never reveals which accounts exist.
    if deps.throttle.locked_until(username) is not None:
        return "locked"
    if deps.throttle.ip_blocked(ip):
        return "rate_limited"
    user = find_user(db, username)
    stored = None if user is None else user.password_hash
    matched = password_matches(stored, password)
    if user is None or not matched:
        return _handle_bad_credentials(db, deps, username=username, ip=ip)
    if user.disabled_at is not None:
        _record_attempt(db, username=username, ip=ip, succeeded=False, attempted_at=now)
        return "disabled"
    deps.throttle.clear(user.username)
    _record_attempt(db, username=username, ip=ip, succeeded=True, attempted_at=now)
    raw_session, raw_csrf = open_session(db, deps.settings, user, now)
    return view_of(user), raw_session, raw_csrf
