from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from trytoact_maker.web.app import create_app
from trytoact_maker.web.auth import UserStore
from trytoact_maker.web.config import Settings
from trytoact_maker.web.jobs import Job, JobManager

ORIGIN = "http://testserver"
PASSWORDS = {"alice": "alice-password-123", "bob": "bob-password-4567"}


class FakeJobManager(JobManager):
    """Remplace la conversion réelle (modèles lourds) par un pack factice."""

    def _execute(self, job: Job) -> None:
        out = job.dir / "out"
        out.mkdir()
        result = out / "Test.trytoact"
        with zipfile.ZipFile(result, "w") as z:
            z.writestr("pack.json", json.dumps({"title": "Test", "clips": []}))
        job.result, job.summary = result, {"title": "Test", "lines": 0, "characters": {}}
        job.status, job.progress, job.message = "done", 1.0, "Terminé"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        public_origins=(ORIGIN,),
        cookie_secure=True,
        max_upload_mb=1,
        extra_hosts=("testserver",),
    )


@pytest.fixture
def client(settings: Settings):
    store = UserStore(settings.users_file)
    for name, password in PASSWORDS.items():
        store.set_password(name, password, create=True)
    app = create_app(settings, jobs=FakeJobManager(settings))
    with TestClient(app, base_url="https://testserver") as c:
        yield c


def login(client: TestClient, username: str = "alice") -> None:
    r = client.post(
        "/api/login",
        json={"username": username, "password": PASSWORDS[username]},
        headers={"Origin": ORIGIN},
    )
    assert r.status_code == 204, r.text
