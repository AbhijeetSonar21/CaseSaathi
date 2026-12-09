FROM python:3.11-slim

WORKDIR /app

# Install system dependencies for asyncpg and psycopg2
RUN apt-get update && \
    apt-get install -y --no-install-recommends gcc libpq-dev && \
    rm -rf /var/lib/apt/lists/*

# Document engine: headless LibreOffice (DOCX -> PDF so preview and export cannot
# disagree), Noto fonts for every Indian script, Liberation (metric-compatible with
# Times New Roman) and poppler (page images / text for checks). Kept in its own layer.
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        libreoffice-writer \
        fontconfig \
        fonts-noto-core \
        fonts-liberation \
        fonts-dejavu-core \
        poppler-utils && \
    fc-cache -f && \
    rm -rf /var/lib/apt/lists/*

# Reading scanned pages on this computer: Tesseract with the Indian-language data (Hindi, Marathi, Nepali, Sanskrit,
# Telugu, Tamil, Kannada, Malayalam, Bengali, Assamese, Gujarati, Punjabi, Odia, Urdu, Sindhi) plus English and script
# detection; the other scheduled languages are read with the nearest of these (see services/local_ocr.py). Used when
# no cloud reader is configured or it fails.
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        tesseract-ocr tesseract-ocr-eng tesseract-ocr-osd \
        tesseract-ocr-hin tesseract-ocr-mar tesseract-ocr-tel tesseract-ocr-tam tesseract-ocr-kan \
        tesseract-ocr-mal tesseract-ocr-ben tesseract-ocr-guj tesseract-ocr-pan tesseract-ocr-ori tesseract-ocr-urd \
        tesseract-ocr-asm tesseract-ocr-nep tesseract-ocr-san tesseract-ocr-snd && \
    rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY requirements.txt constraints.txt ./
RUN pip install --no-cache-dir -r requirements.txt -c constraints.txt

# Copy application code
COPY . .

# Create storage directories
RUN mkdir -p /app/storage/audio /app/storage/documents

# Expose API port
EXPOSE 8000

# Start: initialize database, seed data, then run the server
CMD ["python", "init_db.py"]
