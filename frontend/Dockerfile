FROM --platform=$BUILDPLATFORM node:22-bookworm-slim AS build
WORKDIR /workspace/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-fund --no-audit
COPY frontend/index.html frontend/vite.config.ts frontend/tsconfig.json ./
COPY frontend/public public
COPY frontend/src src
COPY docs/frontend-standard/tokens.css docs/frontend-standard/project-brand.json /workspace/docs/frontend-standard/
RUN npm run build

FROM nginx:alpine
ARG CORANTO_VERSION=dev
ARG CORANTO_COMMIT=
LABEL org.opencontainers.image.version="${CORANTO_VERSION}" \
      org.opencontainers.image.revision="${CORANTO_COMMIT}"
COPY docker/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /workspace/frontend/dist /usr/share/nginx/html
