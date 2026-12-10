FROM node:22-bookworm-slim AS engines
ARG CLI_ENGINES="codex agy codebuddy grok_build"
ARG CODEX_VERSION=0.175.0
ARG CODEBUDDY_VERSION=2.190.0
ARG GROK_VERSION=1.0.106
ARG AGY_RELEASE=1.5.27-6126849739325440
ARG AGY_AMD64_SHA512=10e4b681c388e020d56f25e07c1838d5dee2a23a57b2cd36bc354c02a58d212b6cbc3b0b7e713c8acd697ac1e74317abbd60aeebb6351ae21c3a158c7ecef8be
ARG AGY_ARM64_SHA512=a3fd0c0844122e9c49471dca97064a34767291243466465be87ade0a258c2f3f36b206b3d0b3c4d281464a8541f56f8675c179952bb258b75d018b95e4d2bf23
RUN set -eu; mkdir -p /opt/cli/bin; cp /usr/local/bin/node /opt/cli/bin/; \
    for engine in $CLI_ENGINES; do \
      case "$engine" in \
        codex) pkg="@openai/codex@$CODEX_VERSION" ;; \
        codebuddy) pkg="@tencent-ai/codebuddy-code@$CODEBUDDY_VERSION" ;; \
        grok_build) pkg="@xai-official/grok@$GROK_VERSION" ;; \
        agy) case "$(dpkg --print-architecture)" in \
               amd64) asset=linux-x64/cli_linux_x64.tar.gz; checksum=$AGY_AMD64_SHA512 ;; \
               arm64) asset=linux-arm/cli_linux_arm64.tar.gz; checksum=$AGY_ARM64_SHA512 ;; \
               *) exit 1 ;; esac; \
             node -e 'fetch(process.argv[1]).then(async r=>{if(!r.ok)throw Error(r.status);require("fs").writeFileSync("/tmp/agy.tgz",Buffer.from(await r.arrayBuffer()))})' \
               "https://storage.googleapis.com/antigravity-public/antigravity-cli/$AGY_RELEASE/$asset"; \
             echo "$checksum  /tmp/agy.tgz" | sha512sum -c -; \
             mkdir /tmp/agy; tar -xzf /tmp/agy.tgz -C /tmp/agy; \
             install -m755 "/tmp/agy/antigravity" /opt/cli/bin/agy; continue ;; \
        *) exit 1 ;; esac; \
      npm install --global --prefix /opt/cli --no-audit --no-fund "$pkg"; \
    done; chmod -R a+rX /opt/cli

FROM python:3.12-slim
WORKDIR /app
ENV PATH=/app/.venv/bin:/opt/cli/bin:$PATH UV_PYTHON_DOWNLOADS=never \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
RUN apt-get update && apt-get install -y --no-install-recommends bubblewrap \
    && rm -rf /var/lib/apt/lists/* && pip install --no-cache-dir uv==0.12.7
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev
COPY --from=engines /opt/cli /opt/cli
COPY app app
ARG CORANTO_VERSION=dev
ARG CORANTO_COMMIT=
RUN python -c 'import json,os;open("buildinfo.json","w").write(json.dumps({"version":os.environ["CORANTO_VERSION"],"commit":os.environ["CORANTO_COMMIT"]}))' \
    && groupadd --gid 10001 coranto \
    && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /tmp --shell /usr/sbin/nologin coranto \
    && chmod 0444 buildinfo.json && install -d -m700 -o 10001 -g 10001 /data/cli-homes
USER 10001:10001
EXPOSE 8095
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8095", "--no-access-log", "--no-proxy-headers"]
