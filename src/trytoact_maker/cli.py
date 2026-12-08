"""Ligne de commande : trytoact-maker VIDEO_OU_LIEN [options]."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from . import __version__
from .pipeline import PipelineError, make_pack

LANG_CODE_LENGTH = (2, 3)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="trytoact-maker", description="Crée un pack .trytoact à partir d'une vidéo ou d'un lien YouTube."
    )
    ap.add_argument("source", help="fichier vidéo (.mp4, .mov, .mkv, .webm) ou lien YouTube")
    ap.add_argument(
        "-n",
        "--personnages",
        type=int,
        choices=[1, 2, 3, 4],
        help="nombre de personnages (détection automatique par défaut)",
    )
    ap.add_argument("-l", "--langue", help="code langue : fr, en… (détection automatique par défaut)")
    ap.add_argument(
        "-o",
        "--sortie",
        type=Path,
        default=Path("sorties"),
        help="dossier où enregistrer le pack (par défaut : ./sorties)",
    )
    ap.add_argument("--titre", help="titre du pack (par défaut : nom du fichier ou titre YouTube)")
    ap.add_argument("--duree-max", type=float, help="durée maximale acceptée, en secondes")
    ap.add_argument("--taille-max", type=int, help="taille maximale d'un téléchargement, en octets")
    ap.add_argument("--json", action="store_true", help="progression au format JSON (une ligne par étape)")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return ap


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)

    def emit(kind: str, **data) -> None:
        if a.json:
            print(json.dumps({"type": kind, **data}, ensure_ascii=False), flush=True)
        elif kind == "progress":
            print(f"[{int(data['value'] * 100):3d}%] {data['message']}", flush=True)
        elif kind == "error":
            print(f"Erreur : {data['message']}", file=sys.stderr, flush=True)

    if a.langue and not (a.langue.isascii() and a.langue.isalpha() and len(a.langue) in LANG_CODE_LENGTH):
        emit("error", message="Code langue invalide.")
        return 2

    try:
        with tempfile.TemporaryDirectory(prefix="trytoact-dl-") as tmp:
            source = a.source
            title = a.titre
            if source.startswith(("http://", "https://")):
                from .youtube import download, parse_youtube_url

                try:
                    video_id = parse_youtube_url(source)
                except ValueError as e:
                    raise PipelineError(str(e)) from e
                emit("progress", value=0.02, message="Téléchargement de la vidéo…")
                path, yt_title = download(video_id, Path(tmp), a.duree_max, a.taille_max)
                title = title or yt_title
            else:
                path = Path(source)
                if not path.is_file():
                    raise PipelineError("Fichier introuvable.")
                title = title or path.stem

            result = make_pack(
                path,
                a.sortie,
                title,
                n_speakers=a.personnages,
                language=a.langue.lower() if a.langue else None,
                max_duration=a.duree_max,
                progress=lambda v, m: emit("progress", value=v, message=m),
            )
    except PipelineError as e:
        emit("error", message=str(e))
        return 1

    emit("result", path=str(result.path), summary=result.summary)
    if not a.json:
        s = result.summary
        print(f"\n{s['title']} : {s['lines']} répliques, langue détectée : {s['language']}")
        for name, count in s["characters"].items():
            print(f"- {name} : {count} répliques")
        print(f"\n=> {result.path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
