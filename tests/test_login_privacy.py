"""Login responses must not reveal which usernames exist, and state must not grow."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import Engine, select

from forseti.auth.service import LoginDeps, attempt_login, create_user, open_session
from forseti.auth.throttle import LoginThrottle
from forseti.db import make_session_factory
from forseti.models import LoginAttempt, SessionRow, User
from tests.conftest import build_test_settings


def test_known_and_unknown_users_lock_identically(clean_db: Engine, tmp_path: Path) -> None:
    """Both accounts give the same response sequence for repeated bad passwords."""
    now = datetime(2026, 12, 20, tzinfo=UTC)
    deps = LoginDeps(
        settings=build_test_settings(tmp_path),
        throttle=LoginThrottle(lambda: now),
        now=lambda: now,
    )
    with make_session_factory(clean_db)() as db:
        create_user(db, username="alice", display_name="A", password="alice-password-123")
        answers = {
            name: [
                attempt_login(db, deps, username=name, password="bad", ip=f"{name}-{n}")
                for n in range(7)
            ]
            for name in ("alice", "ghost")
        }
    assert answers["alice"] == answers["ghost"]
    assert answers["ghost"][-1] == "locked"


def test_forgotten_usernames_are_evicted() -> None:
    """Old failure records are dropped, and a flood of names stays bounded."""
    clock = [datetime(2026, 12, 20, tzinfo=UTC)]
    throttle = LoginThrottle(lambda: clock[0])
    for idx in range(1500):
        throttle.record_failure(f"old-{idx}")
    clock[0] += timedelta(days=2)
    throttle.record_failure("fresh")
    assert throttle.tracked_accounts() == 1
    for idx in range(12_000):
        throttle.record_failure(f"flood-{idx}")
    assert throttle.tracked_accounts() <= 10_000


def test_login_purges_expired_sessions_and_old_attempts(clean_db: Engine, tmp_path: Path) -> None:
    """A sign-in removes dead sessions and audit rows past retention."""
    now = datetime(2026, 12, 20, tzinfo=UTC)
    settings = build_test_settings(tmp_path)
    deps = LoginDeps(settings=settings, throttle=LoginThrottle(lambda: now), now=lambda: now)
    with make_session_factory(clean_db)() as db:
        create_user(db, username="alice", display_name="A", password="alice-password-123")
        user = db.scalar(select(User))
        assert user is not None
        open_session(db, settings, user, now - timedelta(days=9))
        for age in (400, 1):
            db.add(
                LoginAttempt(
                    username=f"age-{age}",
                    ip_address="192.0.2.1",
                    succeeded=False,
                    attempted_at=now - timedelta(days=age),
                )
            )
        db.commit()
        attempt_login(db, deps, username="alice", password="alice-password-123", ip="192.0.2.9")
        assert len(db.scalars(select(SessionRow)).all()) == 1
        assert set(db.scalars(select(LoginAttempt.username)).all()) == {"age-1", "alice"}
