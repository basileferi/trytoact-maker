"""Configuration de la version web, lue dans les variables d'environnement TTM_*."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit


class ConfigError(Exception):
    pass


def _int(name: str, default: int, lo: int, hi: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except ValueError as e:
        raise ConfigError(f"{name} doit être un entier.") from e
    if not lo <= value <= hi:
        raise ConfigError(f"{name} doit être compris entre {lo} et {hi}.")
    return value


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    if raw.lower() in ("1", "true", "yes", "on"):
        return True
    if raw.lower() in ("0", "false", "no", "off"):
        return False
    raise ConfigError(f"{name} doit valoir 1 ou 0.")


def _origins(raw: str) -> tuple[str, ...]:
    origins = []
    for item in (x.strip() for x in raw.split(",")):
        if not item:
            continue
        parts = urlsplit(item)
        if (
            parts.scheme not in ("http", "https")
            or not parts.hostname
            or parts.path not in ("", "/")
            or parts.query
            or parts.fragment
            or parts.username
            or parts.password
        ):
            raise ConfigError(f"TTM_PUBLIC_ORIGIN invalide : {item!r} (ex. https://doublage.mondomaine.fr)")
        origins.append(f"{parts.scheme}://{parts.netloc.lower()}")
    if not origins:
        raise ConfigError("TTM_PUBLIC_ORIGIN est obligatoire.")
    return tuple(origins)


@dataclass(frozen=True)
class Settings:
    data_dir: Path = Path("data")
    host: str = "127.0.0.1"
    port: int = 8000
    public_origins: tuple[str, ...] = ("http://127.0.0.1:8000", "http://localhost:8000")
    cookie_secure: bool = True
    trusted_proxies: str = "127.0.0.1"
    allow_youtube: bool = True
    max_upload_mb: int = 500
    max_duration_min: int = 10
    queue_size: int = 5
    workers: int = 1
    job_timeout_min: int = 30
    result_ttl_min: int = 60
    session_idle_min: int = 120
    session_max_hours: int = 12
    login_max_failures: int = 5
    login_window_min: int = 15
    extra_hosts: tuple[str, ...] = field(default=("127.0.0.1", "localhost"))

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            data_dir=Path(os.environ.get("TTM_DATA_DIR", "data")),
            host=os.environ.get("TTM_HOST", "127.0.0.1"),
            port=_int("TTM_PORT", 8000, 1, 65535),
            public_origins=_origins(
                os.environ.get("TTM_PUBLIC_ORIGIN", "http://127.0.0.1:8000,http://localhost:8000")
            ),
            cookie_secure=_bool("TTM_COOKIE_SECURE", True),
            trusted_proxies=os.environ.get("TTM_TRUSTED_PROXIES", "127.0.0.1"),
            allow_youtube=_bool("TTM_ALLOW_YOUTUBE", True),
            max_upload_mb=_int("TTM_MAX_UPLOAD_MB", 500, 1, 4096),
            max_duration_min=_int("TTM_MAX_DURATION_MIN", 10, 1, 120),
            queue_size=_int("TTM_QUEUE_SIZE", 5, 1, 100),
            workers=_int("TTM_WORKERS", 1, 1, 8),
            job_timeout_min=_int("TTM_JOB_TIMEOUT_MIN", 30, 1, 240),
            result_ttl_min=_int("TTM_RESULT_TTL_MIN", 60, 5, 1440),
            session_idle_min=_int("TTM_SESSION_IDLE_MIN", 120, 5, 1440),
            session_max_hours=_int("TTM_SESSION_MAX_HOURS", 12, 1, 168),
            login_max_failures=_int("TTM_LOGIN_MAX_FAILURES", 5, 1, 50),
            login_window_min=_int("TTM_LOGIN_WINDOW_MIN", 15, 1, 1440),
        )

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def allowed_hosts(self) -> list[str]:
        hosts = {urlsplit(o).hostname for o in self.public_origins}
        return sorted(h for h in hosts | set(self.extra_hosts) if h)

    @property
    def cookie_name(self) -> str:
        # Le préfixe __Host- impose Secure, Path=/ et l'absence de Domain.
        return "__Host-ttm_session" if self.cookie_secure else "ttm_session"

    @property
    def users_file(self) -> Path:
        return self.data_dir / "users.json"

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"
