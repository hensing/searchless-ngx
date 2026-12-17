# Python base image (tracked by Dependabot). Stay on 3.14 until onnxruntime
# (a chromadb dependency) ships cp315 wheels — see .github/dependabot.yml.
FROM python:3.14-slim

# Set environment variables
#   UV_PROJECT_ENVIRONMENT: install the locked environment outside /app, on PATH
#   UV_FROZEN: never re-resolve — always use exactly the versions in uv.lock
#   UV_NO_SYNC: `uv run` (CI) uses the baked environment as-is (it is root-owned)
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_FROZEN=1 \
    UV_NO_SYNC=1 \
    ANONYMIZED_TELEMETRY=False \
    PATH="/opt/venv/bin:$PATH"

# Install uv for fast dependency management
RUN pip install --no-cache-dir uv

# Install build dependencies for packages without wheels for this Python version
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    gcc \
    g++ \
    && rm -rf /var/lib/apt/lists/*

# Create a non-root user (appuser with UID 1000)
RUN groupadd -g 1000 appgroup && \
    useradd -u 1000 -g appgroup -m appuser

# Set working directory
WORKDIR /app

# Install the locked dependencies first (cached layer). The dev group (pytest etc.)
# is included because CI runs the test suite inside this image.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-install-project --no-cache

# Copy application source code and install the project itself
COPY . .
RUN uv sync --frozen --no-cache

# Data directory for the embedded vector index (mounted as a volume in compose)
RUN mkdir -p /data/chroma && chown -R appuser:appgroup /app /data

# Switch to the non-root user
USER appuser

# Expose the MCP server port
EXPOSE 8001

# Start the application
CMD ["uvicorn", "server.app:app", "--host", "0.0.0.0", "--port", "8001"]
