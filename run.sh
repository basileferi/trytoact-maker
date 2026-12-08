#!/usr/bin/env bash
# Lance TryToAct Maker en local. Le premier lancement installe les dépendances (quelques minutes).
#   ./run.sh video.mp4            crée un pack
#   ./run.sh "https://youtu.be/…" crée un pack depuis YouTube
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
export PATH="$HOME/.local/bin:$PATH"

if [ ! -x .venv/bin/trytoact-maker ]; then
    command -v ffmpeg >/dev/null || { echo "ffmpeg est requis." >&2; exit 1; }
    command -v uv >/dev/null || python3 -m pip install --user -q uv
    echo "Première installation…"
    [ -d .venv ] || uv venv -q --python 3.12 .venv
    VIRTUAL_ENV="$PWD/.venv" uv pip install -q --index-strategy unsafe-best-match \
        --extra-index-url https://download.pytorch.org/whl/cpu -e ".[ml]"
fi
exec .venv/bin/trytoact-maker "$@"
