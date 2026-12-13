# Servicio asistente: API compatible con OpenAI que decide entre SQL y documentos.
# Solo instala las dependencias de ejecución (sin GLiNER, Faker ni WrenAI: esas son de la ingesta).
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

COPY --from=ghcr.io/astral-sh/uv@sha256:c27ad011934a5ce853963fef628d402706dac38f6621bf9ccdae416e8fb225e8 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 \
    HF_HOME=/modelos HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 TOKENIZERS_PARALLELISM=false \
    DO_NOT_TRACK=1

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-default-groups --no-install-project --no-cache

COPY ingest/__init__.py ingest/
COPY ingest/censo ingest/censo
COPY semantica/__init__.py semantica/contexto.py semantica/generico.py semantica/censo.yml semantica/
# Configuración de cada empresa (dominio.yml, semantica.yml); los documentos y generadores no entran a la imagen.
COPY dominios dominios
COPY rag rag
COPY asistente asistente

RUN useradd --system --uid 10001 asistente && mkdir /registros /exportaciones \
    && chown asistente /registros /exportaciones && chmod 700 /exportaciones
USER asistente
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/salud', timeout=3)"
CMD ["uvicorn", "asistente.app:app", "--host", "0.0.0.0", "--port", "8000"]
