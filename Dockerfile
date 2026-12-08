# syntax=docker/dockerfile:1
FROM python:3.12-slim AS builder

WORKDIR /app
ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

COPY pyproject.toml README.md LICENSE ./
COPY src ./src

RUN pip install --upgrade pip build \
    && pip wheel --wheel-dir /wheels .

FROM python:3.12-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    ADLOS_AI_STATE_FILE=/data/state.json

RUN useradd --create-home --shell /usr/sbin/nologin adlos \
    && mkdir -p /data \
    && chown adlos:adlos /data

COPY --from=builder /wheels /wheels
RUN pip install --no-cache-dir /wheels/*.whl \
    && rm -rf /wheels

USER adlos
WORKDIR /data
VOLUME ["/data"]

ENTRYPOINT ["adlos-ai"]
