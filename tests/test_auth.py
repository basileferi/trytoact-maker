import stat
import time

import pytest

from trytoact_maker.web.auth import AuthError, LoginLimiter, SessionStore, UserStore


def test_users_are_hashed_and_file_is_private(tmp_path):
    store = UserStore(tmp_path / "users.json")
    store.set_password("alice", "correct horse battery", create=True)
    content = (tmp_path / "users.json").read_text()
    assert "correct horse" not in content
    assert "$argon2id$" in content
    assert stat.S_IMODE((tmp_path / "users.json").stat().st_mode) == 0o600
    assert store.verify("alice", "correct horse battery")
    assert not store.verify("alice", "wrong password!!")
    assert not store.verify("nobody", "correct horse battery")


@pytest.mark.parametrize("name", ["ab", "Alice", "a" * 33, "../x", "alice bob", "-alice", ""])
def test_username_rules(tmp_path, name):
    with pytest.raises(AuthError):
        UserStore(tmp_path / "u.json").set_password(name, "long enough password", create=True)


@pytest.mark.parametrize("password", ["short", "x" * 129])
def test_password_rules(tmp_path, password):
    with pytest.raises(AuthError):
        UserStore(tmp_path / "u.json").set_password("alice", password, create=True)


def test_duplicate_and_missing_accounts(tmp_path):
    store = UserStore(tmp_path / "u.json")
    store.set_password("alice", "long enough password", create=True)
    with pytest.raises(AuthError):
        store.set_password("alice", "long enough password", create=True)
    with pytest.raises(AuthError):
        store.remove("bob")


def test_sessions_expire_and_are_random():
    sessions = SessionStore(idle_seconds=60, max_seconds=3600)
    t1, t2 = sessions.create("alice"), sessions.create("alice")
    assert t1 != t2 and len(t1) >= 43
    assert sessions.get(t1).username == "alice"
    sessions.get(t1).last_seen = time.time() - 120
    assert sessions.get(t1) is None
    sessions.delete(t2)
    assert sessions.get(t2) is None
    assert sessions.get(None) is None
    assert sessions.get("x" * 500) is None


def test_session_limit_per_user():
    sessions = SessionStore(idle_seconds=60, max_seconds=3600, max_per_user=3)
    tokens = [sessions.create("alice") for _ in range(5)]
    assert sum(sessions.get(t) is not None for t in tokens) == 3


def test_login_limiter_by_user_and_ip():
    limiter = LoginLimiter(max_failures=3, window_seconds=60)
    for _ in range(3):
        limiter.failure("alice", "1.2.3.4")
    assert limiter.blocked("alice", "5.6.7.8")
    assert not limiter.blocked("bob", "5.6.7.8")
    for i in range(12):
        limiter.failure(f"user{i}", "9.9.9.9")
    assert limiter.blocked("someone", "9.9.9.9")
