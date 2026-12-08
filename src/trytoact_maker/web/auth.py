"""Comptes, sessions et limitation des tentatives de connexion.

- Mots de passe hachés avec Argon2id (argon2-cffi), jamais stockés en clair.
- Pas d'inscription : les comptes sont créés en ligne de commande sur le serveur.
- Sessions côté serveur : le cookie ne contient qu'un jeton aléatoire de 256 bits,
  stocké haché. Un compte supprimé ou un mot de passe changé invalide ses sessions.
- Les échecs de connexion sont limités par compte et par adresse IP.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

USERNAME_RE = re.compile(r"[a-z0-9][a-z0-9._-]{2,31}")
PASSWORD_MIN = 12
PASSWORD_MAX = 128

_hasher = PasswordHasher()  # Argon2id, paramètres recommandés par la RFC 9106
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(32))
_hash_slots = threading.BoundedSemaphore(2)  # chaque vérification utilise ~64 Mio de RAM


class AuthError(ValueError):
    pass


def check_username(username: str) -> str:
    if not isinstance(username, str) or not USERNAME_RE.fullmatch(username):
        raise AuthError("Nom d'utilisateur invalide : 3 à 32 caractères parmi a-z, 0-9, « . », « _ », « - ».")
    return username


def check_password(password: str) -> str:
    if not isinstance(password, str) or not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
        raise AuthError(f"Le mot de passe doit faire entre {PASSWORD_MIN} et {PASSWORD_MAX} caractères.")
    return password


class UserStore:
    """Fichier JSON {username: {"hash": ..., "changed": timestamp}}, permissions 600."""

    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        self._users: dict[str, dict] = {}
        self._mtime: float | None = None

    def _load(self) -> dict[str, dict]:
        try:
            mtime = self.path.stat().st_mtime
        except FileNotFoundError:
            self._users, self._mtime = {}, None
            return self._users
        if mtime != self._mtime:
            with self.path.open(encoding="utf-8") as f:
                data = json.load(f)
            self._users = {k: v for k, v in data.items() if USERNAME_RE.fullmatch(k)}
            self._mtime = mtime
        return self._users

    def _save(self, users: dict[str, dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(users, f, indent=2, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(self.path)
        self._mtime = None

    def get(self, username: str) -> dict | None:
        with self._lock:
            return self._load().get(username)

    def list(self) -> list[str]:
        with self._lock:
            return sorted(self._load())

    def set_password(self, username: str, password: str, *, create: bool) -> None:
        check_username(username)
        check_password(password)
        with self._lock:
            users = dict(self._load())
            if create and username in users:
                raise AuthError("Ce compte existe déjà.")
            if not create and username not in users:
                raise AuthError("Compte introuvable.")
            users[username] = {"hash": _hasher.hash(password), "changed": time.time()}
            self._save(users)

    def remove(self, username: str) -> None:
        with self._lock:
            users = dict(self._load())
            if users.pop(username, None) is None:
                raise AuthError("Compte introuvable.")
            self._save(users)

    def verify(self, username: str, password: str) -> bool:
        """Vérifie les identifiants en temps à peu près constant, que le compte existe ou non."""
        if not isinstance(password, str) or len(password) > PASSWORD_MAX:
            return False
        user = self.get(username) if isinstance(username, str) else None
        with _hash_slots:
            try:
                _hasher.verify(user["hash"] if user else _DUMMY_HASH, password)
            except (VerifyMismatchError, VerificationError, InvalidHashError):
                return False
        if user is None:
            return False
        if _hasher.check_needs_rehash(user["hash"]):
            with contextlib.suppress(AuthError):
                self.set_password(username, password, create=False)
        return True


@dataclass
class Session:
    username: str
    created: float
    last_seen: float


class SessionStore:
    def __init__(self, idle_seconds: int, max_seconds: int, max_per_user: int = 10):
        self.idle = idle_seconds
        self.max = max_seconds
        self.max_per_user = max_per_user
        self._sessions: dict[str, Session] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _key(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def create(self, username: str) -> str:
        token = secrets.token_urlsafe(32)
        now = time.time()
        with self._lock:
            self._purge(now)
            mine = sorted(
                ((k, s) for k, s in self._sessions.items() if s.username == username),
                key=lambda kv: kv[1].last_seen,
            )
            for k, _ in mine[: max(0, len(mine) - self.max_per_user + 1)]:
                del self._sessions[k]
            self._sessions[self._key(token)] = Session(username, now, now)
        return token

    def get(self, token: str | None) -> Session | None:
        if not token or len(token) > 100:
            return None
        now = time.time()
        with self._lock:
            key = self._key(token)
            s = self._sessions.get(key)
            if s is None:
                return None
            if now - s.last_seen > self.idle or now - s.created > self.max:
                del self._sessions[key]
                return None
            s.last_seen = now
            return s

    def delete(self, token: str | None) -> None:
        if token:
            with self._lock:
                self._sessions.pop(self._key(token), None)

    def _purge(self, now: float) -> None:
        expired = [
            k
            for k, s in self._sessions.items()
            if now - s.last_seen > self.idle or now - s.created > self.max
        ]
        for k in expired:
            del self._sessions[k]


class LoginLimiter:
    """Bloque un compte après N échecs, et une adresse IP après 4×N échecs, sur une fenêtre glissante."""

    def __init__(self, max_failures: int, window_seconds: int):
        self.max_user = max_failures
        self.max_ip = max_failures * 4
        self.window = window_seconds
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> list[float]:
        times = [t for t in self._fails.get(key, []) if now - t < self.window]
        if times:
            self._fails[key] = times
        else:
            self._fails.pop(key, None)
        return times

    def blocked(self, username: str, ip: str) -> bool:
        now = time.time()
        with self._lock:
            return (
                len(self._recent(f"u:{username}", now)) >= self.max_user
                or len(self._recent(f"ip:{ip}", now)) >= self.max_ip
            )

    def failure(self, username: str, ip: str) -> None:
        now = time.time()
        with self._lock:
            if len(self._fails) > 100_000:  # protection mémoire
                self._fails.clear()
            for key in (f"u:{username}", f"ip:{ip}"):
                self._fails.setdefault(key, []).append(now)

    def success(self, username: str) -> None:
        with self._lock:
            self._fails.pop(f"u:{username}", None)
