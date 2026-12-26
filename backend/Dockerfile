# syntax=docker/dockerfile:1
# AnyBot backend: Python 3.12, runs as non-root.
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN groupadd --system --gid 10001 anybot \
    && useradd --system --uid 10001 --gid anybot --home-dir /app --shell /usr/sbin/nologin anybot \
    && mkdir -p /data/uploads /data/workspaces \
    && chown -R anybot:anybot /data /app

# Application source (alembic.ini / alembic/ are picked up automatically once added).
COPY --chown=anybot:anybot . .
RUN pip install . \
    && chmod 0755 /app/docker-entrypoint.sh \
    && mv /app/docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh

USER anybot
EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=5 \
  CMD python -c "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=4).status == 200 else 1)"

ENTRYPOINT ["docker-entrypoint.sh"]
