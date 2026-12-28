# Prepara la demo (demo/preparar.py): genera, valida, carga e indexa los datos ficticios y crea los usuarios.
# A diferencia de la imagen del asistente, trae las dependencias de la ingesta (GLiNER).
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

COPY --from=ghcr.io/astral-sh/uv@sha256:c27ad011934a5ce853963fef628d402706dac38f6621bf9ccdae416e8fb225e8 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONPATH=/app \
    HF_HOME=/modelos HF_HUB_DISABLE_TELEMETRY=1 TOKENIZERS_PARALLELISM=false DO_NOT_TRACK=1

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project --no-cache

COPY ingest ingest
COPY semantica semantica
COPY dominios dominios
COPY rag rag
COPY services/open-webui services/open-webui
COPY empresa/__init__.py empresa/ollama.py empresa/
COPY demo/preparar.py demo/
