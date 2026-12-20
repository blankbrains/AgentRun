FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

ARG PIP_INDEX_URL=https://pypi.org/simple
ENV PIP_INDEX_URL=${PIP_INDEX_URL}

WORKDIR /app

RUN pip install --no-cache-dir --upgrade pip setuptools wheel

# git is needed by the optional workspace git integration (baseline commit +
# commit on success); without it the integration degrades gracefully.
RUN apt-get update && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY backend/pyproject.toml /app/pyproject.toml
COPY backend/agentrun /app/agentrun
RUN pip install --no-cache-dir --no-deps --no-build-isolation .

COPY backend/alembic.ini /app/alembic.ini
COPY backend/migrations /app/migrations
COPY config /app/config
COPY benchmarks /app/benchmarks

EXPOSE 8000 8765

CMD ["uvicorn", "agentrun.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
