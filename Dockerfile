# Multi-stage Docker build for California Climate Model (React + FastAPI + Celery)

# Stage 1: Build React + shadcn/ui + MapLibre GL JS frontend
FROM node:22-alpine AS frontend-builder
WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# Stage 2: Build Python virtualenv + Rust PyO3/Rayon physics kernel
FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    CARGO_HOME=/root/.cargo \
    RUSTUP_HOME=/root/.rustup \
    PATH="/root/.cargo/bin:/opt/venv/bin:$PATH"

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    gcc \
    && curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs -o /tmp/rustup-init.sh \
    && sh /tmp/rustup-init.sh -y --profile minimal \
    && rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv

COPY requirements.txt .
RUN pip install --upgrade pip && \
    pip install -r requirements.txt && \
    pip install "maturin>=1.7,<2.0"

COPY rust_core/ ./rust_core/
RUN maturin build --locked --release --manifest-path rust_core/Cargo.toml -i /opt/venv/bin/python && \
    pip install --force-reinstall rust_core/target/wheels/ca_climate_core-*.whl && \
    pip uninstall -y maturin && \
    rm -rf rust_core/target

# Stage 3: Production image
FROM python:3.12-slim AS production

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    libexpat1 \
    netcat-openbsd \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /opt/venv /opt/venv

RUN groupadd -r climate && useradd -r -g climate climate

WORKDIR /app

COPY src/ ./src/
COPY data/ ./data/
COPY --from=frontend-builder /frontend/dist ./frontend/dist
COPY docker/entrypoint.sh ./

RUN mkdir -p /app/state && chmod 700 /app/state && \
    chown -R climate:climate /app && \
    chmod +x entrypoint.sh

USER climate

# Check the final stage for native libraries missing from the slim base image.
RUN python -c "import rasterio, psycopg, flower, _ca_climate_core"

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD curl -f http://localhost:8000/health/ || exit 1

CMD ["./entrypoint.sh"]
