# ============================================================
# pdf2md — CPU-based PDF to Markdown Converter
# Multi-stage Dockerfile for minimal production image
# ============================================================

# Stage 1: Builder
FROM python:3.11-slim AS builder

WORKDIR /app

# Install build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# Copy dependency files first (layer caching)
COPY requirements.txt pyproject.toml ./
COPY src/ ./src/

# Install all dependencies into a prefix directory
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt \
    && pip install --no-cache-dir --prefix=/install -e .

# ============================================================
# Stage 2: Runtime
# ============================================================
FROM python:3.11-slim AS runtime

LABEL maintainer="Romjan <romjan@example.com>"
LABEL description="CPU-based PDF to Markdown converter with OCR fallback"
LABEL version="1.0.0"

# Install Tesseract OCR (system dependency for OCR fallback)
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    tesseract-ocr-eng \
    libgl1 \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

# Copy installed Python packages from builder
COPY --from=builder /install /usr/local

# Copy source code
COPY --from=builder /app/src /app/src

WORKDIR /app

# Create a directory for mounting user PDFs
RUN mkdir /data

# Set PYTHONPATH so pdf2md can be found
ENV PYTHONPATH=/app/src

# Verify installation
RUN python -c "import pdf2md; print('pdf2md import OK')"

# Default command: show help
ENTRYPOINT ["python", "-m", "pdf2md.main"]
CMD ["--help"]

# ============================================================
# Usage:
#   Build:   docker build -t pdf2md .
#   Convert: docker run --rm -v $(pwd):/data pdf2md convert /data/input.pdf /data/output.md
#   Info:    docker run --rm -v $(pwd):/data pdf2md info /data/input.pdf
# ============================================================
