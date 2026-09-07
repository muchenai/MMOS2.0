FROM python:3.13.13-slim AS builder

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

COPY --from=ghcr.io/astral-sh/uv:0.11.14 /uv /uvx /bin/
WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

COPY manage.py ./
COPY src ./src
RUN uv sync --frozen --no-dev

FROM python:3.13.13-slim

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DJANGO_SETTINGS_MODULE=erp_server.settings.production

WORKDIR /app
COPY --from=builder /app /app

EXPOSE 8080
CMD ["gunicorn", "erp_server.wsgi:application", "--bind", "0.0.0.0:8080", "--workers", "3", "--access-logfile", "-"]
