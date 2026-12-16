FROM python:3.12-slim AS build
WORKDIR /app
ENV UV_PYTHON_DOWNLOADS=never
RUN pip install --no-cache-dir uv==0.12.7
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev
ENV TIKTOKEN_CACHE_DIR=/app/tokenizer
RUN .venv/bin/python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')"

FROM python:3.12-slim
WORKDIR /app
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 TIKTOKEN_CACHE_DIR=/app/tokenizer
COPY --from=build /app/.venv .venv
COPY --from=build /app/tokenizer tokenizer
COPY alembic.ini ./
COPY alembic alembic
COPY app app
ARG CORANTO_VERSION=dev
ARG CORANTO_COMMIT=
RUN python -c 'import json, os; from pathlib import Path; \
    info = {"version": os.environ["CORANTO_VERSION"], "commit": os.environ["CORANTO_COMMIT"]}; \
    Path("/app/buildinfo.json").write_text(json.dumps(info), encoding="utf-8")' \
    && chmod 0444 /app/buildinfo.json
USER 10001:10001
RUN python -c "from zoneinfo import ZoneInfo; [ZoneInfo(z) for z in ('Asia/Shanghai', 'UTC', 'America/New_York', 'Europe/London')]"
CMD ["sh", "-ec", "alembic upgrade head && exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*' --no-access-log"]
