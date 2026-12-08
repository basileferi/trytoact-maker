"""Chaîne de traitement : vidéo -> pack .trytoact.

Format .trytoact : une archive zip contenant
  - video.mp4    la vidéo (H.264 + AAC)
  - karaoke.mp3  la piste de fond sans les voix
  - pack.json    {title, author, characterNames, clips: [{start, end, character, caption}]}

Les fichiers reçus ne sont jamais considérés comme fiables : ffmpeg/ffprobe ne
peuvent lire que des fichiers locaux, le conteneur est vérifié avant tout
décodage et sa durée est bornée.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

NAMES = ["Personnage A", "Personnage B", "Personnage C", "Personnage D"]  # 4 rôles max sur le site
WHISPER_MODEL = os.environ.get("TTM_WHISPER_MODEL", "large-v3-turbo")
ECAPA_SOURCE = os.environ.get("TTM_ECAPA_DIR", "speechbrain/spkrec-ecapa-voxceleb")
MODELS_DIR = Path(os.environ.get("TTM_MODELS_DIR", Path.home() / ".cache" / "trytoact-maker"))

# Conteneurs acceptés (noms renvoyés par ffprobe) -> démultiplexeur imposé à ffmpeg.
ALLOWED_FORMATS = {
    "mov,mp4,m4a,3gp,3g2,mj2": "mov",
    "matroska,webm": "matroska",
}
SAFE_INPUT = ["-protocol_whitelist", "file"]
MAX_HEIGHT = 1080

Progress = Callable[[float, str], None]


class PipelineError(Exception):
    """Erreur présentable à l'utilisateur."""


@dataclass
class PackResult:
    path: Path
    title: str
    language: str
    clips: list[dict]

    @property
    def summary(self) -> dict:
        counts: dict[str, int] = {}
        for clip in self.clips:
            counts[clip["character"]] = counts.get(clip["character"], 0) + 1
        return {
            "title": self.title,
            "language": self.language,
            "lines": len(self.clips),
            "characters": counts,
        }


def _noop(_frac: float, _msg: str) -> None:
    pass


