# syntax=docker/dockerfile:1

# Image de base épinglée par empreinte (mise à jour par Dependabot).
FROM python:3.12-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1
# upgrade : applique les correctifs de sécurité Debian publiés après l'image de base.
RUN apt-get update \
    && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends ffmpeg nodejs tini ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# ---------------------------------------------------------------- dépendances
FROM base AS deps
COPY requirements.lock /tmp/requirements.lock
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --require-hashes --no-deps \
       --extra-index-url https://download.pytorch.org/whl/cpu \
       -r /tmp/requirements.lock

# ---------------------------------------------------------------- modèles
FROM deps AS models
ENV HF_HOME=/opt/models/hf \
    TORCH_HOME=/opt/models/torch \
    TTM_MODELS_DIR=/tmp/ttm-models \
    PYTHONPATH=/app/src
COPY src /app/src
RUN /opt/venv/bin/python -m trytoact_maker.prefetch \
    && rm -rf /opt/models/hf/xet /tmp/ttm-models

# ---------------------------------------------------------------- exécution
FROM base AS runtime
RUN useradd --system --uid 10001 --no-create-home --home-dir /nonexistent \
        --shell /usr/sbin/nologin app \
    && mkdir -p /data && chown app:app /data && chmod 700 /data
COPY --from=deps /opt/venv /opt/venv
COPY --from=models /opt/models /opt/models
COPY src /app/src

ENV PATH=/opt/venv/bin:$PATH \
    PYTHONPATH=/app/src \
    HF_HOME=/opt/models/hf \
    HF_HUB_OFFLINE=1 \
    TORCH_HOME=/opt/models/torch \
    HOME=/tmp \
    TTM_DATA_DIR=/data \
    TTM_HOST=0.0.0.0 \
    TTM_PORT=8000

USER 10001:10001
WORKDIR /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)"]
ENTRYPOINT ["tini", "--"]
CMD ["python", "-m", "trytoact_maker.web.server"]
