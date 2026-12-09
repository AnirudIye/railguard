# Build from the repo root: docker build -f py/registry_api/Dockerfile .
# python:3.12-slim, pinned by multi-arch index digest (has linux/arm64).
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
RUN pip install --no-cache-dir uv==0.13.10 && useradd --system --uid 10001 app
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
COPY py/ ./py/
RUN uv sync --frozen --no-dev --package registry-api
USER app
EXPOSE 8081
CMD ["/app/.venv/bin/uvicorn", "--factory", "registry_api.app:create_app", "--host", "0.0.0.0", "--port", "8081"]
