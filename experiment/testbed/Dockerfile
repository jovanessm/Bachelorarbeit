# One image for all testbed components; docker-compose.yml picks the module to run.
FROM python:3.12-slim
RUN pip install --no-cache-dir uv==0.13.8
WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-dev --no-install-project
COPY common ./common
COPY testbed ./testbed
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
