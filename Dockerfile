# syntax=docker/dockerfile:1
# Crypto Market — multi-stage production image
# ---------------------------------------------------------------------------
# Stage 1: builder — install dependencies into an isolated virtualenv.
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Build deps live only in this stage; they never reach the final image.
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

WORKDIR /build
COPY requirements.txt .
# Install deps, then strip the build-time tooling (pip/setuptools/wheel) and
# bytecode caches — none are needed at runtime, shrinking the copied venv.
RUN pip install --no-cache-dir -r requirements.txt \
    && pip uninstall -y pip setuptools wheel \
    && find /opt/venv -type d -name __pycache__ -prune -exec rm -rf {} +

# ---------------------------------------------------------------------------
# Stage 2: runtime — slim image with just the venv + app code, non-root user.
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH"

# Copy the ready-made virtualenv from the builder (no pip/build tools needed).
COPY --from=builder /opt/venv /opt/venv

WORKDIR /app

# Application code only — dependencies already live in /opt/venv.
COPY app/ ./app/
COPY templates/ ./templates/
COPY static/ ./static/

# Run as an unprivileged user; give it ownership of the data dir.
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/data \
    && chown -R appuser:appuser /app
VOLUME ["/app/data"]
USER appuser

EXPOSE 8000

# Container-level healthcheck hits the app's /health endpoint.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health').status==200 else 1)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
