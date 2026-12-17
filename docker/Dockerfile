# syntax=docker/dockerfile:1.7

# Build the static web app first. The Node stage only needs the workspace
# manifests and the web package; the rest of the repository is not copied in.
FROM node:22-slim AS web
WORKDIR /build
COPY package.json package-lock.json ./
COPY packages/web/package.json packages/web/package.json
COPY packages/cli/package.json packages/cli/package.json
COPY packages/create-distill-studio/package.json packages/create-distill-studio/package.json
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY packages/web packages/web
RUN npm run build --workspace @sparklumina/distill-studio

# Runtime image: Python server, the built app and the Docker entrypoint.
FROM python:3.11-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DISTILL_STUDIO_CONFIG=/config/distill.yaml \
    DISTILL_STUDIO_HOST=0.0.0.0 \
    DISTILL_STUDIO_PORT=8427 \
    DISTILL_STUDIO_LOG_LEVEL=info

WORKDIR /app
RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --create-home --shell /usr/sbin/nologin app

COPY packages/pipeline /tmp/build/packages/pipeline
COPY packages/server /tmp/build/packages/server
RUN pip install --no-cache-dir /tmp/build/packages/pipeline \
    && pip install --no-cache-dir /tmp/build/packages/server \
    && rm -rf /tmp/build

COPY --from=web /build/packages/web/dist /app/web/dist
COPY docker/config.example.yaml /app/config.example.yaml
COPY docker/entrypoint.sh /usr/local/bin/distill-studio-entrypoint
RUN chmod 0755 /usr/local/bin/distill-studio-entrypoint \
    && mkdir -p /work /config \
    && chown -R app:app /work /config /app

VOLUME ["/work", "/config"]
USER app
WORKDIR /work
EXPOSE 8427

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('DISTILL_STUDIO_PORT', '8427') + '/api/health', timeout=4)"

ENTRYPOINT ["distill-studio-entrypoint"]
CMD ["serve"]
