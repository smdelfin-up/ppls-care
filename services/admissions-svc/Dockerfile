# PPLS-CARE admissions-svc container image.
#
# The shared package (shared/ppls_core) lives outside this service directory,
# so the build context must be the ppls-care/ repo root:
#   docker build -f services/admissions-svc/Dockerfile -t ppls-admissions .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/shared

WORKDIR /app

# Install dependencies first for better layer caching.
COPY services/admissions-svc/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# Shared package + service code.
COPY shared/ppls_core ./shared/ppls_core
COPY services/admissions-svc ./services/admissions-svc

WORKDIR /app/services/admissions-svc

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
