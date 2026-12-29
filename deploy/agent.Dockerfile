# The agent and Orchestrator, for running on a Fly.io Machine. Build from the repository root.
# It holds no keys: pass them as Fly secrets when it runs.
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
ADD --checksum=sha256:f426537c8798109d096d2b72e63b02bfcc1de03f3b732c215032b872f76b39c9 \
    https://github.com/oasdiff/oasdiff/releases/download/v1.46.0/oasdiff_1.46.0_linux_amd64.tar.gz \
    /tmp/oasdiff.tar.gz
RUN tar xzf /tmp/oasdiff.tar.gz -C /usr/local/bin oasdiff && rm /tmp/oasdiff.tar.gz

WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY agent agent
COPY backend backend
COPY examples examples
RUN uv sync --frozen --no-dev --all-packages

RUN useradd --create-home fireplace
USER fireplace
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 OASDIFF_PATH=/usr/local/bin/oasdiff
CMD ["python", "-m", "fireplace.check"]
