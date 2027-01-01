FROM python:3.13-slim

WORKDIR /repo/apps/api

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       ca-certificates curl git fontconfig libfontconfig1 fonts-dejavu-core libgraphite2-3 libharfbuzz0b \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir uv \
    && curl -fsSL "https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic%400.17.0/tectonic-0.17.0-x86_64-unknown-linux-musl.tar.gz" \
       | tar -xz -C /usr/local/bin/ \
    && chmod +x /usr/local/bin/tectonic \
    && tectonic --version

COPY apps/api/pyproject.toml apps/api/uv.lock apps/api/.python-version ./
RUN uv sync --frozen --no-dev

COPY apps/api/app ./app
RUN mkdir -p /repo/data/workspaces /repo/data/afg_profile /repo/data/.cache

ENV PATH="/repo/apps/api/.venv/bin:$PATH"
ENV RESEARCH_WORKFLOW_ROOT=/repo
ENV XDG_CACHE_HOME=/repo/data/.cache
ENV API_HOST=0.0.0.0
ENV API_PORT=8000

EXPOSE 8000

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
