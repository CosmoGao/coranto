FROM python:3.12-slim
WORKDIR /app
ENV PATH=/app/.venv/bin:$PATH UV_PYTHON_DOWNLOADS=never \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/opt/playwright \
    HOME=/tmp XDG_CONFIG_HOME=/tmp XDG_CACHE_HOME=/tmp
RUN pip install --no-cache-dir uv==0.12.7
COPY pyproject.toml uv.lock ./
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
    && uv sync --locked --no-dev \
    && playwright install --with-deps --only-shell chromium \
    && rm -rf /var/lib/apt/lists/*
COPY app app
ARG CORANTO_VERSION=dev
ARG CORANTO_COMMIT=
RUN python -c 'import json, os; from pathlib import Path; \
    Path("/app/buildinfo.json").write_text(json.dumps({"version": os.environ["CORANTO_VERSION"], \
    "commit": os.environ["CORANTO_COMMIT"]}), encoding="utf-8")' \
    && chmod 0444 /app/buildinfo.json
USER 10001:10001
EXPOSE 8090
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8090", "--no-access-log", "--no-proxy-headers"]
