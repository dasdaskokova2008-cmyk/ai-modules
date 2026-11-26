# syntax=docker/dockerfile:1

# ---------------------------------------------------------------- 1. frontend build
FROM node:22-alpine AS frontend
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---------------------------------------------------------------- 2. runtime
# Python + toolchains used by the judge (C++, Java, JavaScript)
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/data \
    FRONTEND_DIST=/app/frontend/dist
RUN apt-get update \
 && apt-get install -y --no-install-recommends g++ default-jdk-headless nodejs ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app/backend
# exact versions the test suite was run against (requirements.txt keeps loose ranges for local dev)
COPY backend/requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock
COPY backend/app ./app
COPY examples /app/examples
COPY --from=frontend /src/frontend/dist /app/frontend/dist
# small process launcher of the judge (exact per-program memory/CPU figures, see runner/launcher.c)
RUN gcc -O2 -o /usr/local/bin/aim-launcher app/modules/runner/launcher.c
ENV AIM_LAUNCHER=/usr/local/bin/aim-launcher

# run as an unprivileged user; /data keeps the SQLite database
RUN useradd --create-home --uid 1000 app && mkdir -p /data && chown app:app /data
USER app

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"
# ONE worker: background jobs are kept in process memory (see docs/internal/decisions.md, ADR-001)
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers"]
