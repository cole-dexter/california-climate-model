# Multi-stage Docker build for California Climate Model (React + FastAPI + Celery)

# Stage 1: Build React + shadcn/ui + MapLibre GL JS frontend
FROM node:22-alpine AS frontend-builder
WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# Stage 2: Build the Rust PyO3/Rayon physics kernel
FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    CARGO_HOME=/root/.cargo \
    RUSTUP_HOME=/root/.rustup \
    PATH="/root/.cargo/bin:$PATH"

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    gcc \
    && curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs -o /tmp/rustup-init.sh \
    && sh /tmp/rustup-init.sh -y --profile minimal \
    && rm -rf /var/lib/apt/lists/*

# Keep Python requirements cached when only native code changes. BuildKit
# read-only mounts avoid copying the toolchain into extra layers on VFS hosts.
RUN --mount=type=bind,source=rust_core,target=/build/rust_core \
    pip install "maturin>=1.7,<2.0" && \
    CARGO_TARGET_DIR=/tmp/target maturin build --locked --release --out /wheels \
        --manifest-path /build/rust_core/Cargo.toml -i /usr/local/bin/python && \
    rm -rf /tmp/target

# Stage 3: Python requirements can build independently of Rust.
FROM python:3.12-slim AS dependencies
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN --mount=type=bind,source=requirements.txt,target=/build/requirements.txt \
    python -m venv /opt/venv && \
    /opt/venv/bin/pip install --upgrade pip && \
    /opt/venv/bin/pip install -r /build/requirements.txt

# Stage 4: Production image
FROM python:3.12-slim AS production

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    libexpat1 \
    netcat-openbsd \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd -r climate && useradd -r -g climate climate

WORKDIR /app

COPY src/ ./src/
COPY data/ ./data/
COPY --from=frontend-builder /frontend/dist ./frontend/dist
COPY docker/entrypoint.sh ./

RUN mkdir -p /app/state && chmod 700 /app/state && \
    chown -R climate:climate /app && \
    chmod +x entrypoint.sh

COPY --from=dependencies /opt/venv /opt/venv
RUN --mount=type=bind,from=builder,source=/wheels,target=/wheels \
    pip install --no-index --no-cache-dir /wheels/ca_climate_core-*.whl

USER climate

# Check the final stage for native libraries missing from the slim base image.
RUN python -c "import rasterio, psycopg, flower, _ca_climate_core"

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD curl -f http://localhost:8000/health/ || exit 1

CMD ["./entrypoint.sh"]
