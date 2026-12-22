# mwd-sim with its web UI: `docker compose up`, then http://localhost:8000/
# Stage 1 builds the screen, stage 2 holds the Python package and the server.

# The base images can come from another registry (--build-arg NODE_IMAGE=...).
ARG NODE_IMAGE=node:22-slim
ARG PYTHON_IMAGE=python:3.12-slim

FROM ${NODE_IMAGE} AS web
WORKDIR /build/web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM ${PYTHON_IMAGE}
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MPLBACKEND=Agg
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir ".[web]"
COPY scenarios ./scenarios
COPY examples ./examples
COPY --from=web /build/web/dist ./web/dist

# The server does not run as root; the workspace is a volume.
RUN useradd --create-home mwd && mkdir /workspace && chown mwd:mwd /workspace
USER mwd
VOLUME /workspace
EXPOSE 8000
# 0.0.0.0 inside the container; docker-compose.yml publishes the port to this
# computer only. --examples runs the four example scenarios on the first start.
CMD ["mwd-sim", "serve", "--workspace", "/workspace", "--host", "0.0.0.0", "--port", "8000", \
     "--scenarios", "/app/scenarios", "--static", "/app/web/dist", "--examples"]
