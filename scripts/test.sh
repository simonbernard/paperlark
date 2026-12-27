#!/usr/bin/env bash
# Run the backend tests against an isolated PostgreSQL, never against development data.
#
#   scripts/test.sh [pytest arguments]
#   PAPERLARK_MODEL_TESTS=1 scripts/test.sh -m model   # also call the configured models
#
# The model tests reach Ollama from the Compose profile local-ai-cpu as http://ollama-cpu:11434.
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

if [ "${PAPERLARK_MODEL_TESTS:-}" = "1" ]; then
    ollama="$(cd "$ROOT" && docker compose ps --quiet ollama-cpu)"
    if [ -z "$ollama" ]; then
        echo "Model tests need Ollama: docker compose --profile local-ai-cpu up -d" >&2
        exit 1
    fi
    docker network connect --alias ollama-cpu "$NETWORK" "$ollama" 2>/dev/null || true
fi

exec docker run --rm --network "$NETWORK" \
    -v "$ROOT:/repo" -w /repo/backend \
    -e PYTHONPATH=/repo/backend -e PYTHONDONTWRITEBYTECODE=1 \
    -e DATABASE_URL=postgresql://test:test@$DATABASE:5432/test -e PAPERLARK_TEST_DATABASE=1 \
    -e DATA_DIR=/tmp/data -e PAPERLARK_MODEL_TESTS \
    -e MODEL_URL -e VISION_MODEL -e TEXT_MODEL -e EMBEDDING_MODEL \
    "$TAG" python -m pytest -p no:cacheprovider "$@"
