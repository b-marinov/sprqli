FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install deps first for better layer caching.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Application code (app package + scraper package).
COPY app ./app
COPY scraper ./scraper

# Run as a non-root user; /data holds the SQLite file (mounted volume).
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /data \
    && chown -R appuser:appuser /data /app
USER appuser

# Default DB lives on the mounted volume; override via DATABASE_URL.
ENV DATABASE_URL=sqlite:////data/spira_li.db

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
