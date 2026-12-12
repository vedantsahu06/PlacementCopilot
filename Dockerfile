# syntax=docker/dockerfile:1

FROM node:22-alpine AS web
WORKDIR /app/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.13-slim AS runtime
COPY --from=ghcr.io/astral-sh/uv:0.11.17 /uv /uvx /bin/

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH" \
    CHROMA_PATH=/app/data/chroma

WORKDIR /app

COPY pyproject.toml uv.lock readme.md ./
RUN uv sync --frozen --no-dev --no-install-project

COPY app ./app
COPY scripts ./scripts
# The skill taxonomy and JD corpus are read at runtime.
COPY data/taxonomy ./data/taxonomy
COPY data/jds ./data/jds
COPY data/companies ./data/companies
COPY data/resources ./data/resources
RUN uv sync --frozen --no-dev

COPY --from=web /app/web/dist ./web/dist

# Run as an unprivileged user; only the Chroma directory is writable.
RUN useradd --create-home --uid 10001 app \
    && mkdir -p /app/data/chroma \
    && chown -R app:app /app/data/chroma
USER app

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,os; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8000\")}/health', timeout=4)"
# FORWARDED_ALLOW_IPS: proxies whose X-Forwarded-For is trusted (uvicorn reads it from the
# environment). Default: none but localhost. Render sets "*" because only its proxy can
# reach the container; rate limits and login throttling depend on the real client IP.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers"]
