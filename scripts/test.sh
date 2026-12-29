#!/usr/bin/env bash
# Run the backend tests against an isolated PostgreSQL, never against development data.
#
#   scripts/test.sh [pytest arguments]
#   PAPERLARK_MODEL_TESTS=1 scripts/test.sh -m model   # also call the configured models
#   PAPERLARK_CORPUS_TESTS=1 scripts/test.sh -m corpus # run tests/files through the pipeline
#
# Model and corpus tests use a native Ollama on this machine if one runs (GPU),
# otherwise Ollama from the Compose profile local-ai-cpu, which the script starts;
# missing models are pulled either way. MODEL_URL overrides both.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NETWORK=paperlark-test
DATABASE=paperlark-test-db
# The image only holds dependencies; it is rebuilt when they change.
TAG="paperlark-test:$(shasum -a 256 "$ROOT/backend/pyproject.toml" | cut -c1-12)"

if ! docker image inspect "$TAG" >/dev/null 2>&1; then
    context="$(mktemp -d)"
    trap 'rm -rf "$context"' EXIT
    cp "$ROOT/backend/pyproject.toml" "$context/"
    cat > "$context/Dockerfile" <<'EOF'
FROM python:3.12-slim
WORKDIR /srv
COPY pyproject.toml ./
RUN mkdir paperlark && touch paperlark/__init__.py \
    && pip install --no-cache-dir ".[test]" && pip uninstall -y paperlark
EOF
    docker build --quiet --tag "$TAG" "$context" >/dev/null
    rm -rf "$context"
    trap - EXIT
fi

docker network inspect "$NETWORK" >/dev/null 2>&1 || docker network create "$NETWORK" >/dev/null
if [ -z "$(docker ps --quiet --filter "name=^${DATABASE}$")" ]; then
    docker rm --force "$DATABASE" >/dev/null 2>&1 || true
    docker run --detach --name "$DATABASE" --network "$NETWORK" \
        -e POSTGRES_USER=test -e POSTGRES_PASSWORD=test -e POSTGRES_DB=test \
        pgvector/pgvector:pg17 >/dev/null
fi
# TCP, not the socket: the image's first start runs a temporary socket-only server.
until docker exec "$DATABASE" pg_isready -h 127.0.0.1 -U test -d test >/dev/null 2>&1; do sleep 0.5; done
# Every run starts from an empty database; the tests migrate it.
docker exec "$DATABASE" psql -q -h 127.0.0.1 -U test -d postgres \
    -c "DROP DATABASE IF EXISTS test WITH (FORCE)" -c "CREATE DATABASE test" >/dev/null

models=("${VISION_MODEL:-qwen3.5:9b}" "${TEXT_MODEL:-qwen3.5:9b}" "${SEARCH_MODEL:-${TEXT_MODEL:-qwen3.5:9b}}" "${EMBEDDING_MODEL:-qwen3-embedding:4b}")
wants_models=""
if [ "${PAPERLARK_MODEL_TESTS:-}" = "1" ] || [ "${PAPERLARK_CORPUS_TESTS:-}" = "1" ]; then wants_models=1; fi
# A native Ollama on this machine uses the Mac's GPU and is preferred over the
# CPU-only container; the container publishes no port, so this is the app.
if [ -n "$wants_models" ] && [ -z "${MODEL_URL:-}" ] \
    && curl -sf -m 2 http://127.0.0.1:11434/api/version >/dev/null; then
    echo "Using the native Ollama on this machine" >&2
    export MODEL_URL=http://host.docker.internal:11434
    for model in "${models[@]}"; do
        if ! curl -sf -m 10 http://127.0.0.1:11434/api/show -d "{\"model\": \"$model\"}" >/dev/null; then
            echo "Pulling $model" >&2
            curl -sf http://127.0.0.1:11434/api/pull -d "{\"model\": \"$model\", \"stream\": false}" >/dev/null
        fi
    done
fi

# Otherwise tests that call models use the local Ollama container, unless MODEL_URL points elsewhere.
if [ -n "$wants_models" ] && [[ "${MODEL_URL:-http://ollama-cpu:11434}" == *ollama-cpu* ]]; then
    compose() { (cd "$ROOT" && docker compose --profile local-ai-cpu "$@"); }
    started=""
    if [ -z "$(compose ps --quiet --status running ollama-cpu)" ]; then
        echo "Starting Ollama for the model tests" >&2
        compose up --detach --wait ollama-cpu >/dev/null
        started=1
    fi
    ollama="$(compose ps --quiet ollama-cpu)"
    for model in "${models[@]}"; do
        if ! docker exec "$ollama" ollama show "$model" >/dev/null 2>&1; then
            echo "Pulling $model" >&2
            docker exec "$ollama" ollama pull "$model" >/dev/null
        fi
    done
    docker network connect --alias ollama-cpu "$NETWORK" "$ollama" 2>/dev/null || true
    # A container left attached fails to start once the test network is recreated;
    # an Ollama started for this run stops again.
    cleanup() {
        docker network disconnect "$NETWORK" "$ollama" >/dev/null 2>&1 || true
        if [ -n "$started" ]; then compose stop ollama-cpu >/dev/null 2>&1 || true; fi
    }
    trap cleanup EXIT
fi

docker run --rm --network "$NETWORK" \
    -v "$ROOT:/repo" -w /repo/backend \
    -e PYTHONPATH=/repo/backend -e PYTHONDONTWRITEBYTECODE=1 \
    -e DATABASE_URL=postgresql://test:test@$DATABASE:5432/test -e PAPERLARK_TEST_DATABASE=1 \
    -e DATA_DIR=/tmp/data -e PAPERLARK_MODEL_TESTS -e PAPERLARK_CORPUS_TESTS \
    -e MODEL_URL -e VISION_MODEL -e TEXT_MODEL -e SEARCH_MODEL -e EMBEDDING_MODEL -e PAPERLARK_EMBEDDING_CANDIDATES \
    "$TAG" python -m pytest -p no:cacheprovider "$@"
