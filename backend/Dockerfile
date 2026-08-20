# Tesseract and Poppler are system binaries, not Python packages, so a plain
# "pip install" buildpack can't install them. A Dockerfile guarantees they're
# present wherever this gets deployed (Render, Railway, Fly.io, etc).

FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    poppler-utils \
    libgl1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000

# Shell form so ${PORT} (set by most PaaS providers) actually expands.
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}"]