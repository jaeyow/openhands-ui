FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
# git: the factory clones, commits-checks and pushes; rsync and ssh: the off-server backup
RUN apt-get update && apt-get install -y --no-install-recommends git rsync openssh-client \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY factory ./factory
RUN uv sync --frozen --no-dev
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["uvicorn", "factory.main:app", "--host", "0.0.0.0", "--port", "8000"]
