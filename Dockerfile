FROM python:3.12.16-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/src:/app \
    DB_PATH=/data/job_hunter.sqlite \
    TELEGRAM_SESSION_PATH=/data/.tg_session

WORKDIR /app

RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --home-dir /home/app --create-home app \
    && mkdir -p /data \
    && chown app:app /data

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=app:app configs/ ./configs/
COPY --chown=app:app src/ ./src/
COPY --chown=app:app main.py ./

USER app:app

ENTRYPOINT ["python", "main.py"]
