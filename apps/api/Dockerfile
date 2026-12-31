FROM python:3.13-slim

WORKDIR /repo/apps/api

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates git \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir uv

COPY apps/api/pyproject.toml apps/api/uv.lock apps/api/.python-version ./
RUN uv sync --frozen --no-dev

COPY apps/api/app ./app
RUN mkdir -p /repo/data/workspaces /repo/data/afg_profile

ENV PATH="/repo/apps/api/.venv/bin:$PATH"
ENV RESEARCH_WORKFLOW_ROOT=/repo
ENV API_HOST=0.0.0.0
ENV API_PORT=8000

EXPOSE 8000

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
