"""Téléchargement depuis YouTube, limité à une liste blanche stricte.

L'adresse fournie n'est jamais transmise telle quelle à yt-dlp : on en extrait
l'identifiant de la vidéo (11 caractères) et on reconstruit une URL canonique.
Aucun autre site, aucune playlist, aucun direct.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .pipeline import PipelineError

VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
WATCH_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}
SHORT_HOSTS = {"youtu.be"}
PATH_PREFIXES = ("/shorts/", "/embed/", "/live/", "/v/")
MAX_URL_LENGTH = 300


def parse_youtube_url(url: str) -> str:
    """Renvoie l'identifiant de la vidéo, ou lève ValueError si le lien n'est pas accepté."""
    if not isinstance(url, str) or len(url) > MAX_URL_LENGTH:
        raise ValueError("Lien invalide.")
    url = url.strip()
    if any(ch.isspace() or ord(ch) < 32 for ch in url):
        raise ValueError("Lien invalide.")
    parts = urlsplit(url)
    if parts.scheme != "https":
        raise ValueError("Le lien doit commencer par https://")
    if parts.username or parts.password or parts.port is not None:
        raise ValueError("Lien invalide.")
    host = (parts.hostname or "").lower()

    video_id = None
    if host in SHORT_HOSTS:
        video_id = parts.path.lstrip("/").split("/")[0]
    elif host in WATCH_HOSTS:
        if parts.path == "/watch":
            values = parse_qs(parts.query).get("v", [])
            video_id = values[0] if len(values) == 1 else None
        else:
            for prefix in PATH_PREFIXES:
                if parts.path.startswith(prefix):
                    video_id = parts.path[len(prefix) :].split("/")[0]
                    break
    else:
        raise ValueError("Seuls les liens YouTube sont acceptés.")

    if not video_id or not VIDEO_ID.fullmatch(video_id):
        raise ValueError("Lien YouTube non reconnu (il faut le lien d'une vidéo).")
    return video_id


def canonical_url(video_id: str) -> str:
    if not VIDEO_ID.fullmatch(video_id):
        raise ValueError("Identifiant de vidéo invalide.")
    return f"https://www.youtube.com/watch?v={video_id}"


def download(
    video_id: str, workdir: Path, max_duration: float | None = None, max_filesize: int | None = None
) -> tuple[Path, str]:
    """Télécharge la vidéo dans workdir. Renvoie (fichier, titre)."""
    import yt_dlp

    def check(info, *, incomplete):  # noqa: ARG001 (signature imposée par yt-dlp)
        if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
            return "Les directs ne sont pas pris en charge."
        duration = info.get("duration")
        if max_duration and duration and duration > max_duration:
            return f"Vidéo trop longue (maximum {int(max_duration // 60)} min)."
        return None

    opts = {
        "outtmpl": str(workdir / "source.%(ext)s"),
        "format": "bv*[vcodec^=avc1][height<=1080]+ba[ext=m4a]/b[ext=mp4][height<=1080]"
        "/bv*[height<=1080]+ba/b[height<=1080]",
        "merge_output_format": "mp4",
        "allowed_extractors": ["youtube"],
        "noplaylist": True,
        "playlist_items": "1",
        "match_filter": check,
        "max_filesize": max_filesize,
        "restrictfilenames": True,
        "windowsfilenames": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "js_runtimes": {"node": {}, "deno": {}},
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(canonical_url(video_id), download=True)
    except yt_dlp.utils.DownloadError as e:
        msg = str(e)
        if "trop longue" in msg or "directs" in msg:
            raise PipelineError(msg.split("ERROR: ")[-1].strip()) from e
        raise PipelineError("Téléchargement impossible (vidéo privée, bloquée ou indisponible).") from e
    if info is None:
        raise PipelineError("Vidéo refusée (trop longue ou en direct).")

    files = sorted(p for p in workdir.glob("source.*") if p.suffix not in (".part", ".ytdl"))
    if not files:
        raise PipelineError("Le téléchargement n'a produit aucun fichier.")
    return files[0], info.get("title") or "Pack"
