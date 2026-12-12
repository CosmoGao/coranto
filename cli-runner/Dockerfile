FROM node:22-bookworm-slim AS engines
ARG CLI_ENGINES="codex agy codebuddy grok_build"
ARG CODEX_VERSION=0.177.3
ARG CODEBUDDY_VERSION=2.191.0
ARG GROK_VERSION=1.0.106
ARG AGY_RELEASE=1.5.29-4984632496750592
ARG AGY_AMD64_SHA512=c1a8daa2fba8a7e03d2281c524bf48ff8f76d83d8f91b8dda24d9638b913eed3c98a83bc7b2d3e46ca285ce908bc363ac0d04332a37b53ffa24bab989f892c26
ARG AGY_ARM64_SHA512=040fbdca9f8baac95744e03d5861229745861d694ef59c5c52d24b9fc430e31f99f3a355debac8692dde8a9f260e2a85842c9611d0df4dc52cf92149b3ec1b3b
RUN set -eu; mkdir -p /opt/cli/bin; cp /usr/local/bin/node /opt/cli/bin/; \
    cp -a /usr/local/lib/node_modules/npm /opt/cli/npm; \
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
      npm install --global --prefix /opt/cli --ignore-scripts --no-audit --no-fund "$pkg"; \
      if [ "$engine" = grok_build ]; then \
        node -e 'const fs = require("fs"), z = require("zlib"); \
          const pkg = "/opt/cli/lib/node_modules/@xai-official/grok/node_modules/@xai-official/grok-linux-" + process.arch; \
          const bin = "/opt/cli/bin/grok"; fs.unlinkSync(bin); \
          fs.writeFileSync(bin, z.brotliDecompressSync(fs.readFileSync(pkg + "/bin/grok.br"), {maxOutputLength: 536870912}), {mode: 0o755});'; \
      fi; \
    done; chmod -R a+rX /opt/cli

FROM python:3.12-slim
WORKDIR /app
ENV PATH=/app/.venv/bin:/opt/cli/bin:$PATH UV_PYTHON_DOWNLOADS=never \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
RUN pip install --no-cache-dir uv==0.12.7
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
