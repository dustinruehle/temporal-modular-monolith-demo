# One image for every domain. The DOMAIN env var picks what the container serves.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY src ./src
COPY scripts ./scripts
ENV DOMAIN=all
CMD ["sh", "-c", "uv run --no-dev scripts/worker.py --domain $DOMAIN"]
