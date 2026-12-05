FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY backend ./backend
COPY frontend ./frontend

RUN useradd --create-home appuser
USER appuser

# Render sets $PORT. --proxy-headers + --forwarded-allow-ips make request.client.host the real
# visitor address behind Render's proxy, so per-IP rate limits apply per visitor, not to everyone.
CMD ["sh", "-c", "uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
