#!/bin/sh
# Measure the requirement matching against the labeled set, with the real local model.
# See docs/evaluation.md. Arguments go to `manage.py evaluate_matching`, for example:
#
#   scripts/evaluate_matching.sh --summary /eval/summary.md
#   scripts/evaluate_matching.sh --semantic-low 0.35
#
# The model comes from the ml worker's volume, or from MODELS_DIR when it's set (CI
# caches that folder). Settings need a few values to load; the evaluation itself
# touches no database, broker or storage.
set -eu

mkdir -p .eval
chmod 777 .eval
models=""
if [ -n "${MODELS_DIR:-}" ]; then
  mkdir -p "$MODELS_DIR"
  chmod 777 "$MODELS_DIR"
  models="$(cd "$MODELS_DIR" && pwd)"
fi

exec docker compose run --rm --no-deps \
  ${models:+-v "$models:/models"} \
  -v "$(pwd)/.eval:/eval" \
  -e DJANGO_SECRET_KEY=evaluation \
  -e POSTGRES_PASSWORD=unused \
  -e REDIS_PASSWORD=unused \
  -e STORAGE_ACCESS_KEY=unused \
  -e STORAGE_SECRET_KEY=unused \
  worker-ml python manage.py evaluate_matching "$@"
