# API + worker image (stage 5). Data (raw, derived) and .env are mounted at run time,
# never baked in: raw files stay immutable on the host, and no secret enters the image.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /uvx /bin/

# libatomic1: Playwright's bundled Node needs it (arm64 slim images lack it)
RUN apt-get update \
 && apt-get install -y --no-install-recommends libatomic1 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY migrations ./migrations
COPY alembic.ini ./
COPY configs ./configs
COPY evals ./evals
RUN uv sync --frozen --no-dev \
 && uv run playwright install --with-deps --only-shell chromium

RUN useradd --create-home --uid 1000 tieout \
 && mkdir -p /home/tieout/.cache \
 && chown -R tieout /app /ms-playwright /home/tieout/.cache
USER tieout
ENV PATH=/app/.venv/bin:$PATH
EXPOSE 8000
CMD ["uvicorn", "tieout.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
