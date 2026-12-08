#!/usr/bin/env bash
# Lance TryToAct Maker. Le premier lancement installe les dépendances (quelques minutes).
set -e
cd "$(dirname "$(readlink -f "$0")")"
export PATH="$HOME/.local/bin:$PATH"

if [ ! -x .venv/bin/python ]; then
    command -v ffmpeg >/dev/null || { echo "ffmpeg est requis."; exit 1; }
    command -v uv >/dev/null || python3 -m pip install --user -q uv
    echo "Première installation…"
    uv venv -q --python 3.12 .venv
    VIRTUAL_ENV="$PWD/.venv" uv pip install -q --index-strategy unsafe-best-match \
        --extra-index-url https://download.pytorch.org/whl/cpu -r requirements.txt
fi
exec .venv/bin/python app.py "$@"
