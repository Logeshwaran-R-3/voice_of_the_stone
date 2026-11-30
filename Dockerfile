# Voice of the Stone R2: one container (FastAPI + static client + Tesseract).
# Builds and starts with no secrets: keys arrive only via environment (T-001).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000

# Stock Tamil OCR data for the T-003 placeholder reader (fine-tuned
# traineddata from T-007 will be copied over this in a later task).
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-tam \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY server/requirements.txt server/requirements.txt
RUN pip install --no-cache-dir -r server/requirements.txt
COPY server/ server/
COPY client/ client/
COPY data/mvp/ data/mvp/
# Backend-only data: the answerer reads Info.md, but no route serves it
# and it never ships inside the client bundle (see test_wall_notes.py).
COPY data/Info.md data/Info.md

EXPOSE 8000
CMD ["sh", "-c", "uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000} --app-dir server"]
