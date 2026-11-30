FROM python:3.11-slim

WORKDIR /app

# Install system dependencies for asyncpg and psycopg2
RUN apt-get update && \
    apt-get install -y --no-install-recommends gcc libpq-dev && \
    rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY . .

# Create storage directories
RUN mkdir -p /app/storage/audio /app/storage/documents

# Expose API port
EXPOSE 8000

# Start: initialize database, seed data, then run the server
CMD ["python", "init_db.py"]
