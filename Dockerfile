FROM python:3.13-slim AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build
COPY requirements.txt .
RUN pip install --prefix=/install -r requirements.txt


FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN groupadd --system app \
    && useradd --system --gid app --home-dir /home/app --create-home app

WORKDIR /app
COPY --from=builder /install /usr/local
COPY --chown=app:app . .
RUN mkdir -p data/uploads data/verification \
    && chown -R app:app data \
    && chmod +x scripts/docker_entrypoint.sh

USER app
EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)"

ENTRYPOINT ["/app/scripts/docker_entrypoint.sh"]
# 容器内必须监听 0.0.0.0 才能被宿主/局域网访问；BIND_HOST 可在 .env 覆盖。
# 对外暴露范围由 docker-compose 的 ports 决定，与容器内监听地址无关。
CMD ["sh", "-c", "exec uvicorn app.main:app --host \"${BIND_HOST:-0.0.0.0}\" --port \"${PORT:-8000}\""]
