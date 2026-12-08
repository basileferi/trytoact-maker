"""File d'attente des conversions.

Chaque conversion s'exécute dans un processus séparé (la ligne de commande en mode
--json), avec un délai maximal et un environnement réduit. Les fichiers d'un travail
vivent dans data/jobs/<id>/ et sont supprimés après un délai de conservation.
"""

from __future__ import annotations

import contextlib
import json
import os
import queue
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from .config import Settings

JOB_ID_RE = r"[a-f0-9]{32}"
ENV_PASSTHROUGH = (
    "PATH",
    "PYTHONPATH",
    "PYTHONDONTWRITEBYTECODE",
    "LANG",
    "LC_ALL",
    "HF_HOME",
    "HF_HUB_OFFLINE",
    "TORCH_HOME",
)


class QueueFull(Exception):
    pass


class UserBusy(Exception):
    pass


@dataclass
class Job:
    id: str
    owner: str
    dir: Path
    created: float = field(default_factory=time.time)
    status: str = "queued"  # queued | running | done | error
    progress: float = 0.0
    message: str = "En attente…"
    summary: dict | None = None
    result: Path | None = None
    finished: float | None = None
    args: list[str] = field(default_factory=list)

    def public(self, position: int | None) -> dict:
        data = {
            "id": self.id,
            "status": self.status,
            "progress": round(self.progress, 3),
            "message": self.message,
            "summary": self.summary,
        }
        if position is not None:
            data["position"] = position
        return data


class JobManager:
    def __init__(self, settings: Settings):
        self.s = settings
        self.root = settings.jobs_dir
        self._jobs: dict[str, Job] = {}
        self._queue: queue.Queue[Job | None] = queue.Queue()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    # -------------------------------------------------------------- cycle de vie

    def start(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)  # rien ne survit à un redémarrage
        self.root.mkdir(parents=True, mode=0o700, exist_ok=True)
        for i in range(self.s.workers):
            t = threading.Thread(target=self._worker, name=f"job-worker-{i}", daemon=True)
            t.start()
            self._threads.append(t)
        t = threading.Thread(target=self._janitor, name="job-janitor", daemon=True)
        t.start()
        self._threads.append(t)

    def stop(self) -> None:
        self._stop.set()
        for _ in range(self.s.workers):
            self._queue.put(None)

    # -------------------------------------------------------------- API

    def new_job_dir(self) -> tuple[str, Path]:
        job_id = secrets.token_hex(16)
        d = self.root / job_id
        d.mkdir(mode=0o700)
        return job_id, d

    def check_capacity(self, owner: str) -> None:
        with self._lock:
            active = [j for j in self._jobs.values() if j.status in ("queued", "running")]
            if any(j.owner == owner for j in active):
                raise UserBusy
            if len(active) >= self.s.queue_size:
                raise QueueFull

    def submit(self, job_id: str, job_dir: Path, owner: str, args: list[str]) -> Job:
        job = Job(id=job_id, owner=owner, dir=job_dir, args=args)
        with self._lock:
            active = [j for j in self._jobs.values() if j.status in ("queued", "running")]
            if any(j.owner == owner for j in active):
                raise UserBusy
            if len(active) >= self.s.queue_size:
                raise QueueFull
            self._jobs[job_id] = job
        self._queue.put(job)
        return job

    def get(self, job_id: str, owner: str) -> Job | None:
        with self._lock:
            job = self._jobs.get(job_id)
        # Un travail appartenant à quelqu'un d'autre est traité comme inexistant.
        return job if job is not None and secrets.compare_digest(job.owner, owner) else None

    def position(self, job: Job) -> int | None:
        if job.status != "queued":
            return None
        with self._lock:
            waiting = sorted(
                (j for j in self._jobs.values() if j.status == "queued"), key=lambda j: j.created
            )
        return next((i for i, j in enumerate(waiting, 1) if j.id == job.id), None)

    def discard(self, job_dir: Path) -> None:
        shutil.rmtree(job_dir, ignore_errors=True)

    # -------------------------------------------------------------- exécution

    def _worker(self) -> None:
        while not self._stop.is_set():
            job = self._queue.get()
            if job is None:
                return
            job.status, job.message = "running", "Démarrage…"
            try:
                self._execute(job)
            except Exception:  # ne jamais tuer le travailleur
                job.status, job.message = "error", "Erreur interne pendant la conversion."
            finally:
                job.finished = time.time()
                for p in job.dir.iterdir() if job.dir.exists() else []:
                    if p.is_file() and p != job.result:
                        p.unlink(missing_ok=True)  # on ne garde que le pack

    def _command(self, job: Job) -> list[str]:
        return [sys.executable, "-m", "trytoact_maker.cli", "--json", *job.args]

    def _execute(self, job: Job) -> None:
        tmp = job.dir / "tmp"
        tmp.mkdir(mode=0o700, exist_ok=True)
        env = {k: os.environ[k] for k in ENV_PASSTHROUGH if k in os.environ}
        env.update({"HOME": str(tmp), "TMPDIR": str(tmp), "PYTHONUNBUFFERED": "1"})
        if "TTM_WHISPER_MODEL" in os.environ:
            env["TTM_WHISPER_MODEL"] = os.environ["TTM_WHISPER_MODEL"]

        proc = subprocess.Popen(
            self._command(job),
            cwd=job.dir,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            start_new_session=True,
        )
        timer = threading.Timer(self.s.job_timeout_min * 60, self._kill, args=(proc,))
        timer.start()
        error = None
        try:
            for line in proc.stdout:  # type: ignore[union-attr]
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                kind = event.get("type")
                if kind == "progress":
                    job.progress = float(event.get("value", job.progress))
                    job.message = str(event.get("message", ""))[:200]
                elif kind == "error":
                    error = str(event.get("message", ""))[:300]
                elif kind == "result":
                    path = Path(str(event.get("path", ""))).resolve()
                    if path.parent == (job.dir / "out").resolve() and path.suffix == ".trytoact":
                        job.result = path
                        job.summary = event.get("summary")
            proc.wait()
        finally:
            timer.cancel()
            shutil.rmtree(tmp, ignore_errors=True)

        if proc.returncode == 0 and job.result and job.result.is_file():
            job.status, job.progress, job.message = "done", 1.0, "Terminé"
        elif proc.returncode in (-signal.SIGKILL, -signal.SIGTERM) and error is None:
            job.status, job.message = "error", "La conversion a pris trop de temps et a été arrêtée."
        else:
            job.status, job.message = "error", error or "La conversion a échoué."

    @staticmethod
    def _kill(proc: subprocess.Popen) -> None:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)

    # -------------------------------------------------------------- ménage

    def _janitor(self) -> None:
        ttl = self.s.result_ttl_min * 60
        while not self._stop.wait(60):
            now = time.time()
            with self._lock:
                expired = [j for j in self._jobs.values() if j.finished and now - j.finished > ttl]
                for j in expired:
                    del self._jobs[j.id]
            for j in expired:
                shutil.rmtree(j.dir, ignore_errors=True)
            # dossiers orphelins (envoi interrompu…)
            with self._lock:
                known = set(self._jobs)
            for d in self.root.iterdir() if self.root.exists() else []:
                if d.name not in known and now - d.stat().st_mtime > 3600:
                    shutil.rmtree(d, ignore_errors=True)
