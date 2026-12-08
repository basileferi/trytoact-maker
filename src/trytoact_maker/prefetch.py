"""Télécharge les modèles à l'avance (utilisé lors de la construction de l'image Docker)."""

from __future__ import annotations

import sys


def main() -> int:
    from demucs.pretrained import get_model
    from faster_whisper import download_model

    from .pipeline import WHISPER_MODEL, _ecapa

    print(f"Whisper ({WHISPER_MODEL})…", flush=True)
    download_model(WHISPER_MODEL)
    print("Demucs (htdemucs)…", flush=True)
    get_model("htdemucs")
    print("ECAPA…", flush=True)
    _ecapa()
    print("Modèles prêts.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