def run(cmd: list[str], timeout: float = 3600) -> str:
    """Exécute une commande sans shell ; ne renvoie pas le détail des erreurs à l'utilisateur."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as e:
        raise PipelineError(f"{Path(cmd[0]).name} a dépassé le temps imparti.") from e
    if r.returncode != 0:
        print(r.stderr[-4000:], file=sys.stderr)
        raise PipelineError(f"Échec du traitement ({Path(cmd[0]).name}).")
    return r.stdout


# ---------------------------------------------------------------- vidéo


def probe(path: Path) -> dict:
    out = run(
        [
            "ffprobe",
            *SAFE_INPUT,
            "-v",
            "error",
            "-show_entries",
            "format=format_name,duration:stream=codec_type,codec_name,height",
            "-of",
            "json",
            str(path),
        ],
        timeout=60,
    )
    info = json.loads(out)
    fmt = info.get("format", {})
    streams = info.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    try:
        duration = float(fmt.get("duration", 0))
    except ValueError:
        duration = 0.0
    return {
        "format": fmt.get("format_name", ""),
        "duration": duration,
        "vcodec": video and video.get("codec_name"),
        "acodec": audio and audio.get("codec_name"),
        "height": int(video.get("height") or 0) if video else 0,
    }


def prepare_video(src: Path, dst: Path, max_duration: float | None = None) -> float:
    """Vérifie la vidéo et produit un MP4 H.264/AAC lisible par les navigateurs. Renvoie sa durée."""
    info = probe(src)
    demuxer = ALLOWED_FORMATS.get(info["format"])
    if demuxer is None:
        raise PipelineError("Format non pris en charge : utilise une vidéo .mp4, .mov, .mkv ou .webm.")
    if not info["vcodec"]:
        raise PipelineError("Ce fichier ne contient pas de vidéo.")
    if not info["acodec"]:
        raise PipelineError("Cette vidéo n'a pas de son : rien à doubler.")
    if info["duration"] <= 0:
        raise PipelineError("Durée de la vidéo illisible.")
    if max_duration and info["duration"] > max_duration:
        raise PipelineError(f"Vidéo trop longue (maximum {int(max_duration // 60)} min).")

    base = [
        "ffmpeg",
        *SAFE_INPUT,
        "-v",
        "error",
        "-y",
        "-f",
        demuxer,
        "-i",
        str(src),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0",
        "-map_metadata",
        "-1",
        "-sn",
        "-dn",
    ]
    compatible = (
        info["vcodec"] == "h264" and info["acodec"] in ("aac", "mp3") and info["height"] <= MAX_HEIGHT
    )
    if compatible:
        run([*base, "-c", "copy", "-movflags", "+faststart", str(dst)])
    else:
        run(
            [
                *base,
                "-vf",
                f"scale=-2:'min(ih,{MAX_HEIGHT})'",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "23",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "160k",
                "-movflags",
                "+faststart",
                str(dst),
            ]
        )
    return probe(dst)["duration"]


# ---------------------------------------------------------------- audio


def separate_voices(video: Path, workdir: Path) -> tuple[Path, Path]:
    """Demucs : renvoie (voix.wav, fond.wav)."""
    wav = workdir / "audio.wav"
    run(
        [
            "ffmpeg",
            *SAFE_INPUT,
            "-v",
            "error",
            "-y",
            "-i",
            str(video),
            "-vn",
            "-ac",
            "2",
            "-ar",
            "44100",
            str(wav),
        ]
    )
    run(
        [
            sys.executable,
            "-m",
            "demucs",
            "--two-stems=vocals",
            "-n",
            "htdemucs",
            "-o",
            str(workdir / "sep"),
            str(wav),
        ]
    )
    d = workdir / "sep" / "htdemucs" / "audio"
    return d / "vocals.wav", d / "no_vocals.wav"


def load_16k_mono(path: Path, workdir: Path):
    import soundfile as sf

    out = workdir / "vocals16k.wav"
    run(["ffmpeg", *SAFE_INPUT, "-v", "error", "-y", "-i", str(path), "-ac", "1", "-ar", "16000", str(out)])
    audio, _ = sf.read(out, dtype="float32")
    return audio


# ---------------------------------------------------------------- texte


def transcribe(audio, language: str | None) -> tuple[list[dict], str]:
    from faster_whisper import WhisperModel

    model = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
    segments, info = model.transcribe(
        audio,
        language=language,
        word_timestamps=True,
        vad_filter=True,
        beam_size=5,
        condition_on_previous_text=False,
    )
    words = []
    for seg in segments:
        for w in seg.words or []:
            words.append({"start": w.start, "end": w.end, "text": w.word, "p": w.probability})
    return words, info.language


def words_to_lines(words: list[dict]) -> list[dict]:
    """Regroupe les mots en répliques : coupure aux fins de phrase et aux silences."""
    groups: list[list[dict]] = []
    cur: list[dict] = []
    for w in words:
        w = dict(w)
        if w["end"] - w["start"] > 1.5:  # mot « étiré » sur un silence
            w["start"] = w["end"] - 1.5
        if cur:
            gap = w["start"] - cur[-1]["end"]
            ends_sentence = cur[-1]["text"].strip()[-1:] in ".?!…"
            too_long = w["end"] - cur[0]["start"] > 8
            if gap > 0.6 or ends_sentence or too_long:
                groups.append(cur)
                cur = []
        cur.append(w)
    if cur:
        groups.append(cur)

    lines = []
    for ws in groups:
        text = re.sub(r"\s+", " ", "".join(w["text"] for w in ws)).strip()
        conf = sum(w["p"] for w in ws) / len(ws)
        letters = len(re.sub(r"\W", "", text))
        if letters == 0 or (letters <= 3 and conf < 0.5) or conf < 0.3:
            continue  # bruit ou mot halluciné
        lines.append({"start": ws[0]["start"], "end": ws[-1]["end"], "caption": text})
    return lines


# ---------------------------------------------------------------- personnages


def _ecapa():
    from speechbrain.inference.speaker import EncoderClassifier

    source = ECAPA_SOURCE
    savedir = source if Path(source).is_dir() else str(MODELS_DIR / "ecapa")
    return EncoderClassifier.from_hparams(source=source, savedir=savedir, run_opts={"device": "cpu"})


def assign_speakers(lines: list[dict], audio, n_speakers: int | None) -> None:
    """Reconnaît les voix (empreintes ECAPA) et regroupe les répliques par personnage."""
    if not lines:
        return
    if n_speakers == 1 or len(lines) == 1:
        for ln in lines:
            ln["speaker"] = 0
        return

    import numpy as np
    import torch
    from sklearn.cluster import AgglomerativeClustering

    enc = _ecapa()
    sr, embs = 16000, []
    for ln in lines:
        s, e = ln["start"], ln["end"]
        if e - s < 1.0:  # trop court pour reconnaître une voix : on élargit
            mid = (s + e) / 2
            s, e = mid - 0.5, mid + 0.5
        chunk = audio[max(0, int(s * sr)) : int(e * sr)]
        with torch.no_grad():
            emb = enc.encode_batch(torch.from_numpy(chunk).unsqueeze(0)).squeeze().numpy()
        embs.append(emb / (np.linalg.norm(emb) + 1e-9))
    x = np.stack(embs)

    if n_speakers:
        labels = AgglomerativeClustering(
            n_clusters=min(n_speakers, len(lines)), metric="cosine", linkage="average"
        ).fit_predict(x)
    else:
        labels = AgglomerativeClustering(
            n_clusters=None, metric="cosine", linkage="average", distance_threshold=0.75
        ).fit_predict(x)
        if len(set(labels)) > len(NAMES):
            labels = AgglomerativeClustering(
                n_clusters=len(NAMES), metric="cosine", linkage="average"
            ).fit_predict(x)
        labels = absorb_small_groups(x, labels, min_size=max(3, round(0.08 * len(lines))))

    order: dict[int, int] = {}  # A parle en premier, puis B…
    for lab in labels:
        order.setdefault(int(lab), len(order))
    for ln, lab in zip(lines, labels, strict=True):
        ln["speaker"] = order[int(lab)]


def absorb_small_groups(x, labels, min_size: int):
    """Rattache les groupes de voix trop petits (cris, bruit) au groupe le plus proche."""
    import numpy as np

    labels = np.asarray(labels).copy()
    groups, counts = np.unique(labels, return_counts=True)
    big = groups[counts >= min_size]
    small = groups[counts < min_size]
    if len(small) == 0 or len(big) == 0:
        return labels
    centers = {g: x[labels == g].mean(axis=0) for g in big}
    for g in small:
        for i in np.where(labels == g)[0]:
            labels[i] = max(big, key=lambda b: float(x[i] @ centers[b]))
    return labels


def finalize_clips(lines: list[dict], duration: float) -> list[dict]:
    """Ajoute une petite marge autour de chaque réplique, sans déborder sur les voisines."""
    clips = []
    for i, ln in enumerate(lines):
        lo = (lines[i - 1]["end"] + ln["start"]) / 2 if i else 0.0
        hi = (ln["end"] + lines[i + 1]["start"]) / 2 if i + 1 < len(lines) else duration
        start = max(lo, ln["start"] - 0.1, 0.0)
        end = min(hi, ln["end"] + 0.15, duration)
        clips.append(
            {
                "start": round(start, 2),
                "end": round(end, 2),
                "character": NAMES[ln.get("speaker", 0)],
                "caption": ln["caption"][:500],
            }
        )
    return clips


# ---------------------------------------------------------------- pack


def safe_name(title: str, max_len: int = 60) -> str:
    """Nom de fichier sûr : lettres, chiffres, espaces, tirets, sans caractères de contrôle."""
    title = unicodedata.normalize("NFKC", title)
    name = re.sub(r"[^\w\- ]", "", title).strip(" .-_")
    name = re.sub(r"\s+", " ", name)[:max_len].strip()
    return name or "pack"


def clean_title(title: str, max_len: int = 100) -> str:
    title = unicodedata.normalize("NFKC", title)
    title = "".join(ch for ch in title if unicodedata.category(ch)[0] != "C")
    return re.sub(r"\s+", " ", title).strip()[:max_len] or "Pack"


def write_pack(out: Path, video: Path, karaoke: Path, pack: dict) -> None:
    with zipfile.ZipFile(out, "w") as z:
        z.write(video, "video.mp4", compress_type=zipfile.ZIP_STORED)
        z.write(karaoke, "karaoke.mp3", compress_type=zipfile.ZIP_STORED)
        z.writestr(
            "pack.json", json.dumps(pack, ensure_ascii=False, indent=2), compress_type=zipfile.ZIP_DEFLATED
        )


def unique_path(directory: Path, stem: str, suffix: str = ".trytoact") -> Path:
    out = directory / f"{stem}{suffix}"
    i = 2
    while out.exists():
        out = directory / f"{stem} ({i}){suffix}"
        i += 1
    return out


def make_pack(
    source: Path,
    out_dir: Path,
    title: str,
    n_speakers: int | None = None,
    language: str | None = None,
    max_duration: float | None = None,
    progress: Progress = _noop,
) -> PackResult:
    """Chaîne complète à partir d'un fichier vidéo local."""
    title = clean_title(title)
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="trytoact-") as tmp:
        work = Path(tmp)

        progress(0.10, "Préparation de la vidéo…")
        video = work / "video.mp4"
        duration = prepare_video(Path(source), video, max_duration)

        progress(0.15, "Séparation des voix et de la musique…")
        vocals, backing = separate_voices(video, work)
        karaoke = work / "karaoke.mp3"
        run(
            [
                "ffmpeg",
                *SAFE_INPUT,
                "-v",
                "error",
                "-y",
                "-i",
                str(backing),
                "-c:a",
                "libmp3lame",
                "-b:a",
                "192k",
                str(karaoke),
            ]
        )

        progress(0.45, "Transcription des dialogues…")
        audio = load_16k_mono(vocals, work)
        words, lang = transcribe(audio, language)
        lines = words_to_lines(words)
        if not lines:
            raise PipelineError("Aucun dialogue détecté dans cette vidéo.")

        progress(0.85, "Reconnaissance des personnages…")
        assign_speakers(lines, audio, n_speakers)
        clips = finalize_clips(lines, duration)
        names = [n for n in NAMES if any(c["character"] == n for c in clips)]
        pack = {"title": title, "author": "", "characterNames": names, "clips": clips}

        progress(0.95, "Création du .trytoact…")
        out = unique_path(out_dir, safe_name(title))
        write_pack(out, video, karaoke, pack)

    progress(1.0, "Terminé")
    return PackResult(path=out, title=title, language=lang, clips=clips)
