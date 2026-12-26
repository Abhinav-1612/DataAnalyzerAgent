FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    STORAGE_DIR=/var/lib/insightforge
WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && groupadd --gid 10001 insightforge \
    && useradd --uid 10001 --gid insightforge --no-create-home --shell /usr/sbin/nologin insightforge \
    && install -d -o insightforge -g insightforge /var/lib/insightforge
COPY config.py ./
COPY app ./app

USER insightforge
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--timeout-graceful-shutdown", "45"]
