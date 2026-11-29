#!/bin/sh
# Check the transcription with the real local model. Arguments go to
# `manage.py evaluate_transcription`, for example:
#
#   scripts/evaluate_transcription.sh --summary /eval/transcription.md
#   TRANSCRIPTION_MODEL=tiny scripts/evaluate_transcription.sh --limit 60
#
# The model (TRANSCRIPTION_MODEL, `small` when empty) comes from the ml worker's volume,
# or from MODELS_DIR when it's set (CI caches that folder). Settings need a few values to
# load; the evaluation itself touches no database, broker or storage.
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
  worker-ml python manage.py evaluate_transcription "$@"
