# PPLS-CARE engagement-svc container image.
#
# The shared package (shared/ppls_core) lives outside this service directory,
# so the build context must be the ppls-care/ repo root:
#   docker build -f services/engagement-svc/Dockerfile -t ppls-engagement .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/shared

WORKDIR /app

# Install dependencies first for better layer caching.
COPY services/engagement-svc/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# Shared package + service code.
COPY shared/ppls_core ./shared/ppls_core
COPY services/engagement-svc ./services/engagement-svc

WORKDIR /app/services/engagement-svc

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
