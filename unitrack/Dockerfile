# =============================================================================
#  UniTrack - tobbfazisu kontenerkep
#
#  Egy kep, ket futtatasi mod (lasd ADR-0001):
#    api     : uvicorn app.main:app
#    worker  : arq app.worker.main.WorkerSettings
#
#  Tervezesi dontesek:
#   * tobbfazisu build: a forditoeszkozok (gcc, uv) nem kerulnek a vegso kepbe,
#     igy kisebb a kep es kevesebb a serulekenysegi felszin;
#   * nem-root futtatas (uid 10001), irhato gyokerfajlrendszer nelkul;
#   * a fuggosegek `uv.lock`-bol, rogzitett valtozattal telepulnek
#     (reprodukalhato build);
#   * a fuggosegi reteg a forraskod ELOTT telepul, igy a kodvaltozas nem
#     erveinyteleniti a fuggosegi cache-t.
# =============================================================================

# ---------- 1. fazis: fuggosegek -------------------------------------------- #
FROM python:3.13-slim-bookworm AS builder

# UV_PROJECT_ENVIRONMENT: ide telepuljon a kornyezet.
#
# A `uv sync` a PROJEKT kornyezetebe telepit (alapertelmezesben ./.venv), es a
# VIRTUAL_ENV valtozot FIGYELMEN KIVUL HAGYJA. Ezert nem mukodik a
# `uv venv /opt/venv && VIRTUAL_ENV=/opt/venv uv sync` paros: a /opt/venv ures
# vazkent marad. Reszletek: docs/ai-usage.md 14. pont.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv

COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv

WORKDIR /app

# Csak a fuggosegi leirok: igy a kodvaltozas nem epiti ujra a fuggosegeket.
# A `--frozen` biztositja, hogy a build pontosan a `uv.lock`-ban rogzitett
# valtozatokat telepitse - ez a reprodukalhatosag feltetele.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

# A build itt bukjon el, ne a kontener inditasakor: ha a kornyezet rossz helyre
# kerult, ez a lepes azonnal szol. (Pontosan ez a hiba fordult elo: a
# `/opt/venv` ures vazkent kerult a vegso kepbe, es a `migrate` kontener
# "alembic: executable file not found" hibaval allt le.)
RUN /opt/venv/bin/alembic --version && \
    /opt/venv/bin/uvicorn --version && \
    /opt/venv/bin/arq --help >/dev/null && \
    /opt/venv/bin/python -c "import fastapi, sqlalchemy, arq, boto3, structlog"


# ---------- 2. fazis: futtatokep -------------------------------------------- #
FROM python:3.13-slim-bookworm AS runtime

ARG APP_VERSION=dev
ARG GIT_SHA=unknown
ARG BUILD_DATE=unknown

# OCI cimkek: az artifact visszavezetheto a forrasra es a buildre.
LABEL org.opencontainers.image.title="UniTrack" \
      org.opencontainers.image.description="Egyetemi tanulmanykoveto" \
      org.opencontainers.image.version="${APP_VERSION}" \
      org.opencontainers.image.revision="${GIT_SHA}" \
      org.opencontainers.image.created="${BUILD_DATE}" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.source="https://github.com/OWNER/unitrack"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    UNITRACK_RELEASE="${APP_VERSION}"

# curl a konteneren beluli healthcheckhez; minden mas kimarad.
RUN apt-get update && \
    apt-get install -y --no-install-recommends curl && \
    rm -rf /var/lib/apt/lists/* && \
    groupadd --gid 10001 unitrack && \
    useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin unitrack

COPY --from=builder /opt/venv /opt/venv

WORKDIR /app
COPY --chown=10001:10001 app ./app
COPY --chown=10001:10001 migrations ./migrations
COPY --chown=10001:10001 alembic.ini pyproject.toml README.md ./

USER 10001:10001
EXPOSE 8000 9100

# A liveness vizsgalat nem ellenorzi a fuggosegeket - lasd app/api/system.py.
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/healthz || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips", "*"]
