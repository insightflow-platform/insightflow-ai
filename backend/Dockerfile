# Build from the repository root:  docker build -f backend/Dockerfile -t insightflow-api .
# The image keeps the repo layout (/srv/backend, /srv/prompts, /srv/docs) so the API finds the shared agent prompt,
# the trained models, the business docs and the fault-injection
# report (served at /reliability/fault-injection/results) exactly where it does in development.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PYTHONUTF8=1
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 curl && rm -rf /var/lib/apt/lists/*

WORKDIR /srv/backend
COPY backend/requirements.txt .
RUN pip install -r requirements.txt

COPY backend/app ./app
COPY backend/models ./models
COPY backend/scripts ./scripts
COPY backend/tests/eval ./tests/eval
COPY prompts /srv/prompts
COPY docs/business /srv/docs/business
COPY docs/evaluation/fault_injection.json /srv/docs/evaluation/fault_injection.json

RUN useradd --uid 10001 --no-create-home appuser && chown -R appuser /srv/backend/models
USER appuser

ENV PORT=8000
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD curl -fsS http://127.0.0.1:${PORT}/health || exit 1
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
