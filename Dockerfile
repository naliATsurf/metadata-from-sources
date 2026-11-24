# Three images from one source tree:
#   proxy — Caddy, with the built documentation baked in (docker-compose.yml: caddy)
#   demo  — the Streamlit app (docker-compose.yml: metadata-demo); the default target
# The docs are built in their own stage, so their dependencies stay out of both.

FROM python:3.11-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends make \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir uv

COPY . .


FROM base AS docs

RUN make docker-build-docs


FROM caddy:2-alpine AS proxy

COPY --from=docs /app/docs/_build/html /srv/docs


FROM base AS demo

RUN make docker-install-demo

EXPOSE 8501

CMD ["make", "docker-run-demo"]
