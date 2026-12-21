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

ARG MMOS_RELEASE_REVISION
RUN python -c 'import os, re; from pathlib import Path; revision = os.environ.get("MMOS_RELEASE_REVISION", ""); assert re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", revision) and revision.lower() not in {"unknown", "none", "null"}, "Set a validated MMOS_RELEASE_REVISION, including -dirty for modified sources"; Path("REVISION").write_text(revision + "\n", encoding="utf-8")'

FROM python:3.13.13-slim

# 工资条与合同渲染时不联网；Web 和 Celery 使用同一镜像、同一套简体中文字形与无头 LibreOffice。
RUN apt-get update && apt-get install -y --no-install-recommends \
    fonts-noto-cjk \
    fontconfig \
    libreoffice-writer-nogui \
    && fc-cache -fv \
    && rm -rf /var/lib/apt/lists/*

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DJANGO_SETTINGS_MODULE=erp_server.settings.production

WORKDIR /app
COPY --from=builder /app /app

EXPOSE 8080
CMD ["gunicorn", "erp_server.wsgi:application", "--bind", "0.0.0.0:8080", "--workers", "3", "--access-logfile", "-"]
