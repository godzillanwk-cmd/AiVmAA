FROM python:3.11-slim

WORKDIR /app

# system deps for tesseract OCR or other tools (optional)
RUN apt-get update && apt-get install -y \
    build-essential \
    git \
    curl \
    poppler-utils \
    tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY run_ingest.py .

ENV DATA_DIR=/data
ENV USER_AGENT=cultural-vault-bot/1.0

CMD ["python", "run_ingest.py"]